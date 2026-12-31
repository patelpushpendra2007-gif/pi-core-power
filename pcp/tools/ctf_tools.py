"""Offline helpers for capture-the-flag puzzles, crackmes and file triage.

Everything here is pure computation on data the user supplies. Nothing contacts a
target, and nothing executes the file being examined.
"""

from __future__ import annotations

import base64
import binascii
import bz2
import codecs
import hashlib
import html
import io
import json
import lzma
import math
import re
import string
import zipfile
import zlib
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, unquote_to_bytes

from pcp.tools.base import BaseTool, ToolResult
from pcp.workspace.service import WorkspaceService

FLAG_RE = re.compile(rb"[A-Za-z0-9_]{2,20}\{[ -z|~]{1,200}\}")
_KNOWN_FLAG_PREFIX_RE = re.compile(
    rb"(?i)(?:flag|ctf|picoctf|htb|thm|pcp|sec|cyber|hack|tryhackme|vulnhub|uctf|ductf|corctf|dice|maple|b01lers|lakectf)\{[^}\r\n]{1,200}\}"
)
_MAX_INPUT = 200_000
_MAX_OUTPUT = 1_000_000
_MAX_FILE = 25 * 1024 * 1024
_WORDS = (b"the", b"and", b"flag", b"ctf", b"this", b"that", b"you", b"key", b"password", b"secret", b"hello")
_MORSE = {
    ".-": "A", "-...": "B", "-.-.": "C", "-..": "D", ".": "E", "..-.": "F", "--.": "G", "....": "H",
    "..": "I", ".---": "J", "-.-": "K", ".-..": "L", "--": "M", "-.": "N", "---": "O", ".--.": "P",
    "--.-": "Q", ".-.": "R", "...": "S", "-": "T", "..-": "U", "...-": "V", ".--": "W", "-..-": "X",
    "-.--": "Y", "--..": "Z", "-----": "0", ".----": "1", "..---": "2", "...--": "3", "....-": "4",
    ".....": "5", "-....": "6", "--...": "7", "---..": "8", "----.": "9", "..--.-": "_", "-.--.": "{",
    "-.--.-": "}",
}
_MORSE_REV = {v: k for k, v in _MORSE.items()}
_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "PNG image"), (b"\xff\xd8\xff", "JPEG image"), (b"GIF8", "GIF image"),
    (b"PK\x03\x04", "ZIP archive (also DOCX, XLSX, APK, JAR)"), (b"%PDF-", "PDF document"),
    (b"\x7fELF", "ELF executable"), (b"MZ", "Windows PE or DOS executable"), (b"\x1f\x8b\x08", "gzip data"),
    (b"BZh", "bzip2 data"), (b"\xfd7zXZ\x00", "XZ data"), (b"7z\xbc\xaf\x27\x1c", "7-Zip archive"),
    (b"Rar!\x1a\x07", "RAR archive"), (b"\xd4\xc3\xb2\xa1", "pcap capture"), (b"\n\r\r\n", "pcapng capture"),
    (b"SQLite format 3\x00", "SQLite database"), (b"\xca\xfe\xba\xbe", "Java class or universal Mach-O"),
    (b"\xcf\xfa\xed\xfe", "64-bit Mach-O executable"), (b"\x00asm", "WebAssembly module"),
    (b"dex\n", "Android DEX"), (b"RIFF", "RIFF container (WAV, AVI, WebP)"), (b"hsqs", "SquashFS filesystem"),
)

_HASH_TOOL_HINTS: dict[str, tuple[str, str]] = {
    "CRC-32": ("11500", "CRC32"),
    "MD5": ("0", "raw-md5"),
    "NTLM": ("1000", "NT"),
    "MD4": ("900", "raw-md4"),
    "SHA-1": ("100", "raw-sha1"),
    "RIPEMD-160": ("6000", "RIPEMD-160"),
    "SHA-224": ("1300", "Raw-SHA224"),
    "SHA3-224": ("17300", "Raw-SHA3-224"),
    "SHA-256": ("1400", "raw-sha256"),
    "SHA3-256": ("17400", "Raw-SHA3-256"),
    "BLAKE2s": ("", "BLAKE2"),
    "SHA-384": ("10800", "raw-sha384"),
    "SHA3-384": ("17500", "Raw-SHA3-384"),
    "SHA-512": ("1700", "raw-sha512"),
    "SHA3-512": ("17600", "Raw-SHA3-512"),
    "BLAKE2b": ("600", "Raw-Blake2"),
    "bcrypt": ("3200", "bcrypt"),
    "Argon2": ("", "Argon2"),
    "SHA-512 crypt": ("1800", "sha512crypt"),
    "SHA-256 crypt": ("7400", "sha256crypt"),
    "MD5 crypt": ("500", "md5crypt"),
    "Apache APR1": ("1600", "md5crypt"),
    "yescrypt": ("", "yescrypt"),
    "phpass (WordPress)": ("400", "phpass"),
    "MySQL 4.1+": ("300", "mysql-sha1"),
    "Django PBKDF2-SHA256": ("10000", "Django"),
    "Salted SHA-1 (SSHA)": ("111", "SSHA"),
}

_ENGLISH_FREQ: dict[str, float] = {
    "a": 8.17, "b": 1.49, "c": 2.78, "d": 4.25, "e": 12.70, "f": 2.23, "g": 2.02, "h": 6.09,
    "i": 6.97, "j": 0.15, "k": 0.77, "l": 4.03, "m": 2.41, "n": 6.75, "o": 7.51, "p": 1.93,
    "q": 0.10, "r": 5.99, "s": 6.33, "t": 9.06, "u": 2.76, "v": 0.98, "w": 2.36, "x": 0.15,
    "y": 1.97, "z": 0.07,
}

