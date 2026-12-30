# CTF-Forge

A self-hosted assistant for authorized CTF challenges and your own lab. You chat with it, upload challenge files, and
watch it work in a locked-down Linux sandbox. **For authorized CTFs and lab use only.**

> **Work in progress.** See [What is missing](#what-is-missing) before you rely on it.

## Start it

You need Docker with Compose v2.24 or newer, about 20 GB of free disk and 16 GB of RAM (or a GPU, or a hosted model).

```bash
cd ctf-forge
docker compose up --build
```

The first start builds the sandbox image and downloads the model (about 4.7 GB), so it takes a while.
Then open <http://localhost:8080>, create an account, and check that Settings shows Model and Sandbox as Ready.

To change the model, ports or limits, copy `.env.example` to `.env`. Hosted models work too: set
`FORGE_LLM_PROFILE=api`, `API_BASE_URL`, `API_MODEL` and `API_KEY`. Your prompts and tool output then go to that provider.

## How it fits together

```
Browser ──> web (nginx :8080)
              ├── /          UI (Next.js, exported to static files)
              └── /api, /ws  FastAPI backend
                               ├── PostgreSQL   accounts, chats, steps, audit log
                               ├── File store   uploads (volume)
                               ├── LLM          Ollama, vLLM or a hosted API
                               ├── Notes        ChromaDB
                               └── Sandbox manager (Docker)
                                     └── one container per challenge
                                           └── relay ──> only the host:port you allowed
```

## Isolation

- Each challenge has its own container: normal user, no capabilities, read-only system, CPU, memory, process and disk limits.
- No network by default. An allowed target is reached through a relay that connects to that one address only.
- No folder of your computer is mounted. Uploads are copied in, and hostile files are parsed inside the sandbox.
- Every command goes to an audit log. A flag counts only if a tool really printed it.

The backend holds the Docker socket, which equals admin rights on the machine. So the app listens on `127.0.0.1` only.
Before you open it to a network, add HTTPS, set `FORGE_COOKIE_SECURE=true` and close registration.
Containers share your kernel; for untrusted malware use gVisor (`FORGE_SANDBOX_RUNTIME=runsc`) or a separate VM.

## Development

```bash
docker compose build sandbox egress

cd backend && pip install -r requirements-dev.txt
uvicorn app.main:app --reload          # http://localhost:8000, SQLite in ../data
pytest

cd frontend && npm ci && npm run dev   # http://localhost:3000
```

### Browser tests

They use a scripted stand-in for the model, on port 8090. Signup is limited to 10 accounts per 5 minutes.

```bash
docker compose -p forge-test -f docker-compose.yml -f docker-compose.test.yml up --build --wait
cd frontend && npx playwright install chromium && npm run e2e
docker compose -p forge-test -f docker-compose.yml -f docker-compose.test.yml down -v
```

## What is missing

- **Known bug:** a Solve run that finds no flag can repeat its steps until the step limit. Use Stop, or lower the limit.
- The knowledge base is empty. Markdown files put in `knowledge_base/` are indexed at the next start.
- No training pipeline and no benchmark. The `ctf-forge` model in Settings does not exist yet.
- `docker compose down` removes the sandboxes. Their file volumes stay until you delete the challenge in the app.
- Not yet tried with a real language model. Three backend tests fail: the bug above, one flag placeholder check, and
  the empty knowledge base.
