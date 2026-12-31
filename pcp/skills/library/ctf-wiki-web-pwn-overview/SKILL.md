---
name: ctf-wiki-web-pwn-overview
description: Cross-platform Web & Pwn fundamentals guide modeled on ctf-wiki (docs/web, docs/pwn, docs/introduction). Covers classic Web flaws (SQLi, XSS, CSRF, SSRF, PHP type juggling/wrappers) and cross-platform binary/runtime security boundaries (Linux, Windows, macOS, browser, sandbox, VM, hardware/IoT) with defensive fixes.
metadata:
  category: CTF
  keywords: "ctf-wiki-web-pwn-overview, php type juggling, php wrapper, sqli, xss, csrf, ssrf, browser security, sandbox escape concepts, virtualization security, iot firmware, windows security, macos security, ctf introduction, ctf roadmap"
---

# CTF Wiki — Cross-Platform Web & Runtime Security (`ctf-wiki/docs/web` & `pwn`)

High-level defensive map modeled on CTF Wiki's `introduction`, `web` (`sqli`, `xss`, `csrf`, `ssrf`, `php`), and cross-platform `pwn` categories (`linux`, `windows`, `macos`, `browser`, `sandbox`, `virtualization`, `hardware`). Educational, authorized-lab, and remediation-focused — never generates weaponized exploits.

## 1. Web Core Weaknesses & Defenses (`docs/web`)
| Class | Classic Root Cause | Safe Fix |
| --- | --- | --- |
| **SQL Injection** | String concatenation of user input into queries | Parameterized / prepared statements + least-privilege DB user |
| **XSS (Reflected/Stored/DOM)** | Unescaped output in HTML/JS/attribute contexts | Context-aware encoding, `textContent`, strict CSP |
| **CSRF** | State-changing requests lacking anti-CSRF token or `SameSite` | `SameSite=Lax/Strict`, synchronizer CSRF token, Origin check |
| **SSRF** | Server fetches user-supplied URLs without allowlist/IP checks | Strict domain/scheme allowlist, DNS resolution check blocking loopback/private/link-local IPs |
| **PHP Quirks** | Loose `==` comparison / type juggling, unsafe `include`, `unserialize`, stream wrappers | Strict `===`, `hash_equals()`, allowlisted file maps, JSON over `unserialize`, disable unused wrappers |

## 2. Cross-Platform Runtime Security Boundaries (`docs/pwn`)
- **Linux / macOS / Windows Userland**: Stack/heap memory safety, ASLR/DEP/NX/PIE/RELRO/CFG/CET mitigations, sandbox/seccomp/AppContainer policies, privilege-separation architecture.
- **Browser Engines**: Renderer vs broker isolation, site isolation, JIT type-confusion & DOM lifetime bugs, V8/SpiderMonkey/JavaScriptCore hardening.
- **Sandboxes & Virtualization**: Syscall allowlists (`seccomp-bpf`), namespace/cgroup boundaries, hypervisor device-emulation attack surface, keeping guest/host interfaces minimal.
- **Hardware & IoT Firmware**: Read-only firmware triage (`binwalk`), filesystem extraction, hardcoded creds/debug UART awareness, signed boot/OTA updates, disabled unused services.

## 3. Beginner CTF Roadmap (`docs/introduction`)
1. **Misc & Encoding** → Master formats, `strings`, hex, Base64/XOR, PCAP basics.
2. **Web & Crypto Basics** → HTTP/cookies/JWT/source reading + modular arithmetic & classical ciphers.
3. **Reversing & Assembly** → ELF/PE headers, calling conventions, reading decompiled C/Python.
4. **Defensive Systems & Audits** → Mitigations (`NX`/`PIE`/`Canary`/`RELRO`), smart contracts, Android, ICS, and AI safety.

## Response Format (Match User Language)
1. **Category & Trust Boundary**
2. **Root-Cause Concept & Detection Cues**
3. **Safe Verification Check** (read-only/static/lab test)
4. **Hardening / Patch Recommendation**
