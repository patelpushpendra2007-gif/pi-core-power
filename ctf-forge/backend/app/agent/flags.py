"""Flag formats, and the evidence rule: a flag counts only if a tool printed it."""
from __future__ import annotations

from dataclasses import dataclass, field

import regex  # like `re`, but with a timeout, because users may supply patterns

DEFAULT_FORMATS = ["flag{...}", "FLAG{...}", "CTF{...}", "picoCTF{...}", "HTB{...}"]
BODY = r"[ -z|~]{1,200}?"
PLACEHOLDER = regex.compile(
    r"[.\s_*xX?-]*|(?:(?:your|the|this|is|a|not|insert|some|actual|real|example|sample|redacted|fake|placeholder|dummy"
    r"|flag|here|goes|content|text|value|format)[\s_.-]*){1,6}", regex.I)


def compile_format(fmt: str) -> regex.Pattern[str]:
    """`picoCTF{...}` or, for experts, `re:<regular expression>`."""
    fmt = fmt.strip()
    if fmt.startswith("re:"):
        pattern = regex.compile(fmt[3:])
        if pattern.search("", timeout=0.2):
            raise ValueError("The pattern matches an empty string.")
        return pattern
    if "..." not in fmt or len(fmt) > 60 or not fmt.replace("...", "", 1).strip():
        raise ValueError("Write the format with ... where the secret goes, for example flag{...}")
    before, after = fmt.split("...", 1)
    # A prefix must not start mid-word: `myflag{x}` is not `flag{x}`.
    guard = r"(?<![A-Za-z0-9])" if before[:1].isalnum() else ""
    return regex.compile(guard + regex.escape(before) + BODY + regex.escape(after))


def is_placeholder(flag: str) -> bool:
    body = flag[flag.index("{") + 1:-1] if "{" in flag and flag.endswith("}") else flag
    return bool(PLACEHOLDER.fullmatch(body)) or len(set(body)) < 2


def squeeze(text: str) -> str:
    """Drop quotes, joins and spaces, so "fl""ag{x}" and 'fl'+'ag{x}' still match."""
    return regex.sub(r"""['"\s+\\,]""", "", text)


@dataclass
class FlagEvidence:
    """Tracks which flags real tool output showed.

    A model could "prove" an invented flag with `echo flag{guess}`. So text the
    model wrote (commands, files) is remembered, and a flag that first appeared
    there is refused. A flag that a tool printed first stays valid, even when
    the model repeats it later.
    """

    formats: list[str] = field(default_factory=lambda: list(DEFAULT_FORMATS))
    verified: dict[str, str] = field(default_factory=dict)  # flag -> where it was seen
    authored: str = ""

    def __post_init__(self) -> None:
        self._patterns = [compile_format(f) for f in self.formats]

    def find(self, text: str) -> list[str]:
        found: dict[str, None] = {}
        for pattern in self._patterns:
            try:
                for match in pattern.finditer(text, timeout=2):
                    if not is_placeholder(match.group()):
                        found[match.group()[:500]] = None
            except TimeoutError:
                continue
        return list(found)

    def note_authored(self, text: str) -> None:
        self.authored = (self.authored + "\n" + squeeze(text))[-400_000:]

    def was_authored(self, flag: str) -> bool:
        body = squeeze(flag[flag.index("{") + 1:-1] if "{" in flag and flag.endswith("}") else flag)
        return squeeze(flag) in self.authored or (len(body) >= 4 and body in self.authored)

    def observe(self, output: str, source: str) -> list[str]:
        """Scan real tool output; returns the flags seen for the first time."""
        new = [f for f in self.find(output) if f not in self.verified and not self.was_authored(f)]
        for flag in new:
            self.verified[flag] = source
        return new

    def check(self, flag: str) -> str | None:
        """None if the flag may be accepted, else the reason to give the model."""
        if flag in self.verified:
            return None
        if is_placeholder(flag):
            return "REJECTED: that is a placeholder, not a flag."
        if self.was_authored(flag):
            return ("REJECTED: you typed this text yourself in a command or file, so the output proves nothing. "
                    "Get the flag out of the challenge.")
        if self.find(flag) != [flag]:
            return f"REJECTED: it does not match the flag format ({', '.join(self.formats)})."
        return "REJECTED: this flag never appeared in any tool output. Do not guess. Run a command that prints it."
