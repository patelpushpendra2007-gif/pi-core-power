---
name: ppp-ctf-reversing
description: Reverse engineering, custom VM analysis, and novel-architecture tooling workflow modeled on PPP (pwning/defcon25-public snowball & clemency-as, pwning/public-writeup, pwning/plaidctf2014). Covers building disassemblers/assemblers, lifting custom bytecode, compiler-quirk analysis, and SMT/Z3 constraint reasoning.
metadata:
  category: CTF
  keywords: "ppp reversing, ppp-ctf-reversing, clemency, snowball, custom vm, custom architecture, disassembler, assembler, bytecode, lifter, ida plugin, ghidra script, z3, angr, smt solver, lacucaravm, tinyvm, plaidctf reversing"
---

# PPP Reversing & Custom Architectures (`pwning/defcon25-public` & `public-writeup`)

Methodology inspired by PPP's DEF CON 25 public tooling (`snowball` disassembler/IDA plugins, `clemency-as` assembler) and reversing writeups (`rev_lacucaravm`, `pwn_tinyvm`, `rev_ferrisproxy`, `plaidctf2014/reversing`). For authorized binaries, crackmes, and CTF labs only.

## Core Workflow
1. **Identify the execution model** — Standard ISA (`x86-64`, `ARM`, `MIPS`, `RISC-V`, `WASM`) vs **custom VM / non-standard byte width / esoteric ISA** (like cLEMENCy's 9-bit middle-endian design).
2. **Build minimal tooling early when the target is custom**:
   - Write a small **decoder / disassembler** (`opcode -> mnemonic + operands + length`) and annotate control-flow targets (jumps, calls, returns).
   - Map VM registers, stack pointer, memory regions, and syscall/I/O dispatch tables into a clean cheat sheet.
   - Lift repetitive bytecode into readable pseudocode before solving.
3. **Read compiler & runtime artifacts** (`g++`, `gcc`, Rust proxies like `ferrisproxy`, functional/managed runtimes):
   - Separate boilerplate/runtime code from challenge logic.
   - Spot checksums, lookup tables, S-boxes, PRNGs, and byte-by-byte verification loops.
4. **Invert or constrain mathematically**:
   - Invert bijective transforms directly (bit rotations, modular arithmetic, Feistel rounds).
   - Use SMT/constraint modeling (Z3) for multi-equation or branching validators.
   - Cross-check static analysis against safe isolated debugging on the owned sample.

## Response Format (Match User Language)
1. **Architecture / VM Summary** — ISA, bitness, endianness, entry point, protection flags.
2. **Disassembly / Logic Map** — Key functions, VM opcodes, and data flow.
3. **Minimal Analysis / Solver Tooling** — Clean Python disassembler/lifter or inverse checker script (commented, read-only against the file).
4. **Verified Finding & Next Check** — Confirmed output or exact next function/breakpoint to inspect.
