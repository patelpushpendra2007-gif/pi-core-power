# CTF-Forge (work in progress)

A self-hosted assistant for authorized CTF challenges and personal labs. Not usable end to end yet.

| Part | State |
| --- | --- |
| `sandbox/` image and egress relay | built, isolation tests pass on real Docker |
| `backend/` accounts, uploads, triage, terminal, chat, writeup export | works through the API |
| `backend/` agent loop | known bug: a run that finds nothing can repeat until its step limit |
| `knowledge_base/`, `training/`, `benchmarks/` | empty |
| `frontend/`, `docker-compose.yml` | not started |

## Run the tests

```bash
docker build -t ctf-forge/sandbox:latest sandbox
docker build -t ctf-forge/egress:latest sandbox/egress
cd backend && pip install -r requirements-dev.txt && pytest
```

Three tests fail today: the agent bug above, one flag placeholder test, and the empty knowledge base.
