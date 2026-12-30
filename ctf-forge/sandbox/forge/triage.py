#!/usr/bin/env python3
"""Auto-triage of one uploaded file. Runs INSIDE the sandbox, prints JSON.

Hostile input is parsed here and never in the backend process.
usage: triage.py <file> [--max-extract-mb N]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract import Limits, extract, kind_of  # noqa: E402

MB = 1024 * 1024
MAX_NESTING = 2
INTERESTING = re.compile(
    r"[A-Za-z0-9_]{2,16}\{[^{}\s]{3,120}\}"  # flag-like
    r"|https?://\S+|/bin/(?:ba)?sh|BEGIN [A-Z ]*(?:KEY|CERTIFICATE)"
    r"|(?i:passw(?:or)?d|secret|flag|admin|login|correct|wrong)"
    r"|(?:[A-Za-z0-9+/]{24,}={1,2})"
)


def run(cmd: list[str], timeout: int = 40, limit: int = 20000) -> str:
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return f"[timed out after {timeout}s]"
    except OSError as exc:
        return f"[{cmd[0]} unavailable: {exc}]"
    return (out.stdout or out.stderr).decode("utf-8", "replace")[:limit].strip()


def scan(path: Path) -> tuple[str, float, list[float]]:
    """sha256, overall entropy, and entropy over 64 slices (for the sparkline)."""
    digest, total = hashlib.sha256(), Counter()
    size = path.stat().st_size
    slice_size = max(256, math.ceil(size / 64))
    slices: list[float] = []
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(slice_size)
            if not chunk:
                break
            digest.update(chunk)
            counts = Counter(chunk)
            total.update(counts)
            slices.append(round(entropy(counts, len(chunk)), 2))
    return digest.hexdigest(), round(entropy(total, size), 3), slices


def entropy(counts: Counter[int], size: int) -> float:
    if not size:
        return 0.0
    return abs(-sum(c / size * math.log2(c / size) for c in counts.values()))


def strings_of(path: Path) -> dict[str, Any]:
    """`strings` over the first 64 MB, plus the lines worth a look."""
    count, interesting, sample = 0, [], []
    seen: set[str] = set()
    for encoding in ("s", "l"):  # 7-bit, then UTF-16LE
        head = subprocess.Popen(["head", "-c", str(64 * MB), str(path)], stdout=subprocess.PIPE)
        proc = subprocess.Popen(["strings", "-a", "-n", "6", "-e", encoding], stdin=head.stdout,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        assert proc.stdout
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").strip()
            count += 1
            if len(sample) < 60:
                sample.append(line[:200])
            if len(interesting) < 60 and line not in seen and INTERESTING.search(line):
                seen.add(line)
                interesting.append(line[:300])
        proc.wait()
        head.wait()
    return {"count": count, "interesting": interesting, "sample": sample}


def checksec(path: Path) -> dict[str, Any]:
    from elftools.elf.dynamic import DynamicSection
    from elftools.elf.elffile import ELFFile
    from elftools.elf.sections import SymbolTableSection

    with path.open("rb") as fh:
        elf = ELFFile(fh)
        segments = list(elf.iter_segments())
        tags = {t.entry.d_tag: t.entry.d_val for s in elf.iter_sections()
                if isinstance(s, DynamicSection) for t in s.iter_tags()}
        symbols = {sym.name for s in elf.iter_sections() if isinstance(s, SymbolTableSection)
                   for sym in s.iter_symbols()}
        bind_now = "DT_BIND_NOW" in tags or tags.get("DT_FLAGS", 0) & 8 or tags.get("DT_FLAGS_1", 0) & 1
        relro = any(s["p_type"] == "PT_GNU_RELRO" for s in segments)
        stack = next((s for s in segments if s["p_type"] == "PT_GNU_STACK"), None)
        is_pie = elf.header["e_type"] == "ET_DYN" and any(s["p_type"] == "PT_INTERP" for s in segments)
        return {
            "arch": elf.get_machine_arch(), "bits": elf.elfclass,
            "endian": "little" if elf.little_endian else "big",
            "relro": "full" if relro and bind_now else "partial" if relro else "none",
            "canary": any("__stack_chk_fail" in s for s in symbols),
            "nx": bool(stack and not stack["p_flags"] & 1),
            "pie": is_pie,
            "stripped": elf.get_section_by_name(".symtab") is None,
            "static": "DT_NEEDED" not in tags and elf.header["e_type"] == "ET_EXEC",
        }


def exif(path: Path) -> dict[str, str]:
    try:
        data = json.loads(run(["exiftool", "-j", "-G0", str(path)]))[0]
    except (ValueError, IndexError):
        return {}
    skip = ("SourceFile", "ExifTool:", "File:Directory", "File:FileName", "File:FilePermissions",
            "File:FileAccessDate", "File:FileInodeChangeDate", "File:FileModifyDate")
    return {k: str(v)[:500] for k, v in list(data.items())[:80] if not k.startswith(skip)}


def binwalk(path: Path, size: int) -> list[dict[str, Any]]:
    if size > 100 * MB:
        return []
    rows = []
    for line in run(["binwalk", str(path)], timeout=60).splitlines():
        if m := re.match(r"(\d+)\s+0x[0-9A-Fa-f]+\s+(.+)", line.strip()):
            rows.append({"offset": int(m[1]), "description": m[2][:200]})
    return rows[:60]


def triage(path: Path, limits: Limits, depth: int = 0) -> dict[str, Any]:
    size = path.stat().st_size
    digest, overall, slices = scan(path)
    report: dict[str, Any] = {
        "path": str(path), "size": size, "sha256": digest, "entropy": overall, "entropy_slices": slices,
        "type": run(["file", "-b", str(path)]), "mime": run(["file", "-b", "--mime-type", str(path)]),
        "errors": [],
    }
    steps = {"strings": lambda: strings_of(path), "exif": lambda: exif(path),
             "binwalk": lambda: binwalk(path, size)}
    if report["type"].startswith("ELF"):
        steps["checksec"] = lambda: checksec(path)
    for name, step in steps.items():
        try:
            report[name] = step()
        except Exception as exc:  # one broken parser must not lose the rest
            report["errors"].append(f"{name}: {type(exc).__name__}: {exc}")

    if size and kind_of(path) and depth < MAX_NESTING:
        dest = Path("/challenge/extracted") / f"{path.name}.d"
        result = extract(path, dest, limits)
        limits.total_bytes -= result.bytes  # nested archives share one budget
        children = []
        for name in result.files[:200]:
            child = Path(name)
            entry: dict[str, Any] = {"path": name, "size": child.stat().st_size,
                                     "sha256": scan(child)[0], "type": run(["file", "-b", name], limit=200)}
            if depth + 1 < MAX_NESTING and entry["size"] and kind_of(child):
                entry["archive"] = triage(child, limits, depth + 1).get("archive")
            children.append(entry)
        report["archive"] = {"dest": result.dest, "files": children, "file_count": len(result.files),
                             "bytes": result.bytes, "skipped": result.skipped[:50],
                             "encrypted": result.encrypted, "error": result.error}
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--max-extract-mb", type=int, default=1024)
    args = parser.parse_args()
    print(json.dumps(triage(args.file, Limits(total_bytes=args.max_extract_mb * MB))))


if __name__ == "__main__":
    main()
