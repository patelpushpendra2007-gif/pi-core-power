"""Split Markdown into chunks along its headings."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import yaml


@dataclass
class Chunk:
    text: str
    heading: str


def front_matter(text: str) -> tuple[dict[str, Any], str]:
    if match := re.match(r"---\n(.*?)\n---\n", text, re.S):
        try:
            meta = yaml.safe_load(match[1])
        except yaml.YAMLError:
            meta = None
        if isinstance(meta, dict):
            return meta, text[match.end():]
    return {}, text


def _pieces(section: str, limit: int) -> list[str]:
    """Split at blank lines, never inside a code fence unless one block alone is too long."""
    blocks: list[str] = []
    current: list[str] = []
    fenced = False
    for line in section.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if not line.strip() and not fenced:
            blocks.append("\n".join(current))
            current = []
        else:
            current.append(line)
    blocks.append("\n".join(current))
    out: list[str] = [""]
    for block in filter(str.strip, blocks):
        for part in (block[i:i + limit] for i in range(0, len(block), limit)):
            if out[-1] and len(out[-1]) + len(part) > limit:
                out.append("")
            out[-1] = f"{out[-1]}\n\n{part}".strip()
    return [p for p in out if p]


def chunk_markdown(text: str, limit: int = 1400) -> list[Chunk]:
    chunks: list[Chunk] = []
    trail: list[str] = []
    fenced = False
    body: list[str] = []

    def flush() -> None:
        heading = " > ".join(filter(None, trail))
        chunks.extend(Chunk(piece, heading) for piece in _pieces("\n".join(body), limit))
        body.clear()

    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        match = None if fenced else re.match(r"(#{1,4})\s+(.+)", line)
        if match:
            flush()
            level = len(match[1])
            trail[:] = [*trail[:level - 1], *[""] * (level - 1 - len(trail)), match[2].strip()]
        else:
            body.append(line)
    flush()
    return chunks