_EXT_SIGNATURES: dict[str, tuple[str, ...]] = {
    ".png": ("PNG image",),
    ".jpg": ("JPEG image",),
    ".jpeg": ("JPEG image",),
    ".gif": ("GIF image",),
    ".pdf": ("PDF document",),
    ".zip": ("ZIP archive",),
    ".elf": ("ELF executable",),
    ".exe": ("Windows PE",),
    ".dll": ("Windows PE",),
    ".gz": ("gzip data",),
    ".bz2": ("bzip2 data",),
    ".xz": ("XZ data",),
    ".pcap": ("pcap",),
    ".pcapng": ("pcapng",),
    ".db": ("SQLite",),
    ".sqlite": ("SQLite",),
    ".wasm": ("WebAssembly",),
}


def _score(data: bytes) -> float:
    """Rate how much bytes look like an answer. Printable English and known flags score highest."""
    if not data:
        return 0.0
    sample = data[:4000]
    printable = sum(32 <= b < 127 or b in (9, 10, 13) for b in sample) / len(sample)
    if printable < 0.85:
        return printable * 0.3
    lowered = sample.lower()
    letters = sum(chr(b).isalpha() or b == 32 for b in sample) / len(sample)
    common = sum(chr(b) in "etaoinshr " for b in lowered) / len(sample)
    words = min(4, sum(word in lowered for word in _WORDS))
    flag_bonus = 6.5 if _KNOWN_FLAG_PREFIX_RE.search(sample) else (4.0 if FLAG_RE.search(sample) else 0.0)
    return printable + letters * 0.4 + common * 0.8 + words * 0.35 + flag_bonus


def _inflate(data: bytes) -> bytes | None:
    makers: tuple[Callable[[], Any], ...] = (
        lambda: zlib.decompressobj(47), bz2.BZ2Decompressor, lzma.LZMADecompressor,
    )
    for make in makers:
        try:
            out = make().decompress(data, _MAX_OUTPUT)
        except (zlib.error, OSError, lzma.LZMAError, EOFError, ValueError):
            continue
        if out:
            return out
    return None


def _railfence_decode(text: str, rails: int) -> str:
    if rails < 2 or rails >= len(text):
        return text
    pattern = list(range(rails)) + list(range(rails - 2, 0, -1))
    rail_len = [0] * rails
    for i in range(len(text)):
        rail_len[pattern[i % len(pattern)]] += 1
    chunks: list[str] = []
    pos = 0
    for count in rail_len:
        chunks.append(text[pos:pos + count])
        pos += count
    idx = [0] * rails
    out = []
    for i in range(len(text)):
        r = pattern[i % len(pattern)]
        out.append(chunks[r][idx[r]])
        idx[r] += 1
    return "".join(out)


def _bacon_decode(text: str) -> bytes | None:
    cleaned = re.sub(r"[^ABab01]", "", text)
    if len(cleaned) < 10 or len(cleaned) % 5 != 0:
        return None
    if not (set(cleaned.lower()) <= {"a", "b"} or set(cleaned) <= {"0", "1"}):
        return None
    bits = cleaned.lower().replace("a", "0").replace("b", "1")
    out = []
    for i in range(0, len(bits), 5):
        val = int(bits[i:i + 5], 2)
        if val >= 26:
            return None
        out.append(chr(ord("A") + val))
    return "".join(out).encode()


