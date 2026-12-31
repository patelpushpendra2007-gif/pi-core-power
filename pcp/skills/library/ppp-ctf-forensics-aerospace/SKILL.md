---
name: ppp-ctf-forensics-aerospace
description: Forensics, aerospace/telemetry (Hack-A-Sat), AI-warmup, and misc CTF analysis workflow modeled on PPP (pwning/public-writeup hackasat2020-2022, codegate2024, plaidctf2014/forensics). Covers core dumps, protocol/packet framing, ECC/bit-flip analysis, telemetry decoding, and fast misc problem modeling.
metadata:
  category: CTF
  keywords: "ppp forensics, ppp-ctf-forensics-aerospace, hackasat, hack-a-sat, aerospace ctf, telemetry, bit flip, ccsds, crosslinks, core dump, curlcore, orbital, packet framing, signal decoding, ai warmup, misc automation"
---

# PPP Forensics, Aerospace (Hack-A-Sat) & Misc (`pwning/public-writeup`)

Workflow inspired by PPP's `hackasat2020/2021/2022` (`bit-flipper`, `crosslinks`, `navigation-rebooting`, `power-level`), `plaidctf2014/forensics` (`curlcore`), `thekey`, and `codegate2024` (`ai_ai_warmup`, `misc_trends_notification`). Strictly for user-provided artifacts and authorized CTF challenges.

## Core Methodology
1. **Artifact Inventory (Read-Only)**:
   - Identify file format by magic bytes, hashes, Shannon entropy, trailing bytes after end markers, embedded files, and ASCII/UTF-16 strings.
2. **Protocol & Telemetry Framing** (`Hack-A-Sat` / PCAP / RF / serial dumps):
   - Detect sync words, packet lengths, sequence counters, endianness, checksums/CRCs, and error-correction codes (Hamming/Reed-Solomon/parity/bit-flips).
   - Separate header/framing bytes from payload before decoding (`struct.unpack`, bit-stream slicing).
3. **Core Dumps & Memory Artifacts** (`curlcore`):
   - Inspect architecture, mapped memory regions, environment strings, open handles, and protocol buffers left in heap/stack regions.
4. **Systems / Physics / Orbital / AI Misc Problems**:
   - Restate constraints cleanly (power budgets, link schedules, graph routing like `crosslinks`, or prompt/model behavior in `ai_ai_warmup`).
   - Verify units (deg vs rad, bits vs bytes, UTC epochs, big vs little endian) before writing the solver.

## Response Format (Match User Language)
1. **Artifact / Protocol Classification** — Format, framing, units, and key signals.
2. **Decoding / Modeling Pipeline** — Step-by-step extraction or math model with intermediate checks.
3. **Reproducible Python Parser / Safe CLI Commands** — Clean read-only analysis code (`struct`, `zlib`, `tshark`, `binwalk`, `strings`).
4. **Verified Output & Next Check** — Confirmed finding or exact missing field/offset to inspect next.
