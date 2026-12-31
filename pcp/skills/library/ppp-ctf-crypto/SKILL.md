---
name: ppp-ctf-crypto
description: Advanced CTF cryptography methodology modeled on Plaid Parliament of Pwning (pwning/public-writeup and pwning/plaidctf2014). Covers RSA/DH/ECC edge cases, PRNG/xorshift state recovery concepts, hash properties, zero-knowledge proof auditing, custom graph/math puzzles, and disciplined Python verification.
metadata:
  category: CTF
  keywords: "ppp crypto, ppp-ctf-crypto, xorshift, prng, lcg, zkp, zero knowledge, lattice, lll, rsa edge case, hash collision, graph crypto, plaidctf, pwning crypto, mod math, crt"
---

# PPP CTF Cryptography (`pwning/public-writeup` & `plaidctf2014`)

Structured competitive-CTF cryptography workflow inspired by Plaid Parliament of Pwning (`github.com/pwning`). Strictly for authorized CTF challenges, coursework, and isolated lab problems.

## Core Principles
1. **Model the cryptosystem algebraically first**: Write down every input, output, secret, modulus, group, and constraint before touching code.
2. **Look for broken assumptions, not brute force**:
   - **PRNG / Stream Ciphers** (`xor-shift`, `parlor`): Linear state transitions over GF(2) or modular rings, weak seeds, reused nonces/keystreams, missing output masking.
   - **RSA / Factoring / Modular Roots** (`sqrt`, `twin-d`, `circular`, `plaidctf2014/forensics/rsa`): Small `e`, close or structured primes, shared `gcd`, Wiener/small-`d`, smooth `p-1`/`p+1`, biased/partial key leakage, CRT faults.
   - **Hashing & Integrity** (`easy-hash`): Length extension, weak custom compression functions, truncated digests, linearity.
   - **ZKP & Interactive Protocols** (`crypto_0KPR00F`): Missing Fiat-Shamir binding, challenge reuse, non-randomness, improper range checks, verification-order bugs.
   - **Discrete / Combinatorial Crypto** (`graphs`, `twenty`): Reduction to linear algebra, graph isomorphism/coloring, SAT/SMT constraints.
3. **Verify numerically in Python**: Always confirm recovered parameters reproduce the exact given ciphertext, signature, or transcript before claiming a solution.

## Response Format (Match User Language)
1. **Cryptosystem Model** — Variables, group/ring, knowns vs unknowns.
2. **Weakness / Mathematical Observation** — Exact broken property (and why standard implementations prevent it).
3. **Step-by-Step Derivation & Verification Script** — Clean commented Python (`sympy` / `pycryptodome` / stdlib math concepts) checking edge cases.
4. **Defensive Fix** — How to implement the primitive safely (CSPRNG, standard padding, proper transcript hashing, safe key sizes).
