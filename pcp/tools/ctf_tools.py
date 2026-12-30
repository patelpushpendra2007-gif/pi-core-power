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
import io
import lzma
import math
import re
import string
import zipfile
import zlib
from collections import Counter
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import unquote_to_bytes

from pcp.tools.base import BaseTool, ToolResult
from pcp.workspace.service import WorkspaceService

FLAG_RE = re.compile(rb"[A-Za-z0-9_]{2,20}\{[ -z|~]{1,200}\}")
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


def _score(data: bytes) -> float:
    """Rate how much bytes look like an answer. Printable English and flags score high."""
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
    return printable + letters * 0.4 + common * 0.8 + words * 0.35 + (4.0 if FLAG_RE.search(sample) else 0.0)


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
    hexed = re.sub(r"(?i)0x|\\x|[:,]", "", compact)
    if len(hexed) % 2 == 0 and re.fullmatch(r"[0-9A-Fa-f]+", hexed):
        yield "hex", bytes.fromhex(hexed)
    if re.fullmatch(r"[01]+", compact) and len(compact) % 8 == 0:
        yield "binary", int(compact, 2).to_bytes(len(compact) // 8, "big")
    numbers = re.findall(r"\d+", text)
    if len(numbers) >= 4 and re.fullmatch(r"[\d\s,;]+", text):
        if all(int(n) < 256 for n in numbers if len(n) <= 3) and all(len(n) <= 3 for n in numbers):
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
            yield f"caesar shift {shift}", _shift(text, shift).encode()
        lower, upper = string.ascii_lowercase, string.ascii_uppercase
        yield "atbash", text.translate(str.maketrans(lower + upper, lower[::-1] + upper[::-1])).encode()
        yield "rot47", "".join(chr(33 + (ord(c) + 14) % 94) if 33 <= ord(c) < 127 else c for c in text).encode()
    yield "reverse", data[::-1]
    if len(data) <= 20_000:
        for key in range(1, 256):
            yield f"xor 0x{key:02x}", data.translate(bytes(b ^ key for b in range(256)))


def _shift(text: str, shift: int) -> str:
    lower, upper = string.ascii_lowercase, string.ascii_uppercase
    table = str.maketrans(lower + upper, lower[shift:] + lower[:shift] + upper[shift:] + upper[:shift])
    return text.translate(table)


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


def keyed_decrypt(data: bytes, key: str, method: str) -> bytes:
    if not key:
        raise ValueError("This method needs a key.")
    if method == "xor":
        raw = key.encode()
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
    raise ValueError(f"Unknown keyed method '{method}'.")


def identify_hash(value: str) -> list[str]:
    text = value.strip()
    prefixes = (
        (r"\$2[abxy]\$\d\d\$.{53}", "bcrypt"), (r"\$argon2(id|i|d)\$.+", "Argon2"),
        (r"\$6\$.+", "SHA-512 crypt"), (r"\$5\$.+", "SHA-256 crypt"), (r"\$1\$.+", "MD5 crypt"),
        (r"\$y\$.+", "yescrypt"), (r"\$P\$.{31}", "phpass (WordPress)"),
        (r"\*[0-9A-F]{40}", "MySQL 4.1+"), (r"pbkdf2_sha256\$.+", "Django PBKDF2-SHA256"),
    )
    found = [name for pattern, name in prefixes if re.fullmatch(pattern, text)]
    if re.fullmatch(r"[0-9a-fA-F]+", text):
        found += {
            8: ["CRC-32"], 32: ["MD5", "NTLM", "MD4"], 40: ["SHA-1", "RIPEMD-160"], 56: ["SHA-224", "SHA3-224"],
            64: ["SHA-256", "SHA3-256", "BLAKE2s"], 96: ["SHA-384", "SHA3-384"],
            128: ["SHA-512", "SHA3-512", "BLAKE2b"],
        }.get(len(text), [])
    return found


def _iroot(value: int, degree: int) -> int:
    low, high = 0, 1 << (value.bit_length() // degree + 1)
    while low < high:
        middle = (low + high + 1) // 2
        if middle**degree <= value:
            low = middle
        else:
            high = middle - 1
    return low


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
        raise ValueError("No simple weakness found: try a factor database, a shared prime, or a related message.")
    name, p, q = found
    phi = p * (p - 1) if p == q else (p - 1) * (q - 1)
    if math.gcd(e, phi) != 1:
        raise ValueError(f"{name} gave p={p}, q={q}, but e shares a factor with phi, so there is no single d.")
    return f"{name}: p={p}, q={q}", pow(c, pow(e, -1, phi), n)


def entropy(data: bytes) -> float:
    if not data:
        return 0.0
    return -sum(n / len(data) * math.log2(n / len(data)) for n in Counter(data).values())


def triage(data: bytes) -> dict[str, Any]:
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
    if report["entropy"] > 7.5:
        notes.append("High entropy: compressed, encrypted or packed content.")
    if data.startswith(b"\x89PNG"):
        end = data.rfind(b"IEND")
        if end != -1 and len(data) > end + 8:
            notes.append(f"{len(data) - end - 8} bytes follow the PNG end marker at offset {end + 8}.")
        report["png_text"] = _png_text(data)
        notes.append("If nothing shows, look at the least significant bits of each colour channel.")
    if data.startswith(b"\xff\xd8"):
        end = data.rfind(b"\xff\xd9")
        if end != -1 and len(data) > end + 2:
            notes.append(f"{len(data) - end - 2} bytes follow the JPEG end marker at offset {end + 2}.")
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


class CTFDecodeTool(BaseTool):
    name = "ctf_decode"
    category = "ctf"
    description = (
        "Decode puzzle text. 'auto' peels nested base64/32/58/85, hex, binary, decimal, octal, morse, URL and "
        "compression, then tries Caesar, Atbash, ROT47, reverse and single-byte XOR. Use 'vigenere' or 'xor' with a key."
    )
    parameters_schema = {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "method": {"type": "string", "enum": ["auto", "vigenere", "xor"], "default": "auto"},
            "key": {"type": "string"},
            "input_is_hex": {"type": "boolean", "default": False},
        },
        "required": ["text"],
    }

    async def execute(
        self, text: str = "", method: str = "auto", key: str = "", input_is_hex: bool = False, **_: Any
    ) -> ToolResult:
        if not text.strip() or len(text) > _MAX_INPUT:
            return ToolResult(success=False, error=f"Give between 1 and {_MAX_INPUT} characters.")
        try:
            data = bytes.fromhex(re.sub(r"\s+", "", text)) if input_is_hex else text.strip().encode()
            if method != "auto":
                plain = keyed_decrypt(data, key, method).decode("utf-8", "replace")
                return ToolResult(text=plain, data={"text": plain})
        except ValueError as exc:
            return ToolResult(success=False, error=str(exc))
        results = auto_decode(data)
        if not results:
            return ToolResult(success=False, error="No readable decoding found. It may need a key or a custom cipher.")
        lines = [f"{' -> '.join(r['steps'])} (score {r['score']}): {r['text'][:400]}" for r in results]
        return ToolResult(text="\n".join(lines), data=results)


class CTFRSATool(BaseTool):
    name = "ctf_rsa"
    category = "code"
    description = (
        "Solve textbook-weak RSA puzzles from n, e and c: tiny exponent, small or close primes, Wiener, Pollard p-1, "
        "or a known prime p."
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
        text = f"{how}\nmessage (integer): {message}\nmessage (bytes): {raw!r}"
        return ToolResult(text=text, data={"method": how, "message": str(message), "bytes_hex": raw.hex()})


class HashIdentifyTool(BaseTool):
    name = "hash_identify"
    category = "ctf"
    description = "List the hash algorithms that a digest's length and format fit."
    parameters_schema = {"type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"]}

    async def execute(self, value: str = "", **_: Any) -> ToolResult:
        names = identify_hash(value[:1000])
        if not names:
            return ToolResult(success=False, error="The format does not match a common hash.")
        return ToolResult(text=", ".join(names), data=names)


class FileTriageTool(BaseTool):
    name = "file_triage"
    category = "workspace"
    description = (
        "Examine a workspace file without running it: type, hashes, entropy, strings, embedded files, "
        "data after the end marker, archive listing and flags."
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
            report = triage(target.read_bytes())
        except (OSError, ValueError) as exc:
            return ToolResult(success=False, error=str(exc))
        lines = [f"{key}: {value}" for key, value in report.items() if value not in ([], "", None)]
        return ToolResult(text="\n".join(lines), data=report)
