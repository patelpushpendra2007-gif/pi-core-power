"""Run bounded Web Practice calculations and compare the bundled answers."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import BoundedSemaphore, Lock

from pcp.core.access import current_access

_BANK = Path(__file__).resolve().parents[1] / "web" / "web-practice.json"
_WORKER = Path(__file__).with_name("practice_worker.py").resolve()
_LOCK = Lock()
_HOSTED_SLOTS = BoundedSemaphore(3)
_BROWSER_STEPS = (
    "URL.pathname + URL.search", "Relative URL", "FormData", "URLSearchParams.get",
    "DOM textContent", "JSON.parse and +", "Headers", "303 simulation",
    "304 simulation", "TextEncoder",
)
CHOICES = ("all", *(str(n) for n in range(1, 11)))
USAGE = ("Use `/web-basics ask` followed by your question. For the quiz, use "
         "`/web-basics solve 1` through `/web-basics solve 10`, or `/web-basics solve all`.")


class PracticeError(Exception):
    """Only user-facing failure messages. Do not forward worker stderr into chat."""


def _run(job: str, samples: list[str] | dict) -> list[list[str]]:
    if job not in ("python", "chromium", "example"):
        raise PracticeError("Unknown practice check.")
    keep = ("SYSTEMROOT", "WINDIR")
    if job == "chromium":
        keep += ("HOME", "USERPROFILE", "LOCALAPPDATA", "PLAYWRIGHT_BROWSERS_PATH", "XDG_CACHE_HOME", "LANG")
    env = {key: os.environ[key] for key in keep if key in os.environ}
    env["PATH"] = os.defpath
    with tempfile.TemporaryDirectory(prefix="pcp-practice-") as scratch:
        env.update(TMP=scratch, TMPDIR=scratch, TEMP=scratch)
        try:
            options = ["-I"] if job == "chromium" else ["-I", "-S"]
            proc = subprocess.run(
                [sys.executable, *options, str(_WORKER), job],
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
            raise PracticeError("Python could not complete the practice calculation.") from exc
    rows = json.loads(proc.stdout)
    expected = 1 if job == "example" else len(samples)
    if not isinstance(rows, list) or len(rows) != expected or not all(
        isinstance(row, list) and len(row) == 2 and all(isinstance(v, str) for v in row)
        for row in rows
    ):
        raise PracticeError("The practice worker returned an incomplete result.")
    return rows


def demonstrate(selection: str, language: str, browser_choices: str | None = None) -> str:
    """Return a Markdown report with results derived independently of the answer key."""
    access = current_access()
    local = access.owner and access.local and not os.environ.get("VERCEL")
    if selection not in CHOICES:
        raise PracticeError(USAGE)
    if not local and (not isinstance(browser_choices, str) or len(browser_choices) != 10
                      or any(c not in "ABC" for c in browser_choices)):
        raise PracticeError("Open Web Practice in the latest Web Studio and select Solve & Show for both checks.")
    gate = _LOCK if local else _HOSTED_SLOTS
    if not gate.acquire(blocking=False):
        raise PracticeError("Practice checks are busy. Please try again shortly.")
    try:
        questions = json.loads(_BANK.read_text(encoding="utf-8"))
        samples = [q["sample"] for q in questions]
        if len(samples) != 10 or any(not isinstance(s, str) or len(s) > 500 for s in samples):
            raise PracticeError("Expected the ten original practice examples.")
        # Only bundled data reaches the fixed program. No request data becomes a command or stdin.
        terminal = _run("python", samples)
        browser = _run("chromium", samples) if local else None
        engine = "Chromium" if local else "Browser"
        numbers = range(1, 11) if selection == "all" else [int(selection)]
        lang = "en" if language == "en" else "hinglish"
        blocks = []
        for number in numbers:
            i = number - 1
            question = questions[i]
            check, terminal_note = terminal[i]
            if browser is not None:
                value, browser_note = browser[i]
            else:
                # Client choices are untrusted indices. Use only the server's own option text.
                value = question["options"]["ABC".index(browser_choices[i])]
                browser_note = _BROWSER_STEPS[i]
            if value != check or question["options"].count(value) != 1:
                raise PracticeError(f"Question {number} could not be verified. No answer was selected.")
            letter = "ABC"[question["options"].index(value)]
            copy = question[lang]
            blocks.append(
                f"### {number}. {question['topic']}\n\n{copy['question']}\n\n"
                f"```text\n{question['sample']}\n```\n\n"
                f"- **{engine}** {browser_note} -> `{value}`\n"
                f"- **Python terminal** {terminal_note} -> `{check}`\n\n"
                f"**{letter}** `{value}`  {copy['why']}"
            )
        intro = ("Both local checks agree." if lang == "en" else "Dono local checks ka jawab match hua.")
        if not local:
            intro = ("Browser and Python agree." if lang == "en" else "Browser aur Python ka jawab match hua.")
        return f"**{len(blocks)} / {len(blocks)}** · {intro}\n\n" + "\n\n".join(blocks)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise PracticeError("Could not read the built-in Web Practice examples or results.") from exc
    finally:
        gate.release()