def _structured_decodings(data: bytes) -> Iterator[tuple[str, bytes]]:
    """Decodings that either apply to the data or fail, so trying them is safe at any depth."""
    if data[:2] in (b"\x1f\x8b", b"BZ", b"\xfd7") or data[:1] == b"\x78":
        out = _inflate(data)
        if out:
            yield "decompress", out
    try:
        text = data.decode("ascii").strip()
    except UnicodeDecodeError:
        return
    compact = re.sub(r"\s+", "", text)
    if len(compact) < 4:
        return
    if re.search(r"&#(?:x[0-9A-Fa-f]+|\d+);|&(?:lt|gt|amp|quot|apos);", text):
        unescaped = html.unescape(text)
        if unescaped != text:
            yield "html entities", unescaped.encode("utf-8", "replace")
    if re.search(r"\\u[0-9A-Fa-f]{4}|\\x[0-9A-Fa-f]{2}", text):
        try:
            decoded_esc = codecs.decode(text, "unicode_escape").encode("latin-1", "replace")
            if decoded_esc != data:
                yield "unicode/hex escape", decoded_esc
        except (UnicodeDecodeError, UnicodeEncodeError, ValueError):
            pass
    hexed = re.sub(r"(?i)0x|\\x|[:,]", "", compact)
    if len(hexed) % 2 == 0 and re.fullmatch(r"[0-9A-Fa-f]+", hexed):
        yield "hex", bytes.fromhex(hexed)
    if re.fullmatch(r"[01]+", compact) and len(compact) % 8 == 0:
        yield "binary", int(compact, 2).to_bytes(len(compact) // 8, "big")
    bacon = _bacon_decode(text)
    if bacon:
        yield "baconian", bacon
    numbers = re.findall(r"\d+", text)
    if len(numbers) >= 4 and re.fullmatch(r"[\d\s,;]+", text):
        if all(len(n) <= 3 for n in numbers) and all(int(n) < 256 for n in numbers):
            yield "decimal bytes", bytes(int(n) for n in numbers)
        if all(re.fullmatch(r"[0-7]{2,3}", n) and int(n, 8) < 256 for n in numbers):
            yield "octal bytes", bytes(int(n, 8) for n in numbers)
    if re.fullmatch(r"[.\-/|\s_]+", text) and ("." in text or "-" in text):
        letters = [_MORSE.get(part, "") for part in re.split(r"[\s/|]+", text) if part]
        if letters and all(letters):
            yield "morse", "".join(letters).encode()
    padded = compact.rstrip("=")
    if re.fullmatch(r"[A-Za-z0-9+/_-]+", padded) and len(padded) % 4 != 1:
        try:
            standard = padded.replace("-", "+").replace("_", "/")
            yield "base64", base64.b64decode(standard + "=" * (-len(standard) % 4), validate=True)
        except (binascii.Error, ValueError):
            pass
    if re.fullmatch(r"[A-Z2-7]+", padded) and len(padded) >= 8:
        try:
            yield "base32", base64.b32decode(padded + "=" * (-len(padded) % 8))
        except (binascii.Error, ValueError):
            pass
    if 6 <= len(compact) <= 2000 and all(c in _B58 for c in compact):
        value = 0
        for char in compact:
            value = value * 58 + _B58.index(char)
        body = value.to_bytes((value.bit_length() + 7) // 8, "big")
        yield "base58", b"\0" * (len(compact) - len(compact.lstrip("1"))) + body
    for name, decoder in (("ascii85", base64.a85decode), ("base85", base64.b85decode)):
        try:
            yield name, decoder(compact.encode())
        except (ValueError, binascii.Error, OverflowError):
            pass
    if re.search(r"%[0-9A-Fa-f]{2}", text):
        yield "url", unquote_to_bytes(text)


def _cipher_guesses(data: bytes) -> Iterator[tuple[str, bytes]]:
    """Keyless ciphers that always produce something, so each guess has to be scored."""
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        text = ""
    if any(c.isalpha() for c in text):
        for shift in range(1, 26):
            label = "rot13" if shift == 13 else f"caesar shift {shift}"
            yield label, _shift(text, shift).encode()
        lower, upper = string.ascii_lowercase, string.ascii_uppercase
        yield "atbash", text.translate(str.maketrans(lower + upper, lower[::-1] + upper[::-1])).encode()
        yield "rot47", "".join(chr(33 + (ord(c) + 14) % 94) if 33 <= ord(c) < 127 else c for c in text).encode()
        if 6 <= len(text) <= 500:
            for rails in range(2, 6):
                yield f"railfence {rails}", _railfence_decode(text, rails).encode()
    yield "reverse", data[::-1]
    if len(data) <= 20_000:
        for key in range(1, 256):
            yield f"xor 0x{key:02x}", data.translate(bytes(b ^ key for b in range(256)))


def _shift(text: str, shift: int) -> str:
    lower, upper = string.ascii_lowercase, string.ascii_uppercase
    table = str.maketrans(lower + upper, lower[shift:] + lower[:shift] + upper[shift:] + upper[:shift])
    return text.translate(table)


def _affine_decrypt(text: str, a: int, b: int) -> str:
    if math.gcd(a, 26) != 1:
        raise ValueError("Affine key 'a' must be coprime with 26 (1,3,5,7,9,11,15,17,19,21,23,25).")
    a_inv = pow(a, -1, 26)
    out = []
    for ch in text:
        if "a" <= ch <= "z":
            out.append(chr(ord("a") + (a_inv * (ord(ch) - ord("a") - b)) % 26))
        elif "A" <= ch <= "Z":
            out.append(chr(ord("A") + (a_inv * (ord(ch) - ord("A") - b)) % 26))
        else:
            out.append(ch)
    return "".join(out)


def index_of_coincidence(text: str) -> float:
    letters = [c.lower() for c in text if c.isascii() and c.isalpha()]
    n = len(letters)
    if n < 2:
        return 0.0
    counts = Counter(letters)
    return sum(v * (v - 1) for v in counts.values()) / (n * (n - 1))


def auto_decode(data: bytes, max_depth: int = 8, keep: int = 6) -> list[dict[str, Any]]:
    """Peel nested encodings, then try simple ciphers on every layer that was reached."""
    seen: set[bytes] = {data}
    layers: list[tuple[list[str], bytes]] = [([], data)]
    frontier = layers[:]
    for _ in range(max_depth):
        following: list[tuple[list[str], bytes]] = []
        for steps, blob in frontier:
            for name, out in _structured_decodings(blob):
                if out and out not in seen and len(seen) < 400:
                    seen.add(out)
                    following.append((steps + [name], out))
        if not following:
            break
        layers += following
        frontier = following
    ranked = [(_score(blob), steps, blob) for steps, blob in layers if steps]
    ciphers = sorted(layers, key=lambda layer: -_score(layer[1]))[:12]
    for steps, blob in ciphers:
        for name, out in _cipher_guesses(blob):
            ranked.append((_score(out) - 0.25, steps + [name], out))
    ranked.sort(key=lambda row: (-row[0], len(row[1])))
    results: list[dict[str, Any]] = []
    for score, steps, blob in ranked:
        if score < 1.5 or len(results) >= keep:
            break
        flags = [m.group().decode() for m in FLAG_RE.finditer(blob[:_MAX_OUTPUT])]
        results.append({
            "steps": steps,
            "score": round(score, 2),
            "text": blob[:2000].decode("utf-8", "replace"),
            "flags": flags[:10],
        })
    return results


def keyed_decrypt(data: bytes, key: str, method: str, key_is_hex: bool = False) -> bytes:
    if not key:
        raise ValueError("This method needs a key.")
    if method == "xor":
        raw = bytes.fromhex(re.sub(r"\s+", "", key)) if key_is_hex else key.encode()
        if not raw:
            raise ValueError("XOR key cannot be empty.")
        return bytes(b ^ raw[i % len(raw)] for i, b in enumerate(data))
    if method == "vigenere":
        shifts = [ord(c) - 97 for c in key.lower() if c in string.ascii_lowercase]
        if not shifts:
            raise ValueError("A Vigenere key needs letters.")
        out, used = [], 0
        for char in data.decode("utf-8", "replace"):
            if char.isascii() and char.isalpha():
                out.append(_shift(char, -shifts[used % len(shifts)] % 26))
                used += 1
            else:
                out.append(char)
        return "".join(out).encode()
    if method == "railfence":
        rails = int(key)
        return _railfence_decode(data.decode("utf-8", "replace"), rails).encode()
    if method == "affine":
        parts = [int(p.strip()) for p in key.split(",")]
        if len(parts) != 2:
            raise ValueError("Affine key must be formatted as 'a,b' (e.g. '5,8').")
        return _affine_decrypt(data.decode("utf-8", "replace"), parts[0], parts[1]).encode()
    if method == "caesar":
        shift = int(key) % 26
        return _shift(data.decode("utf-8", "replace"), shift).encode()
    raise ValueError(f"Unknown keyed method '{method}'.")


def identify_hash(value: str) -> list[str]:
    text = value.strip()
    prefixes = (
        (r"\$2[abxy]\$\d\d\$.{53}", "bcrypt"), (r"\$argon2(id|i|d)\$.+", "Argon2"),
        (r"\$6\$.+", "SHA-512 crypt"), (r"\$5\$.+", "SHA-256 crypt"), (r"\$1\$.+", "MD5 crypt"),
        (r"\$apr1\$.+", "Apache APR1"), (r"\$y\$.+", "yescrypt"), (r"\$P\$.{31}", "phpass (WordPress)"),
        (r"\*[0-9A-F]{40}", "MySQL 4.1+"), (r"pbkdf2_sha256\$.+", "Django PBKDF2-SHA256"),
        (r"\{SSHA\}[A-Za-z0-9+/=]+", "Salted SHA-1 (SSHA)"),
    )
    found = [name for pattern, name in prefixes if re.fullmatch(pattern, text)]
    if re.fullmatch(r"[0-9a-fA-F]+", text):
        found += {
            8: ["CRC-32"], 32: ["MD5", "NTLM", "MD4"], 40: ["SHA-1", "RIPEMD-160"], 56: ["SHA-224", "SHA3-224"],
            64: ["SHA-256", "SHA3-256", "BLAKE2s"], 96: ["SHA-384", "SHA3-384"],
            128: ["SHA-512", "SHA3-512", "BLAKE2b"],
        }.get(len(text), [])
    return found


def inspect_jwt(token: str) -> dict[str, Any]:
    """Decode and audit a JWT offline without contacting any issuer."""
    cleaned = token.strip()
    if cleaned.lower().startswith("bearer "):
        cleaned = cleaned[7:].strip()
    parts = cleaned.split(".")
    if len(parts) not in (2, 3) or not parts[0] or not parts[1]:
        raise ValueError("Not a valid JWT format (expected header.payload.signature).")

    def _b64url_json(segment: str) -> dict[str, Any]:
        raw = base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("JWT segment is not a JSON object.")
        return parsed

    header = _b64url_json(parts[0])
    payload = _b64url_json(parts[1])
    sig_present = len(parts) == 3 and bool(parts[2])
    alg = str(header.get("alg", ""))
    warnings: list[str] = []
    if alg.lower() == "none":
        warnings.append("alg is 'none' — unsigned token / alg-none confusion vector.")
    if alg.upper().startswith("HS"):
        warnings.append(f"Symmetric algorithm ({alg}) — check for weak secret or RS->HS key confusion if public key is leaked.")
    if not sig_present:
        warnings.append("Signature segment is empty or missing.")
    for header_key in ("jwk", "jku", "x5u", "kid"):
        if header_key in header:
            warnings.append(f"Header contains '{header_key}' — review server handling (injection/key confusion risk).")

    timestamps: dict[str, str] = {}
    for ts_key in ("iat", "nbf", "exp"):
        val = payload.get(ts_key)
        if isinstance(val, (int, float)):
            try:
                timestamps[ts_key] = datetime.fromtimestamp(val, tz=timezone.utc).isoformat()
            except (OSError, OverflowError, ValueError):
                pass
    if "exp" not in payload:
        warnings.append("No 'exp' claim — token may never expire.")
    elif isinstance(payload.get("exp"), (int, float)) and payload["exp"] < datetime.now(tz=timezone.utc).timestamp():
        warnings.append("Token appears expired based on 'exp'.")

    blob = json.dumps({"header": header, "payload": payload}).encode()
    flags = [m.group().decode() for m in FLAG_RE.finditer(blob)]
    return {
        "header": header,
        "payload": payload,
        "signature_present": sig_present,
        "signature_preview": parts[2][:32] + ("..." if len(parts[2]) > 32 else "") if sig_present else "",
        "timestamps_utc": timestamps,
        "warnings": warnings,
        "flags": flags,
    }


def _iroot(value: int, degree: int) -> int:
    low, high = 0, 1 << (value.bit_length() // degree + 1)
    while low < high:
        middle = (low + high + 1) // 2
        if middle**degree <= value:
            low = middle
        else:
            high = middle - 1
    return low


def _pollard_rho(n: int, max_steps: int = 100_000) -> int | None:
    if n % 2 == 0:
        return 2
    for c in (1, 3, 5):
        x, y, d = 2, 2, 1
        for _ in range(max_steps):
            x = (x * x + c) % n
            y = (y * y + c) % n
            y = (y * y + c) % n
            d = math.gcd(abs(x - y), n)
            if 1 < d < n:
                return d
            if d == n:
                break
    return None


def _factor(n: int, e: int) -> tuple[str, int, int] | None:
    for small in range(2, 100_000):
        if n % small == 0:
            return "small prime factor", small, n // small
    root = math.isqrt(n)
    a = root + (root * root < n)
    for _ in range(200_000):
        b2 = a * a - n
        b = math.isqrt(b2)
        if b * b == b2:
            return "Fermat (close primes)", a - b, a + b
        a += 1
    # Wiener: a small private exponent shows up in the continued fraction of e/n.
    num, den, k0, k1, d0, d1 = e, n, 0, 1, 1, 0
    while den:
        quotient, (num, den) = num // den, (den, num % den)
        k0, k1 = k1, quotient * k1 + k0
        d0, d1 = d1, quotient * d1 + d0
        if k1 and d1 and (e * d1 - 1) % k1 == 0:
            total = n - (e * d1 - 1) // k1 + 1
            disc = total * total - 4 * n
            if disc >= 0 and math.isqrt(disc) ** 2 == disc:
                p = (total + math.isqrt(disc)) // 2
                if p and n % p == 0:
                    return "Wiener (small private exponent)", p, n // p
    value = 2
    for exponent in range(2, 20_000):
        value = pow(value, exponent, n)
        if exponent % 100 == 0:
            p = math.gcd(value - 1, n)
            if 1 < p < n:
                return "Pollard p-1", p, n // p
    rho = _pollard_rho(n)
    if rho and 1 < rho < n:
        return "Pollard rho", rho, n // rho
    return None


def solve_rsa(n: int, e: int, c: int, p: int = 0) -> tuple[str, int]:
    if n.bit_length() > 8192 or n < 6 or e < 2:
        raise ValueError("Give a modulus of at most 8192 bits and an exponent of at least 2.")
    if e <= 17:
        for k in range(2000):
            root = _iroot(c + k * n, e)
            if root**e == c + k * n:
                return f"small exponent, message had little or no padding (k={k})", root
    if p and n % p == 0:
        found: tuple[str, int, int] | None = ("known prime", p, n // p)
    else:
        found = _factor(n, e)
    if found is None:
        raise ValueError(
            "No simple weakness found: try FactorDB, common modulus/gcd across keys, Hastad broadcast, or Coppersmith."
        )
    name, p, q = found
    phi = p * (p - 1) if p == q else (p - 1) * (q - 1)
    if math.gcd(e, phi) != 1:
        raise ValueError(f"{name} gave p={p}, q={q}, but e shares a factor with phi, so there is no single d.")
    return f"{name}: p={p}, q={q}", pow(c, pow(e, -1, phi), n)


def entropy(data: bytes) -> float:
    if not data:
        return 0.0
    return -sum(n / len(data) * math.log2(n / len(data)) for n in Counter(data).values())


def triage(data: bytes, filename: str = "") -> dict[str, Any]:
    """Describe a file without running it."""
    kind = next((name for magic, name in _SIGNATURES if data.startswith(magic)), "unknown (no known signature)")
    embedded = []
    for magic, name in _SIGNATURES:
        if len(magic) < 4:
            continue
        at = data.find(magic, 1)
        if at > 0:
            embedded.append({"offset": at, "type": name})
    strings_found = [m.group().decode() for m in re.finditer(rb"[\x20-\x7e]{6,}", data)]
    strings_found += [m.group().decode("utf-16-le") for m in re.finditer(rb"(?:[\x20-\x7e]\x00){6,}", data)]
    interesting = [
        s[:300] for s in strings_found
        if re.search(r"(?i)flag|ctf|passw|secret|key|https?://|/bin/|\.so|\.dll|cmd|correct|wrong", s)
    ]
    report: dict[str, Any] = {
        "type": kind,
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "md5": hashlib.md5(data, usedforsecurity=False).hexdigest(),
        "entropy": round(entropy(data), 2),
        "flags": list(dict.fromkeys(m.group().decode() for m in FLAG_RE.finditer(data)))[:20],
        "embedded": sorted(embedded, key=lambda item: item["offset"])[:20],
        "interesting_strings": list(dict.fromkeys(interesting))[:60],
        "string_count": len(strings_found),
        "notes": [],
    }
    notes = report["notes"]
    if filename:
        ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        expected = _EXT_SIGNATURES.get(ext)
        if expected and not any(tok in kind for tok in expected):
            notes.append(f"Extension mismatch: filename ends with {ext}, but magic bytes indicate '{kind}'.")
    if report["entropy"] > 7.5:
        notes.append("High entropy: compressed, encrypted or packed content.")
    if data.startswith(b"\x89PNG"):
        end = data.rfind(b"IEND")
        if end != -1 and len(data) > end + 8:
            notes.append(f"{len(data) - end - 8} bytes follow the PNG end marker at offset {end + 8}.")
        report["png_text"] = _png_text(data)
        notes.append("If nothing shows, look at the least significant bits of each colour channel (zsteg / stegsolve).")
    if data.startswith(b"\xff\xd8"):
        end = data.rfind(b"\xff\xd9")
        if end != -1 and len(data) > end + 2:
            notes.append(f"{len(data) - end - 2} bytes follow the JPEG end marker at offset {end + 2}.")
    if data.startswith(b"%PDF-"):
        pdf_hits = [kw for kw in (b"/JavaScript", b"/JS", b"/OpenAction", b"/EmbeddedFile", b"/Launch") if kw in data]
        if pdf_hits:
            notes.append("PDF active objects found: " + ", ".join(k.decode() for k in pdf_hits))
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                report["archive"] = [
                    {"name": i.filename, "size": i.file_size, "encrypted": bool(i.flag_bits & 1)}
                    for i in archive.infolist()[:100]
                ]
        except zipfile.BadZipFile:
            notes.append("The ZIP directory is damaged: compare the local headers with the central directory.")
    if data.startswith(b"\x7fELF") and len(data) > 20:
        order = "little" if data[5] == 1 else "big"
        machines = {3: "x86", 8: "MIPS", 40: "ARM", 62: "x86-64", 183: "AArch64", 243: "RISC-V"}
        machine = int.from_bytes(data[18:20], order)
        notes.append(f"ELF {'64' if data[4] == 2 else '32'}-bit, {machines.get(machine, f'machine {machine}')}, {order}-endian.")
        if b"UPX!" in data:
            notes.append("Packed with UPX: unpack a copy with 'upx -d' before reversing.")
        if b".symtab" not in data:
            notes.append("Symbols look stripped.")
        if b"__stack_chk_fail" in data:
            notes.append("Stack canary reference detected (__stack_chk_fail).")
    return report


def _png_text(data: bytes) -> list[str]:
    found, at = [], 8
    while at + 8 <= len(data) and len(found) < 20:
        length = int.from_bytes(data[at:at + 4], "big")
        kind, body = data[at + 4:at + 8], data[at + 8:at + 8 + length]
        if kind in (b"tEXt", b"iTXt"):
            found.append(body[:500].replace(b"\0", b" = ", 1).decode("latin-1"))
        elif kind == b"zTXt" and b"\0" in body:
            name, _, rest = body.partition(b"\0")
            out = _inflate(rest[1:])
            if out:
                found.append(f"{name.decode('latin-1')} = {out[:500].decode('latin-1')}")
        at += length + 12
    return found


def scan_patterns(text: str) -> dict[str, Any]:
    """Extract CTF-useful artifacts from arbitrary pasted text or logs."""
    sample = text[:_MAX_INPUT]
    raw = sample.encode("utf-8", "replace")
    flags = list(dict.fromkeys(m.group().decode() for m in FLAG_RE.finditer(raw)))[:25]
    jwts = list(dict.fromkeys(re.findall(r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*", sample)))[:10]
    urls = list(dict.fromkeys(re.findall(r"https?://[^\s'\"<>)]+", sample)))[:25]
    ips = list(dict.fromkeys(re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", sample)))[:25]
    b64_candidates = [
        c for c in dict.fromkeys(
            re.findall(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{12,}={0,2}(?![A-Za-z0-9+/=])", sample)
        )
        if not (re.fullmatch(r"[0-9a-fA-F]{32,128}", c))
    ][:15]
    hex_candidates = list(dict.fromkeys(re.findall(r"\b(?:0x)?[0-9a-fA-F]{16,}\b", sample)))[:15]
    hashes: list[dict[str, Any]] = []
    for token in re.findall(r"\b[0-9a-fA-F]{32,128}\b|\$[1256ayp]\$[^\s'\"]+", sample):
        kinds = identify_hash(token)
        if kinds:
            hashes.append({"value": token[:80], "types": kinds})
        if len(hashes) >= 15:
            break
    decoded_b64: list[dict[str, str]] = []
    for blob in b64_candidates[:6]:
        try:
            padded = blob + "=" * (-len(blob) % 4)
            out = base64.b64decode(padded, validate=True)
            if out and all(32 <= b < 127 or b in (9, 10, 13) for b in out[:200]):
                decoded_b64.append({"input": blob[:80], "decoded": out[:200].decode("ascii", "replace")})
        except (binascii.Error, ValueError):
            pass
    return {
        "flags": flags,
        "jwts": jwts,
        "hashes": hashes,
        "base64_decoded": decoded_b64,
        "hex_blobs": hex_candidates,
        "urls": urls,
        "ips": ips,
    }


def analyze_web_snippet(code: str) -> dict[str, Any]:
    """Offline static security audit for user-pasted CTF web source or headers."""
    sample = code[:_MAX_INPUT]
    findings: list[dict[str, str]] = []
    checks: tuple[tuple[str, str, str, str], ...] = (
        ("HTML comment", r"<!--[\s\S]{1,300}?-->", "low", "Comments may leak hidden endpoints, hints, or credentials."),
        ("JS dynamic exec", r"\b(?:eval|Function)\s*\(|setTimeout\s*\(\s*['\"]", "high", "Dynamic code execution sink — check if user input reaches it."),
        ("DOM XSS sink", r"\b(?:innerHTML|outerHTML|document\.write)\s*[=(]", "medium", "Unescaped HTML injection sink; prefer textContent or sanitization."),
        ("postMessage handler", r"addEventListener\s*\(\s*['\"]message['\"]", "medium", "Check whether event.origin is strictly validated."),
        ("SQL concatenation", r"(?i)(?:select|insert|update|delete)\s+.{0,80}(?:\+\s*\w+|\{\w+\}|%s|f['\"])", "high", "Potential SQL injection via string concatenation — use parameterized queries."),
        ("SSTI pattern", r"(?i)render_template_string\s*\(|\.format\s*\(.*request\.", "high", "Server-side template injection risk if user input enters the template."),
        ("Command exec sink", r"(?i)\b(?:os\.system|subprocess\.(?:Popen|call|run)|shell_exec|passthru)\s*\(", "high", "Command injection risk if unsanitized input reaches shell execution."),
        ("Path traversal / LFI", r"(?i)(?:open|include|require|send_file|readFile)\s*\([^)]*(?:req\.|request\.|\$_GET|\$_POST)", "high", "Validate and resolve paths against an allowlisted root directory."),
        ("Prototype pollution", r"__proto__|constructor\s*\[\s*['\"]prototype['\"]", "medium", "Check object merge logic for unsafe prototype keys."),
        ("Hardcoded secret/flag", r"(?i)(?:secret|api[_-]?key|password|token|flag)\s*[:=]\s*['\"][^'\"]{4,}", "high", "Hardcoded secret or flag-like literal found in snippet."),
        ("Unsafe cookie", r"(?i)set-cookie\s*:[^\r\n]+", "low", "Verify HttpOnly, Secure, and SameSite flags are set on session cookies."),
    )
    for label, pattern, severity, note in checks:
        matches = re.findall(pattern, sample)
        if matches:
            findings.append({"category": label, "severity": severity, "count": str(len(matches)), "note": note})
    scan = scan_patterns(sample)
    return {"findings": findings, "flags": scan["flags"], "jwts": scan["jwts"], "urls": scan["urls"]}


class CTFDecodeTool(BaseTool):
    name = "ctf_decode"
    category = "ctf"
    description = (
        "Decode puzzle text. 'auto' peels nested base64/32/58/85, hex, binary, decimal, octal, morse, URL, "
        "HTML entities, unicode escapes, baconian and compression, then tries ROT13/Caesar, Atbash, ROT47, "
        "Rail Fence, reverse and single-byte XOR. Use 'vigenere', 'xor', 'railfence', 'affine', or 'caesar' with a key."
    )
    parameters_schema = {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "method": {"type": "string", "enum": ["auto", "vigenere", "xor", "railfence", "affine", "caesar"], "default": "auto"},
            "key": {"type": "string"},
            "input_is_hex": {"type": "boolean", "default": False},
            "key_is_hex": {"type": "boolean", "default": False},
        },
        "required": ["text"],
    }

    async def execute(
        self,
        text: str = "",
        method: str = "auto",
        key: str = "",
        input_is_hex: bool = False,
        key_is_hex: bool = False,
        **_: Any,
    ) -> ToolResult:
        if not text.strip() or len(text) > _MAX_INPUT:
            return ToolResult(success=False, error=f"Give between 1 and {_MAX_INPUT} characters.")
        try:
            data = bytes.fromhex(re.sub(r"\s+", "", text)) if input_is_hex else text.strip().encode()
            if method != "auto":
                plain = keyed_decrypt(data, key, method, key_is_hex=key_is_hex).decode("utf-8", "replace")
                return ToolResult(text=plain, data={"text": plain})
        except ValueError as exc:
            return ToolResult(success=False, error=str(exc))
        results = auto_decode(data)
        if not results:
            return ToolResult(success=False, error="No readable decoding found. It may need a key or a custom cipher.")
        lines = [f"{' -> '.join(r['steps'])} (score {r['score']}): {r['text'][:400]}" for r in results]
        return ToolResult(text="\n".join(lines), data=results)


class CTFCipherTool(BaseTool):
    name = "ctf_cipher"
    category = "ctf"
    description = (
        "Encode or analyze CTF text: base64, base32, hex, binary, url, rot13, reverse, morse, "
        "md5/sha1/sha256/sha512 hash, or freq_analysis (letter frequency + Index of Coincidence)."
    )
    parameters_schema = {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "op": {
                "type": "string",
                "enum": ["freq_analysis", "base64", "base32", "hex", "binary", "url", "rot13", "reverse", "morse", "md5", "sha1", "sha256", "sha512"],
                "default": "freq_analysis",
            },
        },
        "required": ["text"],
    }

    async def execute(self, text: str = "", op: str = "freq_analysis", **_: Any) -> ToolResult:
        if not text or len(text) > _MAX_INPUT:
            return ToolResult(success=False, error=f"Give between 1 and {_MAX_INPUT} characters.")
        raw = text.encode("utf-8")
        if op == "freq_analysis":
            ioc = index_of_coincidence(text)
            letters = [c.lower() for c in text if c.isascii() and c.isalpha()]
            total = len(letters) or 1
            top = Counter(letters).most_common(8)
            hint = (
                "Close to English (~0.067): likely monoalphabetic/Caesar/transposition."
                if ioc >= 0.055
                else "Mid IoC (0.042–0.054): likely polyalphabetic (Vigenere/short key)."
                if ioc >= 0.042
                else "Low IoC (<0.042): likely random, compressed, encrypted, or long-key cipher."
            )
            freq_str = ", ".join(f"{ch}:{cnt} ({cnt * 100 / total:.1f}%)" for ch, cnt in top)
            summary = f"Length={len(text)}, Letters={len(letters)}, IoC={ioc:.4f}\nHint: {hint}\nTop letters: {freq_str}"
            return ToolResult(text=summary, data={"ioc": round(ioc, 4), "hint": hint, "top": top})
        encoders: dict[str, Callable[[], str]] = {
            "base64": lambda: base64.b64encode(raw).decode(),
            "base32": lambda: base64.b32encode(raw).decode(),
            "hex": lambda: raw.hex(),
            "binary": lambda: " ".join(f"{b:08b}" for b in raw),
            "url": lambda: quote(text, safe=""),
            "rot13": lambda: _shift(text, 13),
            "reverse": lambda: text[::-1],
            "morse": lambda: " ".join(_MORSE_REV.get(ch.upper(), ch) for ch in text),
            "md5": lambda: hashlib.md5(raw, usedforsecurity=False).hexdigest(),
            "sha1": lambda: hashlib.sha1(raw, usedforsecurity=False).hexdigest(),
            "sha256": lambda: hashlib.sha256(raw).hexdigest(),
            "sha512": lambda: hashlib.sha512(raw).hexdigest(),
        }
        out = encoders[op]()
        return ToolResult(text=out, data={"op": op, "result": out})


class JWTInspectTool(BaseTool):
    name = "jwt_inspect"
    category = "ctf"
    description = "Decode a JWT header and payload offline and flag common CTF security issues (alg:none, missing exp, header hints, flags)."
    parameters_schema = {
        "type": "object",
        "properties": {"token": {"type": "string"}},
        "required": ["token"],
    }

    async def execute(self, token: str = "", **_: Any) -> ToolResult:
        try:
            report = inspect_jwt(token)
        except ValueError as exc:
            return ToolResult(success=False, error=str(exc))
        lines = [
            f"Header: {json.dumps(report['header'])}",
            f"Payload: {json.dumps(report['payload'])}",
            f"Signature present: {report['signature_present']}",
        ]
        if report["timestamps_utc"]:
            lines.append(f"Timestamps (UTC): {json.dumps(report['timestamps_utc'])}")
        if report["warnings"]:
            lines.append("Audit notes:\n- " + "\n- ".join(report["warnings"]))
        if report["flags"]:
            lines.append("Flags found: " + ", ".join(report["flags"]))
        return ToolResult(text="\n".join(lines), data=report)


class CTFPatternScanTool(BaseTool):
    name = "ctf_pattern_scan"
    category = "ctf"
    description = "Scan pasted text, logs, or dumps for flags, JWTs, hashes, Base64/Hex blobs, URLs, and IPs."
    parameters_schema = {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
    }

    async def execute(self, text: str = "", **_: Any) -> ToolResult:
        if not text.strip():
            return ToolResult(success=False, error="Provide text to scan.")
        found = scan_patterns(text)
        lines = [f"{k}: {v}" for k, v in found.items() if v]
        if not lines:
            return ToolResult(success=True, text="No common CTF patterns (flags, JWTs, hashes, base64, hex, URLs, IPs) detected.", data=found)
        return ToolResult(text="\n".join(lines), data=found)


class CTFWebAnalyzeTool(BaseTool):
    name = "ctf_web_analyze"
    category = "ctf"
    description = "Offline static security review of user-pasted HTML/JS/HTTP/Python/PHP code snippets for authorized CTF learning."
    parameters_schema = {
        "type": "object",
        "properties": {"code": {"type": "string"}},
        "required": ["code"],
    }

    async def execute(self, code: str = "", **_: Any) -> ToolResult:
        if not code.strip():
            return ToolResult(success=False, error="Provide a code or HTTP snippet to analyze.")
        report = analyze_web_snippet(code)
        lines = [
            f"- [{f['severity'].upper()}] {f['category']} (x{f['count']}): {f['note']}"
            for f in report["findings"]
        ]
        if report["flags"]:
            lines.append("Flags found: " + ", ".join(report["flags"]))
        if report["jwts"]:
            lines.append(f"JWTs found: {len(report['jwts'])}")
        text = "\n".join(lines) if lines else "No obvious static security patterns matched."
        return ToolResult(text=text, data=report)


class CTFRSATool(BaseTool):
    name = "ctf_rsa"
    category = "code"
    description = (
        "Solve textbook-weak RSA puzzles from n, e and c: tiny exponent, small or close primes, Wiener, "
        "Pollard p-1, Pollard rho, or a known prime p."
    )
    parameters_schema = {
        "type": "object",
        "properties": {k: {"type": "string", "description": "decimal or 0x hex"} for k in ("n", "e", "c", "p")},
        "required": ["n", "e", "c"],
    }

    async def execute(self, n: Any = "", e: Any = "", c: Any = "", p: Any = "0", **_: Any) -> ToolResult:
        import asyncio

        try:
            numbers = [int(str(value).strip() or "0", 0) for value in (n, e, c, p)]
            how, message = await asyncio.to_thread(solve_rsa, *numbers)
        except ValueError as exc:
            return ToolResult(success=False, error=str(exc))
        raw = message.to_bytes((message.bit_length() + 7) // 8 or 1, "big")
        flags = [m.group().decode() for m in FLAG_RE.finditer(raw)]
        text = f"{how}\nmessage (integer): {message}\nmessage (bytes): {raw!r}"
        if flags:
            text += f"\nflag: {', '.join(flags)}"
        return ToolResult(
            text=text,
            data={"method": how, "message": str(message), "bytes_hex": raw.hex(), "flags": flags},
        )


class HashIdentifyTool(BaseTool):
    name = "hash_identify"
    category = "ctf"
    description = "List hash algorithms matching a digest's length/format along with hashcat (-m) and John the Ripper hints."
    parameters_schema = {"type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"]}

    async def execute(self, value: str = "", **_: Any) -> ToolResult:
        names = identify_hash(value[:1000])
        if not names:
            return ToolResult(success=False, error="The format does not match a common hash.")
        enriched = []
        for name in names:
            hc, jtr = _HASH_TOOL_HINTS.get(name, ("", ""))
            hint_parts = []
            if hc:
                hint_parts.append(f"hashcat -m {hc}")
            if jtr:
                hint_parts.append(f"john --format={jtr}")
            enriched.append(f"{name} ({', '.join(hint_parts)})" if hint_parts else name)
        return ToolResult(
            text="\n".join(enriched),
            data={"algorithms": names, "hints": {n: _HASH_TOOL_HINTS.get(n, ("", "")) for n in names}},
        )


class FileTriageTool(BaseTool):
    name = "file_triage"
    category = "workspace"
    description = (
        "Examine a workspace file without running it: type, extension check, hashes, entropy, strings, "
        "embedded files, data after the end marker, archive listing, ELF/PDF clues and flags."
    )
    parameters_schema = {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}

    def __init__(self, workspace: WorkspaceService) -> None:
        self.workspace = workspace

    async def execute(self, path: str = "", **_: Any) -> ToolResult:
        try:
            target = self.workspace.resolve(path)
            if not target.is_file():
                return ToolResult(success=False, error="That workspace file does not exist.")
            if target.stat().st_size > _MAX_FILE:
                return ToolResult(success=False, error="Triage is limited to 25 MB files.")
            report = triage(target.read_bytes(), filename=target.name)
        except (OSError, ValueError) as exc:
            return ToolResult(success=False, error=str(exc))
        lines = [f"{key}: {value}" for key, value in report.items() if value not in ([], "", None)]
        return ToolResult(text="\n".join(lines), data=report)
