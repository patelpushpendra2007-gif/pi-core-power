"""Local Web Practice demonstrations. Only built-in samples enter either worker."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Lock

from pcp.core.access import current_access

_BANK = Path(__file__).resolve().parents[1] / "web" / "web-practice.json"
_WORKER = Path(__file__).with_name("practice_worker.py").resolve()
_LOCK = Lock()
CHOICES = ("all", *(str(n) for n in range(1, 11)))
USAGE = "Use `/web-basics solve 1` through `/web-basics solve 10`, or `/web-basics solve all`."


class PracticeError(Exception):
    """Only user-facing failure messages. Do not forward worker stderr into chat."""


def _run(job: str, samples: list[str]) -> list[list[str]]:
    if job not in ("python", "chromium"):
        raise PracticeError("Unknown practice check.")
    keep = ("SYSTEMROOT", "WINDIR", "HOME", "USERPROFILE", "LOCALAPPDATA",
            "PLAYWRIGHT_BROWSERS_PATH", "XDG_CACHE_HOME", "LANG")
    env = {key: os.environ[key] for key in keep if key in os.environ}
    env["PATH"] = os.defpath
    with tempfile.TemporaryDirectory(prefix="pcp-practice-") as scratch:
        env.update(TMP=scratch, TMPDIR=scratch, TEMP=scratch)
        try:
            proc = subprocess.run(
                [sys.executable, "-I", str(_WORKER), job],
                input=json.dumps(samples), capture_output=True, encoding="utf-8", errors="replace",
                shell=False, check=True, cwd=scratch, env=env, timeout=40 if job == "chromium" else 6,
            )
        except subprocess.TimeoutExpired as exc:
            raise PracticeError(f"{job} timed out. No answer was verified.") from exc
        except subprocess.CalledProcessError as exc:
            if job == "chromium":
                raise PracticeError(
                    "Chromium could not run. Check the local Playwright installation and run "
                    "`python -m playwright install --only-shell chromium` in the project environment."
                ) from exc
            raise PracticeError("Python could not process the built-in examples.") from exc
    rows = json.loads(proc.stdout)
    if not isinstance(rows, list) or len(rows) != len(samples) or not all(
        isinstance(row, list) and len(row) == 2 and all(isinstance(v, str) for v in row)
        for row in rows
    ):
        raise PracticeError("The practice worker returned an incomplete result.")
    return rows


def demonstrate(selection: str, language: str) -> str:
    """Return a Markdown report with results derived independently of the answer key."""
    access = current_access()
    if not access.owner or not access.local or os.environ.get("VERCEL"):
        raise PracticeError("Solve & Show is local only. Open Web Practice on this computer or use the local CLI.")
    if selection not in CHOICES:
        raise PracticeError(USAGE)
    if not _LOCK.acquire(blocking=False):
        raise PracticeError("A local demonstration is running. Please wait for it to finish.")
    try:
        questions = json.loads(_BANK.read_text(encoding="utf-8"))
        samples = [q["sample"] for q in questions]
        if len(samples) != 10 or any(not isinstance(s, str) or len(s) > 500 for s in samples):
            raise PracticeError("Expected the ten original practice examples.")
        terminal = _run("python", samples)
        browser = _run("chromium", samples)
        numbers = range(1, 11) if selection == "all" else [int(selection)]
        lang = "en" if language == "en" else "hinglish"
        blocks = []
        for number in numbers:
            i = number - 1
            question = questions[i]
            value, browser_note = browser[i]
            check, terminal_note = terminal[i]
            if value != check or question["options"].count(value) != 1:
                raise PracticeError(f"Question {number} could not be verified. No answer was selected.")
            letter = "ABC"[question["options"].index(value)]
            copy = question[lang]
            blocks.append(
                f"### {number}. {question['topic']}\n\n{copy['question']}\n\n"
                f"```text\n{question['sample']}\n```\n\n"
                f"- **Chromium** {browser_note} -> `{value}`\n"
                f"- **Python terminal** {terminal_note} -> `{check}`\n\n"
                f"**{letter}** `{value}`  {copy['why']}"
            )
        intro = ("Both local checks agree." if lang == "en" else "Dono local checks ka jawab match hua.")
        return f"**{len(blocks)} / {len(blocks)}** · {intro}\n\n" + "\n\n".join(blocks)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise PracticeError("Could not read the built-in Web Practice examples or results.") from exc
    finally:
        _LOCK.release()
