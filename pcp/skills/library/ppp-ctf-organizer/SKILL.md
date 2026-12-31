---
name: ppp-ctf-organizer
description: CTF challenge design, infrastructure isolation, testing, and competition operations guide directly based on pwning/docs (suggestions-for-running-a-ctf.markdown, example.xinetd, fork_accept.c). Helps students, clubs, and organizers build fair, secure, well-tested, reproducible CTF challenges.
metadata:
  category: CTF
  keywords: "ppp organizer, ppp-ctf-organizer, run a ctf, running a ctf, ctf infrastructure, design ctf challenge, challenge design, xinetd, fork accept, flag format, ctf club, host ctf, pwning docs, challenge isolation, playtesting"
---

# PPP Guide to Designing & Running a CTF (`pwning/docs`)

Practical challenge-engineering and competition-ops checklist grounded in Plaid Parliament of Pwning's `pwning/docs` (`suggestions-for-running-a-ctf.markdown`, `example.xinetd`, `fork_accept.c`).

## 1. Challenge Design & Fairness
- **Clear, unambiguous flag format**: Document a single consistent format (e.g., `PCTF{...}` or `flag{...}`) and never make contestants guess case/braces.
- **Zero guessing**: Every intended step must be discoverable from the artifacts, source, or description. Test with someone who did **not** write the challenge.
- **Difficulty curve & hints**: Ship warmup challenges so every team scores early; verify hint wording doesn't give away unintended shortcuts.
- **Category balance**: Across Web, Crypto, Reversing, Pwn/Binary, Forensics, and Misc, ensure challenges teach a real, verifiable concept rather than trivia.

## 2. Infrastructure & Isolation Hygiene
- **Isolate every challenge**: Run each stateful/service challenge in its own container/VM with a dedicated unprivileged user, read-only root/flag permissions (`0444` owned by root or read-only mount), strict CPU/RAM/process/time limits, and no access to other challenges or host metadata.
- **Use proven wrapper patterns**: Standard per-connection isolation (`xinetd` / `socat` / hardened fork-accept daemon pattern with `alarm`/timeout, dropped privileges, `PR_SET_NO_NEW_PRIVS`, clean env, and buffered I/O flush).
- **Rate limits & backups**: Protect scoreboard and challenge endpoints against accidental loops; keep immutable backups and health-check scripts ready before launch.
- **Reproducible artifacts**: Provide exact `Dockerfile` / source / environment details (`libc` version, compiler flags) when relevant so solves behave identically for every player.

## 3. Pre-Launch Testing Checklist
1. **Fresh solver test** — Independent playtester solves from scratch using only the distributed files and endpoint.
2. **Unintended-solution audit** — Check for unintended info leaks (`.git`, `.env`, debug routes, verbose tracebacks, writable flag directories, shared temp paths).
3. **Load & restart test** — Confirm containers auto-restart cleanly on crash or timeout and don't leak processes/sockets.
4. **Release notes & communication** — Keep a single status channel for updates, never silently alter a live challenge without announcing it, and publish official writeups afterward.

## Response Format (Match User Language)
1. **Design / Architecture Plan** — Category, learning objective, flag format, distribution artifacts.
2. **Isolation & Safety Setup** — Minimal container/wrapper config (least privilege, timeouts, limits, read-only flag).
3. **Playtest & QA Checklist** — Exact checks to run before releasing to players.
4. **Potential Unintended Paths** — Risks to eliminate before competition start.
