---
name: ppp-ctf-web
description: Modern web, parser-differential, and API security review workflow modeled on PPP (pwning/public-writeup and pwning/plaidctf2014). Covers SSRF/URL parsing quirks, chat/WebSocket apps, framework/template bugs, deserialization, auth/session flaws, CSP/XSS defense, and minimal remediation.
metadata:
  category: CTF
  keywords: "ppp web, ppp-ctf-web, urlcheck, parser differential, ssrf, websocket, chatuwu, csp bypass, template injection, ssti, deserialization, cookie security, jwt flaw, framework security, plaidctf web, rwctf web"
---

# PPP Web & Parser-Differential Security (`pwning/public-writeup` & `plaidctf2014`)

Structured offline source-review and defensive lab analysis workflow inspired by PPP's web writeups (`urlcheck_v1/v2`, `angular-of-the-universe`, `web_chatuwu`, `web_thedarkportal`, `web_chas_wall`, `web_master_of_calculator`, `plaidctf2014/web`). Strictly for authorized CTF web apps, source code provided by the user, and isolated labs.

## Core Analysis Checklist
1. **Map the full request pipeline**:
   - Reverse proxy → framework router → middleware/auth → input parser → business logic → DB/template/HTTP client → browser renderer.
2. **Hunt for parser & canonicalization differentials** (`urlcheck`, proxy/app mismatches):
   - Compare how the **validator** parses a URL, path, header, JSON key, or filename vs how the **consumer** parses it (unicode normalization, backslash/slash, dot segments, duplicate keys, encoding order).
3. **Trace untrusted data to high-risk sinks**:
   - SQL/NoSQL queries, templates (SSTI), filesystem paths (traversal), outbound HTTP clients (SSRF), command wrappers, deserializers, and client DOM/WebSocket sinks (`innerHTML`, `eval`, `postMessage`, `window.open`).
4. **Check auth, session & origin boundaries**:
   - Cookie flags (`HttpOnly`, `Secure`, `SameSite`), CSRF tokens, JWT algorithms/key lookup, CORS/origin checks, race conditions on state transitions.
5. **Pair every issue with a concrete defensive fix**:
   - Canonicalize once before validation, enforce strict allowlists, parameterize queries, encode output per context, isolate outbound fetches, and lock down CSP headers.

## Response Format (Match User Language)
1. **Pipeline & Trust Boundaries** — Components and where untrusted input enters.
2. **Root-Cause Bug Class** — Exact code line/pattern causing the differential or flaw (separated from inferred hypotheses).
3. **Safe Verification Check** — Minimal non-destructive lab test case or static check.
4. **Hardening Patch** — Smallest clean fix that closes the root cause without breaking intended behavior.
