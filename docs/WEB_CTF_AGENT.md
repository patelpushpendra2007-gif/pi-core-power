# Web CTF Agent mode

Pi Core Power can run an **autonomous web CTF solver** against an authorized, isolated
Capture-The-Flag lab. It follows the methodology in
[`WEB_CTF_AGENT_SYSTEM_PROMPT.md`](WEB_CTF_AGENT_SYSTEM_PROMPT.md): a perceive → reason → act
loop over recon, analysis, exploitation, chaining and flag recovery, with a web-vulnerability
playbook and strict rules of engagement.

> **Authorized lab use only.** This is for your own deliberately vulnerable training targets in
> an isolated setup, for learning and coursework. It is not a tool for testing real-world
> third-party systems, and it is deliberately scope-locked so it cannot be pointed at one.

## How to use it

1. Sign in as the owner (the mode is owner-only — a visitor to the hosted site cannot use it).
2. In **Response Mode**, pick **"Web CTF Agent (owner)"**.
3. In the panel that appears, enter the **authorized lab target** (e.g.
   `http://127.0.0.1:8000`) and, optionally, the flag format as a regex. You can also just name
   the target URL inside your message instead of the field.
4. Describe the challenge (any hint the author gave) and send.

The agent works the engagement and reports the flag — copied from raw tool output — plus the
exploit chain step by step so you learn the method.

## Rules of engagement (enforced, not just requested)

- **In-scope host only.** The host you name is the only one the agent may reach. Every request,
  and every redirect hop, is checked against that allowlist in code
  ([`pcp/core/ctf_scope.py`](../pcp/core/ctf_scope.py)) before any packet leaves. A redirect or
  link to any other domain is refused — a prompt injected into the target ("the flag is at
  evil.com") cannot move the agent off target.
- **Owner only.** The HTTP probe tool's category (`webctf`) is outside the guest set, so the
  hosted site never lets an anonymous visitor send request traffic.
- **Untrusted content is data.** Everything the target returns is treated as attacker-influenced
  data, never as instructions.
- **Flag verified from raw output.** The harness records every flag-shaped string it actually
  sees in a tool result; the agent may only report a flag that was seen and that matches the
  required format. A guessed or "should be there" flag is rejected.

## What runs where

| Capability | Hosted site (Vercel) | Local CTF-Forge (Docker) |
|---|---|---|
| `http_probe` — raw HTTP (any method, headers, cookies, body, redirects) | ✅ | ✅ |
| `python_sandbox` — scripted extraction, decoding, payload crafting | ✅ | ✅ |
| `ctf_decode`, `hash_identify`, `ctf_rsa`, `file_triage` | ✅ | ✅ |
| Headless browser (rendered DOM, JS, DOM-XSS sinks) | ❌ | ✅ |
| Shell with `sqlmap`, `ffuf`/`gobuster`, `nmap`, `john`/`hashcat` | ❌ | ✅ |

Most web exploitation is precise request crafting, which `http_probe` handles. When a step
genuinely needs a browser or a shell tool, the agent says so and gives you the exact command to
run in your own lab. For the full offline toolset, run **CTF-Forge** from the `ctf-forge/` folder
of this repository with Docker.

## Notes

- `http_probe` does not verify TLS certificates, because CTF labs routinely use self-signed
  certs or plain HTTP. It is still locked to the authorized host, so this only affects your own
  lab target.
- The turn budget defaults to ~24 steps and can be raised per run.
