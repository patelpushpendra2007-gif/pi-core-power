---
name: ctf-wiki-misc-forensics
description: Comprehensive Misc and Forensics checklist modeled on ctf-wiki (docs/misc). Covers encodings, PNG/JPEG/BMP/GIF stego & header checks, audio spectrograms/DTMF/SSTV, ZIP CRC32/structure, disk/memory forensics (Volatility), Wireshark/PCAP traffic analysis, and recon.
metadata:
  category: CTF
  keywords: "ctf-wiki-misc-forensics, misc ctf, zip crc32, png ihdr, height width fix, audio spectrogram, dtmf, sstv, volatility, memory dump, disk image, pcap forensics, tshark, wireshark, traffic analysis, image stego, archive forensics"
---

# CTF Wiki — Misc & Forensics Matrix (`ctf-wiki/docs/misc`)

Complete triage checklist modeled on CTF Wiki's `misc` section (`encode`, `picture`, `audio`, `archive`, `disk-memory`, `traffic`, `recon`). Strictly for user-provided challenge files and offline captures.

## 1. Images & Visual Stego (`picture`)
- **Magic bytes & structure**: Verify header vs extension, check chunk CRCs (`pngcheck -v`), verify **IHDR width/height** (cropped flags often have a valid CRC mismatch indicating modified height!).
- **Trailing & metadata data**: Check bytes after PNG `IEND` or JPEG `FF D9`, EXIF comments (`exiftool`), PNG `tEXt`/`iTXt`/`zTXt`, GIF frame delays.
- **Channel / bit-plane checks**: Inspect RGB/RGBA LSB planes (`zsteg -a` for PNG/BMP, `steghide` for JPEG), color histograms, QR/barcode repair.

## 2. Audio (`audio`)
- **Spectrogram first**: Check visual text hidden in frequency spectrum (Sonic Visualiser / Audacity / Python `scipy`/`matplotlib`).
- **Classic signals**: Morse code pulses, **DTMF** dial tones, **SSTV** (slow-scan TV images), LSB in uncompressed WAV samples, reversed audio tracks, ID3/RIFF metadata.

## 3. Archives (`archive`)
- **ZIP forensics**: Check pseudo-encryption flag bits (local vs central directory header mismatch!), **small-file CRC32 brute force** (≤4–6 bytes), archive comments, hidden directories, nested archives.
- **Broken headers**: Compare magic bytes and repair headers on a *copy* of the file.

## 4. Disk, Memory & Network Traffic (`disk-memory`, `traffic`)
- **Memory dumps**: Profile/OS detection → process tree, command history, clipboard, network sockets, dumped files/env vars (`Volatility 3`: `windows.pslist`, `windows.cmdline`, `windows.filescan`, `linux.pslist`).
- **Disk images**: Partition table (`mmls`/`fdisk -l`), filesystem timeline, deleted files (`fls`/`icat`/Autopsy), browser/shell histories.
- **PCAP / Traffic**: Protocol hierarchy (`tshark -r file.pcap -q -z io,phs`), follow HTTP/TCP streams, extract exported objects (HTTP/SMB/FTP), inspect DNS/ICMP payload exfiltration channels and USB HID keystroke timing/reports.

## 5. Encoding & Recon (`encode`, `recon`)
- Peel nested layers systematically (Base64/32/58/85, Hex, Binary, Octal, Decimal, URL, HTML, Morse, Baconian, zero-width Unicode whitespace, Brainfuck/JSFuck).

## Response Format (Match User Language)
1. **Artifact Category & First-Pass Signals**
2. **Step-by-Step Inspection Pipeline** (what passed vs what was ruled out)
3. **Read-Only Commands / Python Extraction Script**
4. **Verified Finding & Next Check**
