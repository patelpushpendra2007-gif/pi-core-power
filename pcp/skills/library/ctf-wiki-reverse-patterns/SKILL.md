---
name: ctf-wiki-reverse-patterns
description: Reverse engineering pattern recognition guide modeled on ctf-wiki (docs/reverse). Covers identifying encodings/crypto constants (Base64/CRC32/MD5/TEA/AES), language runtimes (Python pyc, Go, Rust, .NET, Java, JS/WASM), packers/anti-debug concepts, obfuscation, maze solvers, and VM lifters.
metadata:
  category: CTF
  keywords: "ctf-wiki-reverse-patterns, identify crypto constants, aes sbox, tea xtea, pyc, uncompyle, go reverse, dotnet reverse, dnspy, anti debug, unpacking, control flow flattening, maze ctf, wasm reverse, obfuscation"
---

# CTF Wiki — Reverse Engineering Patterns (`ctf-wiki/docs/reverse`)

Rapid pattern-recognition workflow modeled on CTF Wiki's `reverse` curriculum (`identify-encode-encryption`, `language`, `maze`, `obfuscate`, `platform`, `tools`, `vm`). For authorized binaries, crackmes, and CTF reversing labs only.

## 1. Quick Crypto & Encoding Signature Table
Recognize common algorithms immediately by constants or tables inside `.rodata`/source:
- **Custom / Standard Base64**: 64-byte alphabet (`ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef...`) — watch for shuffled alphabets!
- **CRC-32**: Polynomial `0xEDB88320` (reflected) or `0x04C11DB7`.
- **MD5**: Init constants `0x67452301`, `0xEFCDAB89`, `0x98BADCFE`, `0x10325476`.
- **SHA-1**: Same 4 + `0xC3D2E1F0`.
- **SHA-256**: `0x6A09E667`, `0xBB67AE85`, `0x3C6EF372`, `0xA54FF53A` + 64 round constants starting `0x428A2F98`.
- **TEA / XTEA**: Delta constant **`0x9E3779B9`** (or negated `0x61C88647`).
- **AES**: 256-byte S-box starting `0x63, 0x7C, 0x77, 0x7B...` (inverse `0x52, 0x09, 0x6A, 0xD5...`).
- **RC4**: Two 256-byte KSA/PRGA loops swapping `S[i]` and `S[j]`.

## 2. Language Runtime Triage
| Runtime / Artifact | First Safe Inspection Step |
| --- | --- |
| **Python (`.pyc` / PyInstaller)** | Check magic header for Python version; inspect bytecode (`dis`) or extract archive contents safely without running |
| **Java (`.jar` / `.class`) / Kotlin** | Decompile with `jadx` / `cfr` / `procyon`; check `META-INF/MANIFEST.MF` |
| **.NET (C# / IL)** | Inspect managed metadata & IL cleanly (`ILSpy` / `dnSpy` / `monodis`) |
| **Go / Rust** | Recover function names (Go pclntab, Rust symbols), focus on `main.main` / user crate functions over runtime boilerplate |
| **WebAssembly (`.wasm`)** | Convert to readable text (`wasm2wat`) and inspect exports, linear memory, and data segments |
| **JavaScript / Electron** | Unpack `asar` safely, beautify, inspect string decoders / `eval` / source maps |

## 3. Classic Reverse Challenge Archetypes
- **Packers & Anti-Debug**: Check high-entropy sections, `UPX!` signatures, `ptrace(PTRACE_TRACEME)`, timing checks (`rdtsc`), `IsDebuggerPresent`, or TLS callbacks running before `main`.
- **Maze / State Graph**: Extract grid dimensions, walls vs open cells, start/end coordinates, and movement keys; solve deterministically with BFS/DFS in Python.
- **Obfuscation**: Control-flow flattening (dispatcher switch loop), opaque predicates, SMC (self-modifying code), custom VMs — trace the state variable and simplify one block at a time.

## Response Format (Match User Language)
1. **Binary / Runtime & Signatures Found**
2. **Algorithm / Control-Flow Breakdown** (quote verified constants/lines)
3. **Clean Python Solver / BFS / Inverse Script**
4. **Next Static/Dynamic Check**
