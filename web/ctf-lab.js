/* Pi Core Power 6.1 — Client-Side CTF Workbench (0 ms, Guest-Safe, Offline-Ready) */
(() => {
  const FLAG_RE = /\b[A-Za-z0-9_]{2,20}\{[ -z|~]{1,200}\}/g;
  const KNOWN_FLAG_RE = /(?:flag|ctf|picoctf|htb|thm|pcp|sec|cyber|hack|tryhackme|ductf|corctf|dice)\{[^}\r\n]{1,200}\}/i;
  const TRACKER_KEY = "pcp-ctf-tracker-v1";
  const B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
  const MORSE = {
    ".-": "A", "-...": "B", "-.-.": "C", "-..": "D", ".": "E", "..-.": "F", "--.": "G", "....": "H",
    "..": "I", ".---": "J", "-.-": "K", ".-..": "L", "--": "M", "-.": "N", "---": "O", ".--.": "P",
    "--.-": "Q", ".-.": "R", "...": "S", "-": "T", "..-": "U", "...-": "V", ".--": "W", "-..-": "X",
    "-.--": "Y", "--..": "Z", "-----": "0", ".----": "1", "..---": "2", "...--": "3", "....-": "4",
    ".....": "5", "-....": "6", "--...": "7", "---..": "8", "----.": "9", "..--.-": "_", "-.--.": "{",
    "-.--.-": "}",
  };
  const MORSE_REV = Object.fromEntries(Object.entries(MORSE).map(([k, v]) => [v, k]));
  const WORDS = ["the", "and", "flag", "ctf", "this", "that", "you", "key", "password", "secret", "hello", "pico"];

  const SIGNATURES = [
    [[0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a], "PNG image", [".png"]],
    [[0xff, 0xd8, 0xff], "JPEG image", [".jpg", ".jpeg"]],
    [[0x47, 0x49, 0x46, 0x38], "GIF image", [".gif"]],
    [[0x50, 0x4b, 0x03, 0x04], "ZIP archive (DOCX/XLSX/APK/JAR)", [".zip", ".docx", ".xlsx", ".apk", ".jar"]],
    [[0x25, 0x50, 0x44, 0x46, 0x2d], "PDF document", [".pdf"]],
    [[0x7f, 0x45, 0x4c, 0x46], "ELF executable", [".elf", ".so", ""]],
    [[0x4d, 0x5a], "Windows PE / DOS executable", [".exe", ".dll"]],
    [[0x1f, 0x8b, 0x08], "Gzip archive", [".gz", ".tgz"]],
    [[0x42, 0x5a, 0x68], "Bzip2 archive", [".bz2"]],
    [[0xfd, 0x37, 0x7a, 0x58, 0x5a, 0x00], "XZ archive", [".xz"]],
    [[0x37, 0x7a, 0xbc, 0xaf, 0x27, 0x1c], "7-Zip archive", [".7z"]],
    [[0x52, 0x61, 0x72, 0x21, 0x1a, 0x07], "RAR archive", [".rar"]],
    [[0xd4, 0xc3, 0xb2, 0xa1], "PCAP capture (LE)", [".pcap"]],
    [[0xa1, 0xb2, 0xc3, 0xd4], "PCAP capture (BE)", [".pcap"]],
    [[0x0a, 0x0d, 0x0d, 0x0a], "PCAPNG capture", [".pcapng"]],
    [[0x53, 0x51, 0x4c, 0x69, 0x74, 0x65], "SQLite database", [".db", ".sqlite", ".sqlite3"]],
    [[0x00, 0x61, 0x73, 0x6d], "WebAssembly module", [".wasm"]],
    [[0x52, 0x49, 0x46, 0x46], "RIFF container (WAV/AVI/WebP)", [".wav", ".avi", ".webp"]],
  ];

  const HASH_HINTS = {
    "CRC-32": ["11500", "CRC32"],
    MD5: ["0", "raw-md5"],
    NTLM: ["1000", "NT"],
    MD4: ["900", "raw-md4"],
    "SHA-1": ["100", "raw-sha1"],
    "RIPEMD-160": ["6000", "RIPEMD-160"],
    "SHA-224": ["1300", "Raw-SHA224"],
    "SHA3-224": ["17300", "Raw-SHA3-224"],
    "SHA-256": ["1400", "raw-sha256"],
    "SHA3-256": ["17400", "Raw-SHA3-256"],
    BLAKE2s: ["", "BLAKE2"],
    "SHA-384": ["10800", "raw-sha384"],
    "SHA3-384": ["17500", "Raw-SHA3-384"],
    "SHA-512": ["1700", "raw-sha512"],
    "SHA3-512": ["17600", "Raw-SHA3-512"],
    BLAKE2b: ["600", "Raw-Blake2"],
    bcrypt: ["3200", "bcrypt"],
    Argon2: ["", "Argon2"],
    "SHA-512 crypt": ["1800", "sha512crypt"],
    "SHA-256 crypt": ["7400", "sha256crypt"],
    "MD5 crypt": ["500", "md5crypt"],
    "Apache APR1": ["1600", "md5crypt"],
    "MySQL 4.1+": ["300", "mysql-sha1"],
    "Django PBKDF2-SHA256": ["10000", "Django"],
    "phpass (WordPress)": ["400", "phpass"],
    "Salted SHA-1 (SSHA)": ["111", "SSHA"],
  };

  const PLAYBOOKS = [
    {
      cat: "Encoding & Misc",
      desc: "Peel Base64/32/58, Hex, Binary, Morse, HTML entities, URL, ROT13/47, Atbash, Rail Fence, and XOR.",
      cmds: ["echo 'ZmxhZ3t0ZXN0fQ==' | base64 -d", "python3 -c \"print(bytes.fromhex('666c61677b746573747d').decode())\""],
      prompt: "Help me solve an encoding CTF challenge step by step and identify all layers: ",
    },
    {
      cat: "Cryptography",
      desc: "RSA (small e, Fermat, Wiener, Pollard p-1/rho), AES ECB/CBC, XOR key reuse, Vigenere (IoC), Affine.",
      cmds: ["python3 -c \"from Crypto.Util.number import long_to_bytes; print(long_to_bytes(12345))\"", "hashcat -m 0 -a 0 hash.txt rockyou.txt"],
      prompt: "Analyze this CTF cryptography challenge step by step, check common attacks, and provide a Python solver script: ",
    },
    {
      cat: "Forensics",
      desc: "Check magic bytes, metadata, trailing bytes after IEND/FFD9, embedded archives, PCAP streams, and entropy.",
      cmds: ["file challenge.bin && strings -n 6 challenge.bin | grep -iE 'flag|ctf'", "binwalk -e challenge.bin", "exiftool image.png"],
      prompt: "Walk me through triaging this CTF forensics artifact and list the safest offline commands: ",
    },
    {
      cat: "Steganography",
      desc: "Inspect PNG chunks, LSB planes, color channels, audio spectrograms, whitespace/zero-width chars.",
      cmds: ["zsteg -a image.png", "steghide extract -sf image.jpg", "pngcheck -v image.png"],
      prompt: "Guide me through solving a CTF steganography challenge step by step (what to check first): ",
    },
    {
      cat: "Web Security",
      desc: "Authorized lab review: source comments, JS sinks, JWT (alg:none/HS256), cookies, SQLi, SSTI, LFI, SSRF, IDOR.",
      cmds: ["curl -i https://lab.example/endpoint  # inspect headers/cookies", "python3 -m http.server 8000"],
      prompt: "Perform an authorized static security analysis of this CTF web snippet (explain detection + fix): ",
    },
    {
      cat: "Reverse Engineering",
      desc: "Check arch, bitness, stripped symbols, UPX packing, strings, disassembly, and Z3/angr constraint solving.",
      cmds: ["file chal && checksec --file=chal", "objdump -d -M intel chal | less", "upx -d packed_chal"],
      prompt: "Help me statically reverse engineer this owned CTF binary snippet and write a solver script: ",
    },
    {
      cat: "Binary Exploitation (Pwn)",
      desc: "Inspect mitigations (NX, Canary, PIE, RELRO), cyclic offset, format strings, ret2win, ROP, heap notes.",
      cmds: ["checksec --file=vuln", "python3 -c \"from pwn import *; print(cyclic(100))\"", "gdb -q ./vuln"],
      prompt: "Explain the vulnerability class and safe lab debugging steps (gdb/pwndbg) for this CTF pwn challenge: ",
    },
    {
      cat: "OSINT",
      desc: "Reverse image details, EXIF GPS coordinates, archive snapshots, public repo commits, DNS TXT records.",
      cmds: ["exiftool -gps* photo.jpg", "dig +short TXT example.com"],
      prompt: "Create a structured CTF OSINT verification checklist for this clue: ",
    },
    {
      cat: "CTF Web Coach (HINT / GUIDED / WALKTHROUGH)",
      desc: "Authorized-only web CTF mentor with Scope Gate, Attack Surface table, Source→Sink static review, epistemic tags ([OBSERVED]/[INFERRED]/[ASSUMPTION]), non-destructive probes, and CWE/OWASP fixes.",
      cmds: ["Use inside authorized labs only: picoCTF / HTB / TryHackMe / PortSwigger / local Docker"],
      prompt: "/ctf-web-coach Mode: HINT | Platform: [picoCTF/HTB/PortSwigger/local] | Status: [retired/live] | Target/Source: ",
    },
    {
      cat: "Privilege Escalation Audit (8-Repo Master)",
      desc: "Audit & harden sudo policy, SUID/SGID, capabilities, cron/PATH/wildcards, docker/lxd groups, writable configs, and outdated kernels (Ignitetechnologies).",
      cmds: ["find / -perm -4000 -type f 2>/dev/null  # audit SUID binaries", "getcap -r / 2>/dev/null  # audit Linux capabilities"],
      prompt: "/ctf-master-playbook Audit and explain hardening steps for this authorized Linux lab privilege-escalation scenario: ",
    },
    {
      cat: "Boot2Root, VulnHub & AD Labs",
      desc: "Structured enumeration, trust-boundary review, Active Directory hygiene (OSCP/CRTE/eCPPT style), and remediation notes (Vulnhub-CTF-Writeups + Pentest-Everything).",
      cmds: ["id && uname -a && ss -tulnp  # read-only local baseline", "cat /etc/os-release"],
      prompt: "/ctf-master-playbook Guide me through structured enumeration and defensive analysis for this authorized lab VM: ",
    },
    {
      cat: "Kernel Security & Mitigations",
      desc: "Conceptual Linux kernel memory-safety bug classes (UAF, OOB, races) and hardening checks: KASLR, SMEP, SMAP, KPTI, slab hardening (Kernel-Exploit-Dojo).",
      cmds: ["sysctl kernel.kptr_restrict kernel.dmesg_restrict", "grep -E 'smep|smap|pti' /proc/cpuinfo | head -n 1"],
      prompt: "/ctf-master-playbook Explain the kernel security concept, root cause, and mitigation checks for: ",
    },
    {
      cat: "AWD Defense & Writeup Template",
      desc: "Standardized CTF writeups (Dvd848 + perfectblue clarity & rigor) plus rapid backup/patch/verify AWD defense mindset (susers/Writeups).",
      cmds: ["cp -a app/ app.bak.$(date +%s)  # snapshot before patching"],
      prompt: "/ctf-master-playbook Generate a clean standardized CTF writeup (with detection & fix) for: ",
    },
    {
      cat: "PPP · Advanced Crypto",
      desc: "PRNG/xorshift, RSA/CRT edge cases, hash properties, ZKP audits, and algebraic cryptosystem modeling (pwning/public-writeup).",
      cmds: ["python3 -c \"import math; print(math.gcd(15, 25))\""],
      prompt: "/ppp-ctf-crypto Model this cryptosystem algebraically, find broken assumptions, and verify in Python: ",
    },
    {
      cat: "PPP · Reversing & Custom VMs",
      desc: "Custom architectures, VM bytecode lifters, disassemblers/assemblers, and Z3/SMT reasoning (defcon25-public snowball & clemency-as).",
      cmds: ["file chal && readelf -h chal", "strings -n 6 chal | head -n 40"],
      prompt: "/ppp-ctf-reversing Help me map this custom VM / binary architecture and design a minimal disassembler: ",
    },
    {
      cat: "PPP · Web & Parser Differentials",
      desc: "URL/path parsing mismatches, SSRF, WebSockets, SSTI, cookie/JWT boundaries, and minimal patches (rwctf2023 & codegate2024).",
      cmds: ["grep -rnE 'innerHTML|eval|render_template_string' ."],
      prompt: "/ppp-ctf-web Audit this web request pipeline for parser differentials and propose the smallest safe patch: ",
    },
    {
      cat: "PPP · Forensics & Aerospace",
      desc: "Hack-A-Sat telemetry framing, ECC/bit-flips, core dumps, orbital/systems modeling, and misc puzzles (hackasat2020-2022).",
      cmds: ["xxd -l 128 telemetry.bin", "tshark -r capture.pcap -q -z io,phs"],
      prompt: "/ppp-ctf-forensics-aerospace Decode this telemetry / forensics framing and write a clean read-only parser: ",
    },
    {
      cat: "PPP · Binary Hardening & Pwn",
      desc: "NX/PIE/Canary/RELRO mitigation audit, memory-safety bug classes, isolated sanitizer triage, and defensive fixes (pwning/docs).",
      cmds: ["checksec --file=binary", "gcc -fstack-protector-strong -D_FORTIFY_SOURCE=2 -Wl,-z,relro,-z,now -fPIE -pie app.c"],
      prompt: "/ppp-ctf-pwn-architecture Review protections, bug class, safe isolated debugging steps, and hardening flags for: ",
    },
    {
      cat: "PPP · CTF Design & Hosting",
      desc: "Fair challenge engineering, flag formats, container/xinetd isolation, timeouts, and playtesting checklists (pwning/docs).",
      cmds: ["docker run --rm --read-only --pids-limit=64 --memory=128m chal"],
      prompt: "/ppp-ctf-organizer Help me design, isolate, and playtest a fair CTF challenge for: ",
    },
    {
      cat: "CTF Wiki · Android / APK",
      desc: "AndroidManifest, exported components, DEX/Smali/jadx, JNI native .so libs, and mobile hardening (ctf-wiki/android).",
      cmds: ["apktool d app.apk && jadx -d out app.apk", "unzip -l app.apk | head -n 40"],
      prompt: "/ctf-wiki-android Analyze this Android APK / Smali / Manifest snippet safely and list hardening fixes: ",
    },
    {
      cat: "CTF Wiki · Blockchain & Solidity",
      desc: "EVM storage slots, reentrancy, tx.origin, delegatecall/proxy bugs, arithmetic, weak randomness, and EIP-712 (ctf-wiki/blockchain).",
      cmds: ["forge test  # run local Foundry audit checks"],
      prompt: "/ctf-wiki-blockchain Audit this Solidity smart contract for bug classes and write the safe patched version: ",
    },
    {
      cat: "CTF Wiki · AI / ML Security",
      desc: "Adversarial examples, data poisoning, model inversion, prompt injection, RAG boundaries, and safe ML triage (ctf-wiki/ai).",
      cmds: ["python3 -c \"import safetensors  # prefer safetensors over pickle\""],
      prompt: "/ctf-wiki-ai-security Review this AI/LLM workflow for security risks and recommend defense-in-depth controls: ",
    },
    {
      cat: "CTF Wiki · ICS / SCADA / OT",
      desc: "Purdue model segmentation, Modbus/TCP, S7comm, DNP3, BACnet, OPC UA offline PCAP analysis (ctf-wiki/ics).",
      cmds: ["tshark -r ot.pcap -Y 'modbus || s7comm || dnp3' | head -n 40"],
      prompt: "/ctf-wiki-ics-scada Inspect this offline ICS/SCADA packet summary and explain the OT protocol and hardening: ",
    },
    {
      cat: "CTF Wiki · Assembly & ELF/PE",
      desc: "x86-64/ARM/MIPS/RISC-V calling conventions, ELF PLT/GOT/relocations, PE IAT/TLS callbacks (ctf-wiki/assembly+executable).",
      cmds: ["readelf -h -l -S target", "objdump -d -M intel target | head -n 60"],
      prompt: "/ctf-wiki-asm-executable Annotate this assembly snippet / ELF or PE header and identify key functions & mitigations: ",
    },
    {
      cat: "CTF Wiki · Crypto Decision Tree",
      desc: "Classical, LFSR/RC4/CTR nonce reuse, AES ECB/CBC, RSA/DH/ECC, hash length extension, ECDSA nonces (ctf-wiki/crypto).",
      cmds: ["python3 -c \"from hashlib import sha256; print(sha256(b'test').hexdigest())\""],
      prompt: "/ctf-wiki-crypto-fundamentals Classify this cipher/crypto problem using the decision tree and verify a safe solution: ",
    },
    {
      cat: "CTF Wiki · Reverse Patterns",
      desc: "Crypto constants (AES S-box, TEA 0x9E3779B9, CRC32, MD5/SHA), .pyc/Go/.NET/WASM runtimes, mazes, obfuscation (ctf-wiki/reverse).",
      cmds: ["strings -n 6 chal | grep -iE 'upx|pyinstaller|wasm|flag'"],
      prompt: "/ctf-wiki-reverse-patterns Identify runtime, constants, or obfuscation pattern in this reversing snippet: ",
    },
    {
      cat: "CTF Wiki · Misc & Forensics",
      desc: "PNG IHDR CRC height/width, ZIP CRC32/pseudo-encryption, audio spectrogram/DTMF/SSTV, Volatility, PCAP (ctf-wiki/misc).",
      cmds: ["pngcheck -v image.png", "tshark -r capture.pcap -q -z io,phs"],
      prompt: "/ctf-wiki-misc-forensics Walk me through the exact forensics pipeline for this CTF artifact: ",
    },
    {
      cat: "CTF Wiki · Web & Runtime Map",
      desc: "SQLi/XSS/CSRF/SSRF, PHP type juggling/wrappers, plus Windows/macOS/browser/sandbox/IoT boundaries (ctf-wiki/web+pwn).",
      cmds: ["binwalk firmware.bin  # read-only firmware triage"],
      prompt: "/ctf-wiki-web-pwn-overview Review this web/PHP/runtime security question and provide defensive fixes: ",
    },
  ];

  let dialog = null;
  let lastTriageSummary = "";
  let currentFileBytes = null;
  let currentFileName = "";
  let chainRecipe = [];

  const esc = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));

  const notify = (msg) => {
    const n = document.getElementById("notice");
    if (!n) return;
    n.textContent = msg;
    n.classList.remove("hidden");
    clearTimeout(notify._t);
    notify._t = setTimeout(() => n.classList.add("hidden"), 3400);
  };

  async function copyText(text, label = "Copied!") {
    try {
      await navigator.clipboard.writeText(text);
      notify(label);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      notify(label);
    }
  }

  function extractFlags(text) {
    return [...new Set((String(text || "").match(FLAG_RE) || []).slice(0, 12))];
  }

  function scoreBytes(bytes) {
    if (!bytes.length) return 0;
    const sample = bytes.subarray(0, 2000);
    let printable = 0, letters = 0, common = 0;
    for (let i = 0; i < sample.length; i++) {
      const b = sample[i];
      if ((b >= 32 && b < 127) || b === 9 || b === 10 || b === 13) printable++;
      const ch = String.fromCharCode(b).toLowerCase();
      if ((b >= 65 && b <= 90) || (b >= 97 && b <= 122) || b === 32) letters++;
      if ("etaoinshr ".includes(ch)) common++;
    }
    const pRatio = printable / sample.length;
    if (pRatio < 0.85) return pRatio * 0.3;
    const str = new TextDecoder("latin1").decode(sample).toLowerCase();
    const wordHits = Math.min(4, WORDS.filter((w) => str.includes(w)).length);
    const flagBonus = KNOWN_FLAG_RE.test(str) ? 6.5 : FLAG_RE.test(str) ? 4.0 : 0;
    return pRatio + (letters / sample.length) * 0.4 + (common / sample.length) * 0.8 + wordHits * 0.35 + flagBonus;
  }

  const strToBytes = (s) => new TextEncoder().encode(s);
  const bytesToAscii = (b) => new TextDecoder("utf-8", { fatal: false }).decode(b);
  const bytesToHex = (b) => Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");

  function hexToBytes(hex) {
    const clean = hex.replace(/0x|\\x|[\s:,]/gi, "");
    if (!clean.length || clean.length % 2 !== 0 || !/^[0-9a-f]+$/i.test(clean)) return null;
    const out = new Uint8Array(clean.length / 2);
    for (let i = 0; i < out.length; i++) out[i] = parseInt(clean.slice(i * 2, i * 2 + 2), 16);
    return out;
  }

  function b64DecodeBytes(str) {
    try {
      let clean = str.replace(/\s+/g, "").replace(/-/g, "+").replace(/_/g, "/").replace(/=+$/, "");
      if (clean.length < 4 || clean.length % 4 === 1 || !/^[A-Za-z0-9+/]+$/.test(clean)) return null;
      clean += "=".repeat((4 - (clean.length % 4)) % 4);
      const bin = atob(clean);
      const out = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
      return out;
    } catch { return null; }
  }

  function b32DecodeBytes(str) {
    const alpha = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
    const clean = str.replace(/\s+/g, "").replace(/=+$/, "").toUpperCase();
    if (clean.length < 8 || !/^[A-Z2-7]+$/.test(clean)) return null;
    let bits = "";
    for (const ch of clean) bits += alpha.indexOf(ch).toString(2).padStart(5, "0");
    const out = [];
    for (let i = 0; i + 8 <= bits.length; i += 8) out.push(parseInt(bits.slice(i, i + 8), 2));
    return new Uint8Array(out);
  }

  function b58DecodeBytes(str) {
    const clean = str.replace(/\s+/g, "");
    if (clean.length < 6 || clean.length > 600) return null;
    let num = 0n;
    for (const ch of clean) {
      const idx = B58.indexOf(ch);
      if (idx < 0) return null;
      num = num * 58n + BigInt(idx);
    }
    const hex = num === 0n ? "" : num.toString(16);
    const padded = hex.length % 2 ? "0" + hex : hex;
    const body = padded ? hexToBytes(padded) : new Uint8Array(0);
    let zeros = 0;
    while (zeros < clean.length && clean[zeros] === "1") zeros++;
    const out = new Uint8Array(zeros + body.length);
    out.set(body, zeros);
    return out;
  }

  function shiftText(text, shift) {
    return text.replace(/[A-Za-z]/g, (ch) => {
      const base = ch <= "Z" ? 65 : 97;
      return String.fromCharCode(base + ((ch.charCodeAt(0) - base + shift) % 26 + 26) % 26);
    });
  }

  function atbashText(text) {
    return text.replace(/[A-Za-z]/g, (ch) => {
      const base = ch <= "Z" ? 65 : 97;
      return String.fromCharCode(base + (25 - (ch.charCodeAt(0) - base)));
    });
  }

  function rot47Text(text) {
    return [...text].map((ch) => {
      const c = ch.charCodeAt(0);
      return c >= 33 && c <= 126 ? String.fromCharCode(33 + ((c - 33 + 47) % 94)) : ch;
    }).join("");
  }

  function railfenceDecode(text, rails) {
    if (rails < 2 || rails >= text.length) return text;
    const pat = [];
    for (let i = 0; i < rails; i++) pat.push(i);
    for (let i = rails - 2; i > 0; i--) pat.push(i);
    const lens = new Array(rails).fill(0);
    for (let i = 0; i < text.length; i++) lens[pat[i % pat.length]]++;
    const chunks = [];
    let pos = 0;
    for (const c of lens) { chunks.push(text.slice(pos, pos + c)); pos += c; }
    const idx = new Array(rails).fill(0);
    let out = "";
    for (let i = 0; i < text.length; i++) {
      const r = pat[i % pat.length];
      out += chunks[r][idx[r]++];
    }
    return out;
  }

  function decodeHtmlEntities(text) {
    const d = document.createElement("textarea");
    d.innerHTML = text;
    return d.value;
  }

  function structuredDecodings(bytes) {
    const out = [];
    const text = new TextDecoder("latin1").decode(bytes).trim();
    if (!/^[\x09\x0a\x0d\x20-\x7e]+$/.test(text)) return out;
    const compact = text.replace(/\s+/g, "");
    if (compact.length < 4) return out;
    if (/&#(?:x[0-9a-f]+|\d+);|&(?:lt|gt|amp|quot|apos);/i.test(text)) {
      const u = decodeHtmlEntities(text);
      if (u !== text) out.push(["html-entities", strToBytes(u)]);
    }
    const hexed = hexToBytes(compact);
    if (hexed) out.push(["hex", hexed]);
    if (/^[01]+$/.test(compact) && compact.length % 8 === 0) {
      const bin = new Uint8Array(compact.length / 8);
      for (let i = 0; i < bin.length; i++) bin[i] = parseInt(compact.slice(i * 8, i * 8 + 8), 2);
      out.push(["binary", bin]);
    }
    if (/^[\d\s,;]+$/.test(text)) {
      const nums = text.match(/\d+/g) || [];
      if (nums.length >= 4 && nums.every((n) => n.length <= 3 && Number(n) < 256)) {
        out.push(["decimal", new Uint8Array(nums.map(Number))]);
      }
      if (nums.length >= 4 && nums.every((n) => /^[0-7]{2,3}$/.test(n) && parseInt(n, 8) < 256)) {
        out.push(["octal", new Uint8Array(nums.map((n) => parseInt(n, 8)))]);
      }
    }
    if (/^[.\-/|\s_]+$/.test(text) && (text.includes(".") || text.includes("-"))) {
      const parts = text.split(/[\s/|]+/).filter(Boolean);
      const chars = parts.map((p) => MORSE[p] || "");
      if (chars.length && chars.every(Boolean)) out.push(["morse", strToBytes(chars.join(""))]);
    }
    const b64 = b64DecodeBytes(compact);
    if (b64) out.push(["base64", b64]);
    const b32 = b32DecodeBytes(compact);
    if (b32) out.push(["base32", b32]);
    const b58 = b58DecodeBytes(compact);
    if (b58) out.push(["base58", b58]);
    if (/%[0-9a-f]{2}/i.test(text)) {
      try { out.push(["url", strToBytes(decodeURIComponent(text))]); } catch {}
    }
    return out;
  }

  function autoDecodeClient(input) {
    const startBytes = strToBytes(input.trim());
    const startKey = bytesToHex(startBytes.subarray(0, 200));
    const seen = new Set([startKey]);
    const layers = [{ steps: [], bytes: startBytes }];
    let frontier = layers.slice();

    for (let depth = 0; depth < 6; depth++) {
      const next = [];
      for (const layer of frontier) {
        for (const [name, decoded] of structuredDecodings(layer.bytes)) {
          if (!decoded.length || seen.size > 160) continue;
          const k = bytesToHex(decoded.subarray(0, 200)) + ":" + decoded.length;
          if (!seen.has(k)) {
            seen.add(k);
            next.push({ steps: [...layer.steps, name], bytes: decoded });
          }
        }
      }
      if (!next.length) break;
      layers.push(...next);
      frontier = next;
    }

    const ranked = layers.filter((l) => l.steps.length).map((l) => ({
      score: scoreBytes(l.bytes),
      steps: l.steps,
      text: bytesToAscii(l.bytes.subarray(0, 1200)),
    }));

    const topLayers = layers.slice().sort((a, b) => scoreBytes(b.bytes) - scoreBytes(a.bytes)).slice(0, 8);
    for (const layer of topLayers) {
      const raw = bytesToAscii(layer.bytes.subarray(0, 600));
      if (/[A-Za-z]/.test(raw)) {
        for (let s = 1; s < 26; s++) {
          const out = shiftText(raw, s);
          ranked.push({ score: scoreBytes(strToBytes(out)) - 0.25, steps: [...layer.steps, s === 13 ? "rot13" : `caesar+${s}`], text: out });
        }
        const ab = atbashText(raw);
        ranked.push({ score: scoreBytes(strToBytes(ab)) - 0.25, steps: [...layer.steps, "atbash"], text: ab });
        const r47 = rot47Text(raw);
        ranked.push({ score: scoreBytes(strToBytes(r47)) - 0.25, steps: [...layer.steps, "rot47"], text: r47 });
        if (raw.length >= 6 && raw.length <= 400) {
          for (let r = 2; r <= 5; r++) {
            const rf = railfenceDecode(raw, r);
            ranked.push({ score: scoreBytes(strToBytes(rf)) - 0.3, steps: [...layer.steps, `railfence-${r}`], text: rf });
          }
        }
      }
      const rev = [...raw].reverse().join("");
      ranked.push({ score: scoreBytes(strToBytes(rev)) - 0.2, steps: [...layer.steps, "reverse"], text: rev });
      if (layer.bytes.length <= 1024) {
        for (let k = 1; k < 256; k++) {
          const x = new Uint8Array(layer.bytes.length);
          for (let i = 0; i < layer.bytes.length; i++) x[i] = layer.bytes[i] ^ k;
          const sc = scoreBytes(x) - 0.35;
          if (sc >= 1.65) ranked.push({ score: sc, steps: [...layer.steps, `xor 0x${k.toString(16).padStart(2, "0")}`], text: bytesToAscii(x) });
        }
      }
    }

    const dedup = new Map();
    for (const item of ranked.sort((a, b) => b.score - a.score)) {
      if (item.score < 1.35) break;
      const key = item.text.slice(0, 120);
      if (!dedup.has(key)) dedup.set(key, item);
      if (dedup.size >= 8) break;
    }
    return [...dedup.values()].map((item) => ({ ...item, flags: extractFlags(item.text) }));
  }

  function applySingleTransform(text, op) {
    if (op === "b64d") { const b = b64DecodeBytes(text); return b ? bytesToAscii(b) : "[invalid base64]"; }
    if (op === "b64e") return btoa(unescape(encodeURIComponent(text)));
    if (op === "hexd") { const b = hexToBytes(text); return b ? bytesToAscii(b) : "[invalid hex]"; }
    if (op === "hexe") return bytesToHex(strToBytes(text));
    if (op === "urld") { try { return decodeURIComponent(text); } catch { return "[invalid URL encoding]"; } }
    if (op === "urle") return encodeURIComponent(text);
    if (op === "rot13") return shiftText(text, 13);
    if (op === "rot47") return rot47Text(text);
    if (op === "atbash") return atbashText(text);
    if (op === "rev") return [...text].reverse().join("");
    if (op === "bind") {
      const clean = text.replace(/\s+/g, "");
      if (!/^[01]+$/.test(clean) || clean.length % 8 !== 0) return "[invalid binary]";
      const arr = new Uint8Array(clean.length / 8);
      for (let i = 0; i < arr.length; i++) arr[i] = parseInt(clean.slice(i * 8, i * 8 + 8), 2);
      return bytesToAscii(arr);
    }
    if (op === "bine") return Array.from(strToBytes(text), (b) => b.toString(2).padStart(8, "0")).join(" ");
    if (op === "morse") return text.toUpperCase().split("").map((c) => MORSE_REV[c] || c).join(" ");
    return text;
  }

  function identifyHashClient(val) {
    const t = val.trim();
    const out = [];
    const rules = [
      [/^\$2[abxy]\$\d\d\$.{53}$/, "bcrypt"],
      [/^\$argon2(id|i|d)\$.+/, "Argon2"],
      [/^\$6\$.+/, "SHA-512 crypt"],
      [/^\$5\$.+/, "SHA-256 crypt"],
      [/^\$1\$.+/, "MD5 crypt"],
      [/^\$apr1\$.+/, "Apache APR1"],
      [/^\$P\$.{31}$/, "phpass (WordPress)"],
      [/^\*[0-9A-F]{40}$/, "MySQL 4.1+"],
      [/^pbkdf2_sha256\$.+/, "Django PBKDF2-SHA256"],
      [/^\{SSHA\}[A-Za-z0-9+/=]+$/, "Salted SHA-1 (SSHA)"],
    ];
    for (const [re, name] of rules) if (re.test(t)) out.push(name);
    if (/^[0-9a-f]+$/i.test(t)) {
      const map = {
        8: ["CRC-32"],
        32: ["MD5", "NTLM", "MD4"],
        40: ["SHA-1", "RIPEMD-160"],
        56: ["SHA-224", "SHA3-224"],
        64: ["SHA-256", "SHA3-256", "BLAKE2s"],
        96: ["SHA-384", "SHA3-384"],
        128: ["SHA-512", "SHA3-512", "BLAKE2b"],
      };
      if (map[t.length]) out.push(...map[t.length]);
    }
    return out;
  }

  function inspectJwtClient(token) {
    const clean = token.trim().replace(/^bearer\s+/i, "");
    const parts = clean.split(".");
    if (parts.length < 2 || !parts[0] || !parts[1]) throw new Error("Expected header.payload.signature JWT format.");
    const parseSeg = (seg) => {
      const bytes = b64DecodeBytes(seg);
      if (!bytes) throw new Error("Invalid Base64URL segment.");
      return JSON.parse(bytesToAscii(bytes));
    };
    const header = parseSeg(parts[0]);
    const payload = parseSeg(parts[1]);
    const sigPresent = parts.length === 3 && Boolean(parts[2]);
    const warnings = [];
    const alg = String(header.alg || "");
    if (alg.toLowerCase() === "none") warnings.push("alg is 'none' — unsigned JWT / alg-none confusion vector.");
    if (/^HS/i.test(alg)) warnings.push(`Symmetric algorithm (${alg}) — check weak secrets or RS→HS key confusion.`);
    if (!sigPresent) warnings.push("Signature segment is empty or missing.");
    for (const k of ["kid", "jku", "jwk", "x5u"]) {
      if (k in header) warnings.push(`Header includes '${k}' — audit server key lookup for injection/confusion.`);
    }
    const ts = {};
    for (const k of ["iat", "nbf", "exp"]) {
      if (typeof payload[k] === "number") ts[k] = new Date(payload[k] * 1000).toISOString();
    }
    if (!("exp" in payload)) warnings.push("No 'exp' claim — token may never expire.");
    else if (typeof payload.exp === "number" && payload.exp * 1000 < Date.now()) warnings.push("Token is expired (exp < now).");
    return { header, payload, sigPresent, timestamps: ts, warnings, flags: extractFlags(JSON.stringify({ header, payload })) };
  }

  function shannonEntropy(bytes) {
    if (!bytes.length) return 0;
    const freq = new Uint32Array(256);
    for (let i = 0; i < bytes.length; i++) freq[bytes[i]]++;
    let h = 0;
    for (let i = 0; i < 256; i++) {
      if (freq[i]) { const p = freq[i] / bytes.length; h -= p * Math.log2(p); }
    }
    return h;
  }

  function findBytes(haystack, needle, from = 0) {
    outer: for (let i = from; i <= haystack.length - needle.length; i++) {
      for (let j = 0; j < needle.length; j++) if (haystack[i + j] !== needle[j]) continue outer;
      return i;
    }
    return -1;
  }

  function extractStrings(bytes, minLen = 6, maxCount = 200) {
    const out = [];
    let start = -1;
    for (let i = 0; i <= bytes.length; i++) {
      const ok = i < bytes.length && bytes[i] >= 0x20 && bytes[i] <= 0x7e;
      if (ok && start === -1) start = i;
      else if (!ok && start !== -1) {
        if (i - start >= minLen) {
          out.push(new TextDecoder("ascii").decode(bytes.subarray(start, i)));
          if (out.length >= maxCount) return out;
        }
        start = -1;
      }
    }
    return out;
  }

  function hexDump(bytes, offset = 0, length = 512) {
    const lines = [];
    const end = Math.min(bytes.length, offset + length);
    for (let i = offset; i < end; i += 16) {
      const slice = bytes.subarray(i, Math.min(i + 16, end));
      const hex = Array.from(slice, (b) => b.toString(16).padStart(2, "0")).join(" ").padEnd(47, " ");
      const ascii = Array.from(slice, (b) => (b >= 32 && b < 127 ? String.fromCharCode(b) : ".")).join("");
      lines.push(`${i.toString(16).padStart(8, "0")}  ${hex}  |${ascii}|`);
    }
    return lines.join("\n");
  }

  function parsePngTextChunks(bytes) {
    const hits = [];
    let at = 8;
    while (at + 12 <= bytes.length && hits.length < 20) {
      const len = (bytes[at] << 24) | (bytes[at + 1] << 16) | (bytes[at + 2] << 8) | bytes[at + 3];
      if (len < 0 || at + 12 + len > bytes.length) break;
      const type = String.fromCharCode(bytes[at + 4], bytes[at + 5], bytes[at + 6], bytes[at + 7]);
      if (type === "tEXt" || type === "iTXt") {
        const txt = new TextDecoder("latin1").decode(bytes.subarray(at + 8, at + 8 + Math.min(len, 400)));
        hits.push(`${type}: ${txt.replace(/\0/, " = ")}`);
      }
      at += 12 + len;
    }
    return hits;
  }

  function sendToChat(promptText, switchToCtf = true) {
    const input = document.getElementById("promptInput");
    if (input) {
      input.value = promptText;
      input.focus();
    }
    if (switchToCtf) {
      const modeSel = document.getElementById("responseModeSelect");
      if (modeSel) {
        modeSel.value = "ctf";
        modeSel.dispatchEvent(new Event("change"));
      }
    }
    dialog?.close();
    notify("Prompt loaded in chat — press Send!");
  }

  // Flag & Notes Tracker (localStorage)
  function loadTracker() {
    try { return JSON.parse(localStorage.getItem(TRACKER_KEY) || "[]"); }
    catch { return []; }
  }
  function saveTracker(items) {
    localStorage.setItem(TRACKER_KEY, JSON.stringify(items));
  }
  function addFlagToTracker({ title = "Captured Flag", category = "Misc", flag = "", status = "solved", notes = "" }) {
    const items = loadTracker();
    if (flag && items.some((x) => x.flag === flag)) {
      notify("Flag is already in your CTF Tracker.");
      return;
    }
    items.unshift({
      id: Date.now().toString(36) + Math.random().toString(36).slice(2, 5),
      title: title.trim() || "Untitled Challenge",
      category,
      flag: flag.trim(),
      status,
      notes: notes.trim(),
      updated: new Date().toISOString(),
    });
    saveTracker(items);
    if (dialog?.open) renderTracker();
    notify("Saved to CTF Flag Tracker!");
  }

  function renderTracker() {
    const listEl = document.getElementById("ctfTrackerList");
    const statsEl = document.getElementById("ctfTrackerStats");
    if (!listEl || !statsEl) return;
    const items = loadTracker();
    const solved = items.filter((i) => i.status === "solved").length;
    statsEl.textContent = `${solved} solved · ${items.length} total`;
    if (!items.length) {
      listEl.innerHTML = `<p class="muted">No challenges tracked yet. Save flags from the Decoder, File Triage, or AI chat responses.</p>`;
      return;
    }
    listEl.innerHTML = items.map((item) => `
      <div class="ctf-tracker-item ${item.status === "solved" ? "solved" : ""}">
        <div class="ctf-candidate-head">
          <div>
            <strong>${esc(item.title)}</strong>
            <span class="tag-pill">${esc(item.category)}</span>
            <span class="ctf-status-pill ${esc(item.status)}">${esc(item.status)}</span>
          </div>
          <div class="ctf-row">
            ${item.flag ? `<button type="button" class="chip" data-copy-flag="${esc(item.flag)}">Copy Flag</button>` : ""}
            <button type="button" class="chip" data-cycle-id="${esc(item.id)}">Cycle Status</button>
            <button type="button" class="chip" data-del-id="${esc(item.id)}">Delete</button>
          </div>
        </div>
        ${item.flag ? `<div class="ctf-flag-hit">${esc(item.flag)}</div>` : ""}
        ${item.notes ? `<div class="muted" style="white-space:pre-wrap;">${esc(item.notes)}</div>` : ""}
      </div>
    `).join("");
    listEl.querySelectorAll("[data-copy-flag]").forEach((btn) => btn.addEventListener("click", () => copyText(btn.dataset.copyFlag, "Flag copied!")));
    listEl.querySelectorAll("[data-cycle-id]").forEach((btn) => btn.addEventListener("click", () => {
      const order = ["todo", "working", "solved"];
      const all = loadTracker();
      const target = all.find((x) => x.id === btn.dataset.cycleId);
      if (target) target.status = order[(order.indexOf(target.status) + 1) % order.length];
      saveTracker(all);
      renderTracker();
    }));
    listEl.querySelectorAll("[data-del-id]").forEach((btn) => btn.addEventListener("click", () => {
      saveTracker(loadTracker().filter((x) => x.id !== btn.dataset.delId));
      renderTracker();
    }));
  }

  function exportWriteupsMd() {
    const items = loadTracker();
    if (!items.length) { notify("Nothing to export yet."); return; }
    const md = [
      "# Pi Core Power 6.1 — CTF Writeups & Flags",
      "",
      ...items.map((x) => [
        `## ${x.title} (${x.category} · ${x.status.toUpperCase()})`,
        x.flag ? `- **Flag:** \`${x.flag}\`` : "- **Flag:** *(pending)*",
        x.notes ? `\n${x.notes}` : "",
        "",
      ].join("\n")),
    ].join("\n");
    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "pcp-ctf-writeups.md";
    a.click();
    URL.revokeObjectURL(url);
    notify("Exported pcp-ctf-writeups.md");
  }

  function renderDecoderResults() {
    const input = document.getElementById("ctfDecodeInput")?.value || "";
    const out = document.getElementById("ctfDecodeResults");
    if (!out) return;
    if (!input.trim()) {
      out.innerHTML = `<p class="muted">Paste Base64, Base32, Base58, Hex, Binary, Decimal, Octal, Morse, URL, HTML entities, Caesar/ROT13/ROT47, Atbash, Rail Fence, Reverse, or single-byte XOR.</p>`;
      return;
    }
    const results = autoDecodeClient(input);
    if (!results.length) {
      out.innerHTML = `<p class="muted">No automatic high-confidence decoding found. Try a keyed cipher (XOR / Vigenère) or ask the CTF AI!</p>`;
      return;
    }
    out.innerHTML = results.map((r) => `
      <div class="ctf-candidate ${r.flags.length ? "has-flag" : ""}">
        <div class="ctf-candidate-head">
          <div>
            <span class="ctf-step-pill">${esc(r.steps.join(" → "))}</span>
            <span class="tag-pill">Score ${r.score.toFixed(2)}</span>
          </div>
          <div class="ctf-row">
            <button type="button" class="chip" data-copy="${esc(r.text)}">Copy</button>
            ${r.flags.length ? `<button type="button" class="chip" data-save-flag="${esc(r.flags[0])}" data-save-note="${esc(r.steps.join(" -> "))}">Save Flag</button>` : ""}
            <button type="button" class="chip" data-explain="${esc(input.slice(0, 300))}" data-steps="${esc(r.steps.join(" -> "))}" data-decoded="${esc(r.text.slice(0, 200))}">Explain in AI</button>
          </div>
        </div>
        ${r.flags.length ? `<div>${r.flags.map((f) => `<span class="ctf-flag-hit">FLAG: ${esc(f)}</span>`).join(" ")}</div>` : ""}
        <pre class="ctf-output" style="max-height:110px;">${esc(r.text)}</pre>
      </div>
    `).join("");
    out.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", () => copyText(b.dataset.copy, "Decoded text copied!")));
    out.querySelectorAll("[data-save-flag]").forEach((b) => b.addEventListener("click", () => addFlagToTracker({ title: "Decoded Flag", category: "Encoding", flag: b.dataset.saveFlag, notes: `Solved via: ${b.dataset.saveNote}` })));
    out.querySelectorAll("[data-explain]").forEach((b) => b.addEventListener("click", () =>
      sendToChat(`Explain this CTF decoding step by step.\nInput: \`${b.dataset.explain}\`\nLayer chain: \`${b.dataset.steps}\`\nDecoded output: \`${b.dataset.decoded}\``)
    ));
  }

  function runKeyedCipher() {
    const input = document.getElementById("ctfKeyInput")?.value || "";
    const method = document.getElementById("ctfKeyMethod")?.value || "xor";
    const key = document.getElementById("ctfKeyValue")?.value || "";
    const inputHex = document.getElementById("ctfKeyInHex")?.checked;
    const keyHex = document.getElementById("ctfKeyIsHex")?.checked;
    const out = document.getElementById("ctfKeyOutput");
    if (!out) return;
    if (!input) { out.textContent = "Enter ciphertext/plaintext first."; return; }
    try {
      const data = inputHex ? hexToBytes(input) : strToBytes(input);
      if (!data) throw new Error("Invalid hex input.");
      let res = "";
      if (method === "xor") {
        const kBytes = keyHex ? hexToBytes(key) : strToBytes(key);
        if (!kBytes || !kBytes.length) throw new Error("Provide a valid XOR key.");
        const dec = new Uint8Array(data.length);
        for (let i = 0; i < data.length; i++) dec[i] = data[i] ^ kBytes[i % kBytes.length];
        res = bytesToAscii(dec);
      } else if (method === "vigenere") {
        const shifts = [...key.toLowerCase()].filter((c) => c >= "a" && c <= "z").map((c) => c.charCodeAt(0) - 97);
        if (!shifts.length) throw new Error("Vigenère key needs letters.");
        let idx = 0;
        res = bytesToAscii(data).replace(/[A-Za-z]/g, (ch) => shiftText(ch, -shifts[idx++ % shifts.length]));
      } else if (method === "railfence") {
        res = railfenceDecode(bytesToAscii(data), Math.max(2, parseInt(key, 10) || 2));
      } else if (method === "caesar") {
        res = shiftText(bytesToAscii(data), parseInt(key, 10) || 13);
      } else if (method === "affine") {
        const [a, b] = key.split(",").map((x) => parseInt(x.trim(), 10));
        if (!Number.isFinite(a) || !Number.isFinite(b)) throw new Error("Affine key format: a,b (e.g. 5,8)");
        let aInv = -1;
        for (let i = 1; i < 26; i++) if ((a * i) % 26 === 1) aInv = i;
        if (aInv === -1) throw new Error("'a' must be coprime with 26.");
        res = bytesToAscii(data).replace(/[A-Za-z]/g, (ch) => {
          const base = ch <= "Z" ? 65 : 97;
          return String.fromCharCode(base + ((aInv * (ch.charCodeAt(0) - base - b)) % 26 + 26) % 26);
        });
      }
      out.textContent = res;
    } catch (err) {
      out.textContent = `Error: ${err.message}`;
    }
  }

  function runChain() {
    const input = document.getElementById("ctfDecodeInput")?.value || "";
    const status = document.getElementById("ctfChainStatus");
    const out = document.getElementById("ctfChainOutput");
    if (!status || !out) return;
    status.textContent = chainRecipe.length ? `Recipe: ${chainRecipe.join(" → ")}` : "Recipe: (empty — click transforms above)";
    let val = input;
    for (const step of chainRecipe) val = applySingleTransform(val, step);
    out.textContent = chainRecipe.length ? val : "";
  }

  function runHashAndJwt() {
    const hashVal = document.getElementById("ctfHashInput")?.value || "";
    const hashOut = document.getElementById("ctfHashOutput");
    if (hashOut) {
      if (!hashVal.trim()) {
        hashOut.innerHTML = `<p class="muted">Paste MD5, SHA-1, SHA-256, SHA-512, bcrypt, Argon2, crypt, MySQL, etc.</p>`;
      } else {
        const names = identifyHashClient(hashVal);
        hashOut.innerHTML = names.length
          ? names.map((n) => {
              const [hc, jtr] = HASH_HINTS[n] || ["", ""];
              const cmd = hc ? `hashcat -m ${hc} hash.txt wordlist.txt` : jtr ? `john --format=${jtr} hash.txt` : "";
              return `<div class="ctf-candidate">
                <div class="ctf-candidate-head"><strong>${esc(n)}</strong>
                  ${cmd ? `<button type="button" class="chip" data-copy-cmd="${esc(cmd)}">Copy Command</button>` : ""}
                </div>
                ${cmd ? `<span class="muted" style="font-family:monospace;">${esc(cmd)}</span>` : ""}
              </div>`;
            }).join("")
          : `<p class="muted">No common hash format matched (length: ${hashVal.trim().length}).</p>`;
        hashOut.querySelectorAll("[data-copy-cmd]").forEach((b) => b.addEventListener("click", () => copyText(b.dataset.copyCmd, "Command copied!")));
      }
    }
  }

  async function runHashGen() {
    const txt = document.getElementById("ctfHashGenInput")?.value || "";
    const out = document.getElementById("ctfHashGenOutput");
    if (!out) return;
    if (!txt) { out.textContent = ""; return; }
    if (!window.crypto?.subtle) { out.textContent = "Web Crypto unavailable in this context."; return; }
    const enc = strToBytes(txt);
    const results = [];
    for (const alg of ["SHA-1", "SHA-256", "SHA-384", "SHA-512"]) {
      const digest = new Uint8Array(await crypto.subtle.digest(alg, enc));
      results.push(`${alg.padEnd(8)}: ${bytesToHex(digest)}`);
    }
    out.textContent = results.join("\n");
  }

  function runJwtInspect() {
    const tok = document.getElementById("ctfJwtInput")?.value || "";
    const out = document.getElementById("ctfJwtOutput");
    if (!out) return;
    if (!tok.trim()) { out.innerHTML = `<p class="muted">Paste a JWT (<code>header.payload.signature</code>) to inspect offline.</p>`; return; }
    try {
      const info = inspectJwtClient(tok);
      out.innerHTML = `
        ${info.flags.length ? `<div>${info.flags.map((f) => `<span class="ctf-flag-hit">FLAG: ${esc(f)}</span>`).join(" ")}</div>` : ""}
        ${info.warnings.map((w) => `<div class="ctf-warn-item">⚠ ${esc(w)}</div>`).join("")}
        <div class="ctf-grid-2">
          <div><small class="muted">HEADER</small><pre class="ctf-output">${esc(JSON.stringify(info.header, null, 2))}</pre></div>
          <div><small class="muted">PAYLOAD</small><pre class="ctf-output">${esc(JSON.stringify(info.payload, null, 2))}</pre></div>
        </div>
        <div class="muted">Signature present: <strong>${info.sigPresent ? "Yes" : "No"}</strong> ${Object.keys(info.timestamps).length ? `· UTC: ${esc(JSON.stringify(info.timestamps))}` : ""}</div>
      `;
    } catch (err) {
      out.innerHTML = `<div class="ctf-warn-item">${esc(err.message)}</div>`;
    }
  }

  async function triageFile(file) {
    const out = document.getElementById("ctfTriageOutput");
    if (!out || !file) return;
    if (file.size > 15 * 1024 * 1024) {
      out.innerHTML = `<div class="ctf-warn-item">Client-side triage is limited to 15 MB files.</div>`;
      return;
    }
    const buf = await file.arrayBuffer();
    const bytes = new Uint8Array(buf);
    currentFileBytes = bytes;
    currentFileName = file.name;

    let kind = "Unknown / raw data";
    let expectedExts = null;
    for (const [magic, label, exts] of SIGNATURES) {
      if (bytes.length >= magic.length && magic.every((v, i) => bytes[i] === v)) {
        kind = label;
        expectedExts = exts;
        break;
      }
    }
    const ext = file.name.includes(".") ? "." + file.name.split(".").pop().toLowerCase() : "";
    const notes = [];
    if (expectedExts && ext && !expectedExts.includes(ext)) {
      notes.push(`Extension mismatch! File is named *${ext} but magic bytes show ${kind}.`);
    }
    const ent = shannonEntropy(bytes);
    if (ent > 7.5) notes.push("High entropy (>7.5): likely compressed, encrypted, or packed.");

    let pngChunks = [];
    if (bytes[0] === 0x89 && bytes[1] === 0x50) {
      const iend = findBytes(bytes, [0x49, 0x45, 0x4e, 0x44]);
      if (iend !== -1 && bytes.length > iend + 8) notes.push(`${bytes.length - iend - 8} trailing bytes after PNG IEND (offset ${iend + 8})!`);
      pngChunks = parsePngTextChunks(bytes);
    }
    if (bytes[0] === 0xff && bytes[1] === 0xd8) {
      const eoi = findBytes(bytes, [0xff, 0xd9], Math.max(0, bytes.length - 4096));
      if (eoi !== -1 && bytes.length > eoi + 2) notes.push(`${bytes.length - eoi - 2} trailing bytes after JPEG FFD9 (offset ${eoi + 2})!`);
    }

    const embedded = [];
    for (const [magic, label] of SIGNATURES) {
      if (magic.length < 4) continue;
      const at = findBytes(bytes, magic, 1);
      if (at > 0) embedded.push(`0x${at.toString(16)} (${at}): ${label}`);
    }

    let sha256 = "unavailable";
    if (window.crypto?.subtle) {
      sha256 = bytesToHex(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)));
    }
    const allStrings = extractStrings(bytes, 6, 300);
    const flags = extractFlags(allStrings.join("\n"));
    const interesting = allStrings.filter((s) => /flag|ctf|passw|secret|key|http|\/bin\/|admin|correct/i.test(s)).slice(0, 30);

    lastTriageSummary = [
      `File: ${file.name} (${file.size} bytes)`,
      `Detected type: ${kind}`,
      `SHA-256: ${sha256}`,
      `Entropy: ${ent.toFixed(2)} / 8.00`,
      flags.length ? `Flags: ${flags.join(", ")}` : "",
      notes.length ? `Notes: ${notes.join(" | ")}` : "",
      embedded.length ? `Embedded signatures: ${embedded.slice(0, 8).join("; ")}` : "",
      pngChunks.length ? `PNG chunks: ${pngChunks.slice(0, 6).join("; ")}` : "",
      interesting.length ? `Interesting strings:\n${interesting.slice(0, 12).join("\n")}` : "",
    ].filter(Boolean).join("\n");

    out.innerHTML = `
      <div class="ctf-kv">
        <div class="ctf-kv-item"><strong>Detected Type</strong><span>${esc(kind)}</span></div>
        <div class="ctf-kv-item"><strong>Size</strong><span>${file.size.toLocaleString()} bytes</span></div>
        <div class="ctf-kv-item"><strong>Entropy</strong><span>${ent.toFixed(2)} / 8.00</span></div>
        <div class="ctf-kv-item"><strong>SHA-256</strong><span>${esc(sha256.slice(0, 28))}…</span></div>
      </div>
      <div class="ctf-meter" title="Shannon entropy"><span style="width:${Math.min(100, (ent / 8) * 100)}%"></span></div>
      ${flags.length ? `<div class="ctf-row">${flags.map((f) => `<span class="ctf-flag-hit">FLAG: ${esc(f)}</span>`).join(" ")}<button type="button" class="chip" id="ctfSaveTriageFlag">Save Flag</button></div>` : ""}
      ${notes.map((n) => `<div class="ctf-warn-item">⚠ ${esc(n)}</div>`).join("")}
      ${embedded.length ? `<div class="ctf-card"><h3>Embedded Signatures (binwalk-lite)</h3><pre class="ctf-output">${esc(embedded.join("\n"))}</pre></div>` : ""}
      ${pngChunks.length ? `<div class="ctf-card"><h3>PNG Metadata Chunks</h3><pre class="ctf-output">${esc(pngChunks.join("\n"))}</pre></div>` : ""}
      <div class="ctf-card">
        <h3><span>Strings &amp; Hex Inspector</span>
          <span class="ctf-row">
            <input id="ctfStrFilter" type="text" placeholder="Filter strings..." style="width:150px;min-width:100px;padding:4px 8px;" />
            <button type="button" class="chip" id="ctfSendTriageBtn">Send Report to AI</button>
          </span>
        </h3>
        <pre id="ctfStrOutput" class="ctf-output">${esc(allStrings.slice(0, 80).join("\n") || "(no printable strings >= 6 chars)")}</pre>
        <small class="muted">Hex Dump (first 512 bytes)</small>
        <pre class="ctf-output">${esc(hexDump(bytes, 0, 512))}</pre>
      </div>
    `;
    document.getElementById("ctfSaveTriageFlag")?.addEventListener("click", () => addFlagToTracker({ title: file.name, category: "Forensics", flag: flags[0], notes: `${kind}, entropy ${ent.toFixed(2)}` }));
    document.getElementById("ctfSendTriageBtn")?.addEventListener("click", () => sendToChat(`Analyze this client-side CTF file triage report and guide me to the flag:\n\n\`\`\`\n${lastTriageSummary}\n\`\`\``));
    document.getElementById("ctfStrFilter")?.addEventListener("input", (e) => {
      const q = e.target.value.toLowerCase();
      const filtered = q ? allStrings.filter((s) => s.toLowerCase().includes(q)) : allStrings.slice(0, 80);
      const target = document.getElementById("ctfStrOutput");
      if (target) target.textContent = filtered.slice(0, 120).join("\n") || "(no matches)";
    });
  }

  function runFreqAnalysis() {
    const text = document.getElementById("ctfFreqInput")?.value || "";
    const out = document.getElementById("ctfFreqOutput");
    if (!out) return;
    const letters = [...text.toLowerCase()].filter((c) => c >= "a" && c <= "z");
    if (letters.length < 2) { out.innerHTML = `<p class="muted">Paste ciphertext to compute Index of Coincidence (IoC) and letter frequencies.</p>`; return; }
    const counts = {};
    for (const c of letters) counts[c] = (counts[c] || 0) + 1;
    let sum = 0;
    for (const v of Object.values(counts)) sum += v * (v - 1);
    const ioc = sum / (letters.length * (letters.length - 1));
    const verdict = ioc >= 0.055 ? "English-like (~0.067) → likely Caesar / Monoalphabetic / Transposition" : ioc >= 0.042 ? "Mid IoC (0.042–0.054) → likely Polyalphabetic (Vigenère / short key)" : "Low IoC (<0.042) → likely Random / Compressed / Modern Cipher";
    const sorted = Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 13);
    const maxC = sorted[0]?.[1] || 1;
    out.innerHTML = `
      <div class="ctf-kv">
        <div class="ctf-kv-item"><strong>Letters</strong><span>${letters.length}</span></div>
        <div class="ctf-kv-item"><strong>Index of Coincidence</strong><span>${ioc.toFixed(4)}</span></div>
      </div>
      <div class="muted">${esc(verdict)}</div>
      <div class="ctf-bars">${sorted.map(([ch, cnt]) => `<div class="ctf-bar-col"><div class="ctf-bar-fill" style="height:${Math.max(4, Math.round((cnt / maxC) * 100))}%;" title="${ch}: ${cnt}"></div><span>${ch.toUpperCase()}</span></div>`).join("")}</div>
    `;
  }

  function runBaseConvert() {
    const val = (document.getElementById("ctfBaseInput")?.value || "").trim();
    const out = document.getElementById("ctfBaseOutput");
    if (!out) return;
    if (!val) { out.textContent = ""; return; }
    try {
      let n;
      if (/^0x[0-9a-f]+$/i.test(val)) n = BigInt(val);
      else if (/^0b[01]+$/i.test(val)) n = BigInt(val);
      else if (/^\d+$/.test(val)) n = BigInt(val);
      else {
        const hex = bytesToHex(strToBytes(val));
        n = BigInt("0x" + (hex || "0"));
      }
      const hex = n.toString(16);
      const padded = hex.length % 2 ? "0" + hex : hex;
      const b = hexToBytes(padded);
      const ascii = b ? bytesToAscii(b).replace(/[^\x20-\x7e]/g, ".") : "";
      out.textContent = `DEC  : ${n.toString(10)}\nHEX  : 0x${hex}\nBIN  : ${n.toString(2).slice(0, 128)}${n.toString(2).length > 128 ? "…" : ""}\nASCII: ${ascii}`;
    } catch (e) {
      out.textContent = `Error: ${e.message}`;
    }
  }

  function renderPlaybooks(query = "") {
    const grid = document.getElementById("ctfPlaybookGrid");
    if (!grid) return;
    const q = query.trim().toLowerCase();
    const list = q ? PLAYBOOKS.filter((p) => (p.cat + " " + p.desc + " " + p.cmds.join(" ")).toLowerCase().includes(q)) : PLAYBOOKS;
    grid.innerHTML = list.map((p) => `
      <div class="ctf-card">
        <h3>${esc(p.cat)}</h3>
        <div class="muted">${esc(p.desc)}</div>
        ${p.cmds.map((c) => `<div class="ctf-row" style="justify-content:space-between;gap:4px;"><code style="font-size:11px;word-break:break-all;color:#b7e5ff;">${esc(c)}</code><button type="button" class="chip" data-copy-cmd="${esc(c)}" style="padding:2px 7px;font-size:10px;">Copy</button></div>`).join("")}
        <button type="button" class="btn-secondary" data-pb-prompt="${esc(p.prompt)}" style="padding:6px 10px;font-size:11px;">Ask CTF AI</button>
      </div>
    `).join("");
    grid.querySelectorAll("[data-copy-cmd]").forEach((b) => b.addEventListener("click", () => copyText(b.dataset.copyCmd, "Command copied!")));
    grid.querySelectorAll("[data-pb-prompt]").forEach((b) => b.addEventListener("click", () => sendToChat(b.dataset.pbPrompt)));
  }

  function buildDialog() {
    dialog = document.createElement("dialog");
    dialog.id = "ctfLabDialog";
    dialog.className = "ctf-lab";
    dialog.setAttribute("aria-labelledby", "ctfLabTitle");
    dialog.innerHTML = `
      <div class="ctf-head">
        <div class="ctf-head-title">
          <h2 id="ctfLabTitle">CTF Workbench</h2>
          <span class="ctf-badge">0ms Client-Side · Offline Ready</span>
        </div>
        <div class="ctf-row">
          <button type="button" class="chip" id="ctfSwitchModeBtn">Enable CTF AI Mode</button>
          <button type="button" class="icon-btn" id="ctfCloseBtn" aria-label="Close CTF Workbench">✕</button>
        </div>
      </div>
      <div class="ctf-tabs" role="tablist">
        <button type="button" class="ctf-tab" role="tab" data-tab="decoder" aria-selected="true">Decoder &amp; Ciphers</button>
        <button type="button" class="ctf-tab" role="tab" data-tab="hashjwt" aria-selected="false">Hash &amp; JWT</button>
        <button type="button" class="ctf-tab" role="tab" data-tab="triage" aria-selected="false">File Triage</button>
        <button type="button" class="ctf-tab" role="tab" data-tab="playbooks" aria-selected="false">Crypto &amp; Playbooks</button>
        <button type="button" class="ctf-tab" role="tab" data-tab="tracker" aria-selected="false">Flag Tracker</button>
      </div>
      <div class="ctf-body">
        <section class="ctf-pane" data-pane="decoder">
          <div class="ctf-card">
            <h3><span>Auto-Decoder (Nested Layers + Ciphers)</span>
              <span class="ctf-row">
                <button type="button" class="chip" id="ctfLoadSampleBtn">Load Sample</button>
                <button type="button" class="btn-primary" id="ctfDecodeBtn" style="padding:5px 12px;font-size:12px;">Auto-Decode</button>
              </span>
            </h3>
            <textarea id="ctfDecodeInput" class="ctf-textarea" placeholder="Paste Base64, Base32, Base58, Hex, Binary, Morse, HTML entities, Caesar/ROT13/47, Atbash, Rail Fence, Reverse, or XOR..."></textarea>
            <div class="ctf-row" aria-label="Transform chain">
              <span class="muted">Chain:</span>
              <button type="button" class="chip" data-chain="b64d">B64 Dec</button>
              <button type="button" class="chip" data-chain="hexd">Hex Dec</button>
              <button type="button" class="chip" data-chain="urld">URL Dec</button>
              <button type="button" class="chip" data-chain="bind">Bin Dec</button>
              <button type="button" class="chip" data-chain="rot13">ROT13</button>
              <button type="button" class="chip" data-chain="atbash">Atbash</button>
              <button type="button" class="chip" data-chain="rot47">ROT47</button>
              <button type="button" class="chip" data-chain="rev">Reverse</button>
              <button type="button" class="chip" data-chain="b64e">B64 Enc</button>
              <button type="button" class="chip" data-chain="hexe">Hex Enc</button>
              <button type="button" class="chip" id="ctfChainClear">Clear</button>
            </div>
            <div id="ctfChainStatus" class="muted">Recipe: (empty — click transforms above)</div>
            <pre id="ctfChainOutput" class="ctf-output" style="display:none;"></pre>
            <div id="ctfDecodeResults" style="display:flex;flex-direction:column;gap:8px;"></div>
          </div>
          <div class="ctf-card">
            <h3>Keyed Cipher Solver</h3>
            <div class="ctf-row">
              <select id="ctfKeyMethod">
                <option value="xor">Repeating-Key XOR</option>
                <option value="vigenere">Vigenère Decrypt</option>
                <option value="caesar">Caesar Shift (+N)</option>
                <option value="railfence">Rail Fence Decrypt (rails)</option>
                <option value="affine">Affine Decrypt (a,b)</option>
              </select>
              <input id="ctfKeyValue" type="text" placeholder="Key (e.g. secret, 13, 3, or 5,8)" />
              <label class="muted" style="display:flex;align-items:center;gap:4px;"><input type="checkbox" id="ctfKeyInHex" /> Hex input</label>
              <label class="muted" style="display:flex;align-items:center;gap:4px;"><input type="checkbox" id="ctfKeyIsHex" /> Hex key</label>
              <button type="button" class="btn-secondary" id="ctfKeyRunBtn" style="padding:6px 12px;font-size:12px;">Decrypt</button>
            </div>
            <textarea id="ctfKeyInput" class="ctf-textarea" style="min-height:60px;" placeholder="Paste ciphertext..."></textarea>
            <pre id="ctfKeyOutput" class="ctf-output" style="min-height:42px;"></pre>
          </div>
        </section>

        <section class="ctf-pane" data-pane="hashjwt" hidden>
          <div class="ctf-grid-2">
            <div class="ctf-card">
              <h3>Hash Identifier (Hashcat &amp; John)</h3>
              <input id="ctfHashInput" type="text" placeholder="Paste hash digest..." />
              <div id="ctfHashOutput" style="display:flex;flex-direction:column;gap:6px;"></div>
            </div>
            <div class="ctf-card">
              <h3>Instant Hasher (Web Crypto)</h3>
              <input id="ctfHashGenInput" type="text" placeholder="Type text to hash..." />
              <pre id="ctfHashGenOutput" class="ctf-output" style="min-height:90px;"></pre>
            </div>
          </div>
          <div class="ctf-card">
            <h3>JWT Inspector &amp; Security Audit</h3>
            <textarea id="ctfJwtInput" class="ctf-textarea" style="min-height:68px;" placeholder="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."></textarea>
            <div id="ctfJwtOutput" style="display:flex;flex-direction:column;gap:8px;"></div>
          </div>
        </section>

        <section class="ctf-pane" data-pane="triage" hidden>
          <div class="ctf-card">
            <h3>Offline Challenge File Triage (Never Leaves Your Browser)</h3>
            <div id="ctfDropzone" class="ctf-dropzone" tabindex="0">
              <strong>Drop any CTF file here</strong> or click to browse (PNG, JPG, PDF, ZIP, ELF, PE, PCAP, bin — max 15 MB)
              <input id="ctfFileInput" type="file" hidden />
            </div>
            <div id="ctfTriageOutput" style="display:flex;flex-direction:column;gap:10px;">
              <p class="muted">Inspects magic bytes, extension mismatch, SHA-256, entropy, trailing data after PNG IEND / JPEG FFD9, embedded signatures, PNG chunks, strings, and hex dump.</p>
            </div>
          </div>
        </section>

        <section class="ctf-pane" data-pane="playbooks" hidden>
          <div class="ctf-grid-2">
            <div class="ctf-card">
              <h3>Frequency &amp; Index of Coincidence (IoC)</h3>
              <textarea id="ctfFreqInput" class="ctf-textarea" style="min-height:70px;" placeholder="Paste ciphertext to analyze letter distribution..."></textarea>
              <div id="ctfFreqOutput" style="display:flex;flex-direction:column;gap:8px;"></div>
            </div>
            <div class="ctf-card">
              <h3>BigInt / Base / ASCII Converter (RSA Ready)</h3>
              <input id="ctfBaseInput" type="text" placeholder="Decimal, 0xHex, 0bBinary, or ASCII text..." />
              <pre id="ctfBaseOutput" class="ctf-output" style="min-height:92px;"></pre>
            </div>
          </div>
          <div class="ctf-card">
            <h3><span>CTF Playbooks &amp; Safe Lab Commands</span><input id="ctfPlaybookSearch" type="text" placeholder="Filter categories..." style="width:180px;padding:4px 8px;" /></h3>
            <div id="ctfPlaybookGrid" class="ctf-playbook-grid"></div>
          </div>
        </section>

        <section class="ctf-pane" data-pane="tracker" hidden>
          <div class="ctf-card">
            <h3><span>Flag &amp; Writeup Tracker (Local Storage)</span><span class="tag-pill" id="ctfTrackerStats">0 solved · 0 total</span></h3>
            <div class="ctf-row">
              <input id="ctfTrackTitle" type="text" placeholder="Challenge name" />
              <select id="ctfTrackCat" style="max-width:140px;">
                <option>Encoding</option><option>Crypto</option><option>Web</option>
                <option>Forensics</option><option>Stego</option><option>Reversing</option>
                <option>Pwn</option><option>OSINT</option><option>Misc</option>
              </select>
              <input id="ctfTrackFlag" type="text" placeholder="flag{...}" />
              <button type="button" class="btn-primary" id="ctfTrackAddBtn" style="padding:6px 12px;font-size:12px;">Add</button>
              <button type="button" class="btn-secondary" id="ctfTrackExportBtn" style="padding:6px 12px;font-size:12px;">Export .md</button>
            </div>
            <div id="ctfTrackerList" style="display:flex;flex-direction:column;gap:8px;"></div>
          </div>
        </section>
      </div>
    `;
    document.body.appendChild(dialog);

    const tabs = dialog.querySelectorAll(".ctf-tab");
    tabs.forEach((tab) => tab.addEventListener("click", () => {
      tabs.forEach((t) => t.setAttribute("aria-selected", String(t === tab)));
      dialog.querySelectorAll(".ctf-pane").forEach((pane) => { pane.hidden = pane.dataset.pane !== tab.dataset.tab; });
      if (tab.dataset.tab === "tracker") renderTracker();
    }));

    document.getElementById("ctfCloseBtn").addEventListener("click", () => dialog.close());
    document.getElementById("ctfSwitchModeBtn").addEventListener("click", () => {
      const sel = document.getElementById("responseModeSelect");
      if (sel) { sel.value = "ctf"; sel.dispatchEvent(new Event("change")); }
      dialog.close();
      notify("CTF Solver mode activated!");
    });
    document.getElementById("ctfDecodeBtn").addEventListener("click", renderDecoderResults);
    document.getElementById("ctfDecodeInput").addEventListener("input", () => {
      clearTimeout(dialog._dt);
      dialog._dt = setTimeout(() => { renderDecoderResults(); if (chainRecipe.length) runChain(); }, 180);
    });
    document.getElementById("ctfLoadSampleBtn").addEventListener("click", () => {
      document.getElementById("ctfDecodeInput").value = "NjY2YzYxNjc3YjY4NjU2YzZjNmY3ZA==";
      renderDecoderResults();
    });
    dialog.querySelectorAll("[data-chain]").forEach((btn) => btn.addEventListener("click", () => {
      chainRecipe.push(btn.dataset.chain);
      document.getElementById("ctfChainOutput").style.display = "block";
      runChain();
    }));
    document.getElementById("ctfChainClear").addEventListener("click", () => {
      chainRecipe = [];
      document.getElementById("ctfChainOutput").style.display = "none";
      runChain();
    });
    document.getElementById("ctfKeyRunBtn").addEventListener("click", runKeyedCipher);
    document.getElementById("ctfHashInput").addEventListener("input", runHashAndJwt);
    document.getElementById("ctfHashGenInput").addEventListener("input", () => void runHashGen());
    document.getElementById("ctfJwtInput").addEventListener("input", runJwtInspect);

    const drop = document.getElementById("ctfDropzone");
    const fileIn = document.getElementById("ctfFileInput");
    drop.addEventListener("click", () => fileIn.click());
    drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileIn.click(); } });
    drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("is-drag"); });
    drop.addEventListener("dragleave", () => drop.classList.remove("is-drag"));
    drop.addEventListener("drop", (e) => {
      e.preventDefault();
      drop.classList.remove("is-drag");
      if (e.dataTransfer?.files?.[0]) void triageFile(e.dataTransfer.files[0]);
    });
    fileIn.addEventListener("change", () => { if (fileIn.files?.[0]) void triageFile(fileIn.files[0]); });

    document.getElementById("ctfFreqInput").addEventListener("input", runFreqAnalysis);
    document.getElementById("ctfBaseInput").addEventListener("input", runBaseConvert);
    document.getElementById("ctfPlaybookSearch").addEventListener("input", (e) => renderPlaybooks(e.target.value));

    document.getElementById("ctfTrackAddBtn").addEventListener("click", () => {
      addFlagToTracker({
        title: document.getElementById("ctfTrackTitle").value,
        category: document.getElementById("ctfTrackCat").value,
        flag: document.getElementById("ctfTrackFlag").value,
        status: document.getElementById("ctfTrackFlag").value.trim() ? "solved" : "todo",
      });
      document.getElementById("ctfTrackTitle").value = "";
      document.getElementById("ctfTrackFlag").value = "";
    });
    document.getElementById("ctfTrackExportBtn").addEventListener("click", exportWriteupsMd);

    renderDecoderResults();
    runHashAndJwt();
    runJwtInspect();
    runFreqAnalysis();
    renderPlaybooks();
    renderTracker();
  }

  function openCtfLab(tab = "") {
    if (!dialog) buildDialog();
    if (tab) {
      const btn = dialog.querySelector(`.ctf-tab[data-tab="${tab}"]`);
      if (btn) btn.click();
    }
    if (!dialog.open) dialog.showModal();
  }

  window.pcpCtfLab = {
    open: openCtfLab,
    extractFlags,
    saveFlag: addFlagToTracker,
    copyText,
  };

  document.addEventListener("DOMContentLoaded", () => {
    document.getElementById("openCtfLabBtn")?.addEventListener("click", () => openCtfLab());
  });
})();
