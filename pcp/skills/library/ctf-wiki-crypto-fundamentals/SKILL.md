---
name: ctf-wiki-crypto-fundamentals
description: Complete CTF Wiki cryptography decision tree modeled on ctf-wiki (docs/crypto). Covers classical ciphers, stream ciphers (LFSR/RC4/CTR nonce reuse), block ciphers (ECB/CBC/padding), asymmetric crypto (RSA/DH/ECC/ElGamal), hash functions, signatures (ECDSA nonce reuse), certificates, and safe fixes.
metadata:
  category: CTF
  keywords: "ctf-wiki-crypto-fundamentals, block cipher, stream cipher, ecb, cbc, padding oracle, bit flipping, lfsr, rc4, ctr nonce reuse, ecdsa nonce, x509 certificate, elgamal, diffie hellman, classical cipher, attack summary, crypto decision tree"
---

# CTF Wiki — Cryptography Decision Tree (`ctf-wiki/docs/crypto`)

Structured cryptanalysis-and-defense decision tree modeled on CTF Wiki's `crypto` curriculum (`classical`, `streamcipher`, `blockcipher`, `asymmetric`, `hash`, `signature`, `certificate`, `attack-summary`). For authorized CTF challenges and learning.

## 1. Identify the Family First
| Family | Typical Signals | Key Weaknesses to Check | Safe Production Fix |
| --- | --- | --- | --- |
| **Classical** | Alphabetic ciphertext, high IoC (`~0.067`) or mid IoC (`0.045–0.055`) | Shift/affine/Atbash, Vigenère (Kasiski/IoC), rail-fence/transposition, Baconian, Hill | Never use for real confidentiality; use modern AEAD |
| **Stream (`LFSR`/`RC4`/`CTR`)** | Ciphertext length equals plaintext length, XOR-based | Nonce/IV/keystream reuse (`C1 ⊕ C2 = P1 ⊕ P2`), known-plaintext XOR, linear LFSR recovery (Berlekamp-Massey) | Unique random/counter nonces with ChaCha20-Poly1305 or AES-GCM |
| **Block (`AES`/`DES`)** | Length is a multiple of 8 or 16 bytes | **ECB** identical blocks leak patterns; **CBC** fixed IV / bit-flipping / PKCS#7 padding-oracle side channel | Use authenticated encryption (`AES-GCM`, `ChaCha20-Poly1305`) |
| **Asymmetric (`RSA`/`DH`/`ECC`)** | Large integers `(n, e, c)` or curve points `(p, a, b, G, P)` | RSA small `e`, close primes (Fermat), small `d` (Wiener), smooth `p-1` (Pollard), shared `gcd`, CRT issues; small-subgroup DH/ECC | RSA-2048+/3072+ with OAEP; standard curves (X25519/P-256) |
| **Hash / MAC** | Fixed-length hex digests, `H(secret || msg)` | Weak MD5/SHA-1 collisions, length extension on Merkle-Damgård hashes, non-constant-time comparison | SHA-256/SHA-3, HMAC/HKDF, Argon2id/scrypt for passwords |
| **Signatures (`ECDSA`/`DSA`/`RSA`)** | `(r, s)` pairs, certificate chains (`X.509`) | Nonce `k` reuse (`(s1-s2)` exposes `k` and private key!), biased nonces, textbook RSA signing without PSS | Deterministic RFC 6979 nonces or Ed25519; validate cert chains |

## 2. Step-by-Step Solving Workflow
1. Check **data format & lengths** (block alignment, hex vs base64, modulus bit length).
2. State the **exact mathematical relation** between plaintext, key/nonce, and ciphertext.
3. Run the **simplest verified test** (`ctf_decode`, `hash_identify`, `ctf_cipher`, `ctf_rsa`, or a short commented Python verification script).
4. Always **re-encrypt / verify** the recovered key or plaintext against the challenge data.

## Response Format (Match User Language)
1. **Cipher Family & Signals**
2. **Weakness Identified & Math Relation**
3. **Verification Steps / Python Script**
4. **Modern Defensive Replacement**
