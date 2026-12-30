# Contributing

Bug reports, ideas and pull requests are welcome, in English, Hindi or Hinglish.

## Set up

```bash
git clone https://github.com/patelpushpendra2007-gif/pi-core-power
cd pi-core-power
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[full,dev]"
pytest -q
```

The tests need no API key.

## Making a change

1. Open an issue first if the change is large.
2. Keep one topic in one pull request, and add a test for new behaviour.
3. After changing `web/`, run `python scripts/sync_web.py`, because Vercel serves the copy in `public/`.
4. Never commit keys or `.env`.

## Where things are

| Path | What it holds |
|---|---|
| `pcp/core/orchestrator.py` | The path of every message |
| `pcp/agents/code_agent.py` | The coding and CTF agent loop |
| `pcp/brain/` | Model providers |
| `pcp/tools/` | Tools the agents can call |
| `pcp/skills/` | Skill loading |
| `pcp/extensions/` | Plugins and Kilo Code setup |
| `pcp/api/security.py` | Sign-in, visitor limits |

By contributing you agree that your work is published under the MIT licence. Only add work that you wrote or that its
licence lets you share.
