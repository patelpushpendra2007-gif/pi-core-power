---
name: ctf-wiki-asm-executable
description: Multi-architecture assembly (x86/x64, ARM, MIPS, RISC-V) and executable format (ELF, PE) reference guide modeled on ctf-wiki (docs/assembly and docs/executable). Covers calling conventions, endianness, ELF headers/PLT/GOT/relocations, PE headers/IAT/sections, and loader mechanics.
metadata:
  category: CTF
  keywords: "ctf-wiki-asm-executable, assembly, x86-64, arm64, mips, risc-v, calling convention, elf header, pe header, plt, got, iat, readelf, objdump, dynamic linking, relocation, section header, program header"
---

# CTF Wiki — Assembly & Executable Formats (`ctf-wiki/docs/assembly` & `executable`)

Compact multi-ISA and binary-format reference modeled on CTF Wiki's `assembly` (`x86-x64`, `arm`, `mips`, `risc-v`) and `executable` (`elf`, `pe`) sections. For reading, debugging, and auditing owned binaries and CTF challenges.

## 1. Calling Conventions Cheat Sheet
| Architecture | Integer / Pointer Args | Return Value | Stack Alignment / Frame Notes |
| --- | --- | --- | --- |
| **x86-64 (SysV Linux)** | `rdi, rsi, rdx, rcx, r8, r9` | `rax` | 16-byte aligned before `call`; `rip`-relative addressing |
| **x86-64 (Windows)** | `rcx, rdx, r8, r9` | `rax` | 32-byte shadow space reserved by caller |
| **x86 (32-bit cdecl)** | Stack (right-to-left) | `eax` | Caller cleans stack |
| **ARM (32-bit)** | `r0–r3`, then stack | `r0` | Return addr in `lr`; `pc` is `addr+8` in ARM mode |
| **AArch64 (ARM64)** | `x0–x7`, then stack | `x0` | Return addr in `x30` (`lr`); 16-byte `sp` alignment |
| **MIPS (32-bit)** | `$a0–$a3`, then stack | `$v0–$v1` | **Branch delay slot** executes instruction after branch/jump! |
| **RISC-V (RV64)** | `a0–a7`, then stack | `a0–a1` | Return addr in `ra`; zero register `x0` |

## 2. ELF Format Essentials (Linux / Android)
- **Header (`readelf -h`)**: Magic `\x7fELF`, class (32/64), endianness (LE/BE), `e_type` (`ET_EXEC` vs `ET_DYN`/PIE), `e_machine`, `e_entry`.
- **Program Headers (`readelf -l`)**: Runtime segments (`PT_LOAD`, `PT_DYNAMIC`, `PT_GNU_STACK` for NX, `PT_GNU_RELRO` for RELRO).
- **Section Headers (`readelf -S`)**: `.text` (code), `.rodata` (constants/strings), `.data` (initialized globals), `.bss` (zero-init globals), `.plt`/`.got`/`.got.plt` (lazy dynamic symbol resolution), `.symtab`/`.strtab` (present unless stripped).
- **Security Checks**: Inspect `NX`, `PIE`, `RELRO` (Partial vs Full), Stack Canary (`__stack_chk_fail`), and `RPATH`/`RUNPATH` hygiene.

## 3. PE Format Essentials (Windows)
- **Headers**: DOS Header (`MZ` + `e_lfanew`) → NT Signature (`PE\x00\x00`) → COFF File Header (arch, section count, timestamp) → Optional Header (`AddressOfEntryPoint`, `ImageBase`, `DllCharacteristics` for ASLR/DEP/CFG).
- **Data Directories**: Import Table (`IAT` — reveals API usage), Export Table (`EAT`), Resources (`.rsrc`), TLS Callbacks (run **before** `main`/entry point!).
- **Sections**: Check entropy per section (high entropy in `.text`/`.rsrc` indicates packing or embedded encrypted data) and RWX permissions.

## 4. Safe Read-Only Inspection Commands
```bash
file target && readelf -h -l -S target
objdump -d -M intel target | head -n 80
strings -n 6 target | grep -iE 'flag|key|pass|http'
```

## Response Format (Match User Language)
1. **ISA & Format Summary** — Architecture, endianness, format, entry point, sections, mitigations.
2. **Annotated Instruction / Header Breakdown** — Explain calling convention, branches, and memory references line by line.
3. **Key Observation & Next Static/Dynamic Check** — Exact function, section, or TLS/init hook to inspect next.
