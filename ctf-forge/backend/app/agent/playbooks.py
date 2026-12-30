"""Short category playbooks that go into the system prompt."""

PLAYBOOKS: dict[str, str] = {
    "crypto": """\
1. Read the source. Write down what is known, what is unknown, and what is reused or small.
2. RSA: small e with no padding (integer e-th root), same n with two e (common modulus), same m to e recipients (CRT),
   close primes (Fermat), shared prime between moduli (gcd), small d (Wiener), smooth p-1, partial knowledge (Coppersmith).
3. XOR and stream ciphers: known plaintext is the flag prefix; a repeated key or nonce means XOR two ciphertexts.
4. Block modes: ECB repeats blocks, CBC allows bit flipping and padding oracles.
5. Classical: `decode auto`, `decode caesar`, `decode vigenere KEY`, frequency analysis.
6. Weak randomness: a time seed or LCG can be replayed. Use z3 when the state is only constrained.
Write the solver in Python (pycryptodome, sympy, gmpy2, z3) and print the decoded bytes.""",
    "reversing": """\
1. `file`, `strings`, then the triage summary. Check for UPX (`upx -d`), Python bytecode, or .NET.
2. Decompile: `ghidra-decompile FILE main`, or `r2 -A -q -c 'afl; pdf @ main' FILE`.
3. Find the success branch and work backwards to what the input must be.
4. Invert the transform in Python. If it is not invertible by hand, model it in z3, or let angr explore to the
   success address and avoid the failure address.
5. Dynamic check: `ltrace`, `strace`, or gdb in batch mode: `gdb -batch -ex 'b *ADDR' -ex 'r <<< INPUT' -ex 'x/s $rdi' FILE`.
Uploaded files are not executable: `cp FILE /tmp/x && chmod +x /tmp/x`. Confirm the answer by running the program.""",
    "pwn": """\
1. The triage card has checksec: canary, NX, PIE and RELRO decide which technique can work.
2. Find the bug in the decompiled code: gets/read overflow, printf(user_input), use-after-free, index out of range.
3. Offset: `cyclic 200`, crash, then `cyclic -l VALUE`.
4. No canary and no PIE: ret2win, or ROP to puts(got) to leak libc and then system("/bin/sh").
   Format string: leak with %p, write with fmtstr_payload. NX off: shellcode.
   On x86-64 add a single `ret` gadget when a call crashes on movaps (stack alignment).
5. Write a pwntools script. Test on a local copy first, then connect to the authorised target with remote(host, port).
Never use interactive(); send commands and read the reply with recvall(timeout=3).""",
    "web": """\
1. Only the listed targets are reachable. Read the page, its source, headers, cookies, robots.txt and JavaScript.
2. Read any source code given first: look for string-built SQL, templates from input, unsafe deserialisation, path joins.
3. SQL injection: test ' and compare `1=1` with `1=2`, then UNION. SSTI: {{7*7}}. Traversal: ../../../../flag.
   Command injection: ;id. JWT: alg none, weak HS256 secret. IDOR: change the id. SSRF: internal URLs.
4. Script the final request with python3 requests or curl and print the response.
Keep request rates low. Do not run denial-of-service or brute force beyond a short wordlist.""",
    "forensics": """\
1. Confirm the real type with `file`; repair broken magic bytes if it does not open.
2. Pcap: `tshark -r F -q -z io,phs`, then `-z conv,tcp`, follow streams (`-z follow,tcp,ascii,0`), `--export-objects http,DIR`.
   Look for data hidden in DNS names, ICMP payloads and timings.
3. Disk image: `mmls`, `fls -r`, `icat` for deleted files. Carving: `foremost -i F -o out`, `binwalk -e`.
4. Memory dump: `vol -f F windows.info`, then pslist, cmdline, filescan, dumpfiles.
5. Documents: exiftool, unzip Office files, `pdftotext`, and look for text after the end-of-file marker.""",
    "stego": """\
1. exiftool, `strings`, `binwalk`, and bytes after the image's end marker.
2. PNG/BMP: `zsteg -a F`, `pngcheck -v F`; a wrong height hides rows. Compare colour planes with Pillow.
3. JPEG: `steghide extract -sf F -p ''`, then `stegseek F WORDLIST`, then outguess.
4. Audio: spectrogram with `sox F -n spectrogram -o /tmp/s.png`, Morse, LSB of samples.
5. Text: trailing spaces or tabs, zero-width characters, first letters of lines.""",
    "osint": """\
The sandbox has no internet, so work only from the supplied files and what the user tells you.
1. Extract every identifier: EXIF GPS, camera, timestamps, usernames, document authors, languages, signs in images.
2. Convert GPS to decimal degrees and state the place it points to, with your confidence.
3. Say exactly which public lookup the user should do by hand, and what answer to bring back.
Never collect personal data about private people.""",
    "misc": """\
1. Identify the data: `file`, `decode auto @FILE`, entropy, strange alphabets.
2. Layers are common: decode, look again, repeat. Script it when there are many.
3. Jails: list what is allowed, then reach builtins through attributes (`().__class__.__mro__`).
4. QR and barcodes: `zbarimg -q F`. Images of text: `tesseract F -`. Esoteric languages: write a small interpreter.""",
}
