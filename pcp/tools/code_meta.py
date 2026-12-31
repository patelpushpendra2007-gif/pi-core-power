"""Offline metadata, 41-language detector, and streaming query helper for nvidia/Nemotron-Pretraining-Code-v3.

The Hugging Face dataset ships metadata only (repo, rel_path, language, commit_id) — not raw code.
Everything here runs purely offline with zero external network calls or heavy dependencies.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any

from pcp.tools.base import BaseTool, ToolResult

DATASET_ID = "nvidia/Nemotron-Pretraining-Code-v3"
CONFIG_NAME = "Nemotron-Code-Metadata"
LICENSE = "CC-BY-4.0"
TOTAL_RECORDS = "146.3M"
TOTAL_TOKENS = "173B"
TOTAL_STORAGE = "8.2 GB (64 Parquet shards in Nemotron-Code-Metadata)"
CUTOFF_DATE = "2025-09-30"
CREATED_DATE = "2026-05-18"
VIEWER_SAMPLE_ROWS = 62_710_209

# All 41 verified languages and counts from the Hugging Face Datasets Server viewer index (62.71M rows).
# Each entry: (rank, language, sample_count, extensions_or_names, linter, security_focus)
LANGUAGES: tuple[tuple[int, str, int, tuple[str, ...], str, str], ...] = (
    (1, "TypeScript", 8_262_099, (".ts", ".tsx", ".mts", ".cts"), "tsc --noEmit && eslint", "XSS sinks, prototype pollution, unsafe any/JSON validation"),
    (2, "Python", 7_692_520, (".py", ".pyi", ".pyw"), "ruff check && bandit -r .", "pickle/eval/exec, SSTI, SQLi, subprocess shell=True, path traversal"),
    (3, "Markdown", 7_620_790, (".md", ".markdown"), "markdownlint", "embedded raw HTML/JS, secret leaks in docs, prompt-injection text"),
    (4, "Java", 6_386_846, (".java",), "spotbugs / semgrep", "deserialization, JNDI/XXE, SQL concatenation, Spring SpEL"),
    (5, "JavaScript", 5_920_429, (".js", ".jsx", ".mjs", ".cjs"), "eslint", "DOM XSS, eval/Function, postMessage origin, prototype pollution"),
    (6, "CSS", 3_885_687, (".css", ".scss", ".sass", ".less"), "stylelint", "CSS injection / data exfiltration via attribute selectors"),
    (7, "PHP", 3_503_541, (".php", ".phtml"), "phpstan / psalm", "type juggling (==), include/LFI, unserialize, stream wrappers"),
    (8, "C#", 3_141_589, (".cs",), "dotnet format --verify-no-changes", "BinaryFormatter, SQLi, XXE, unsafe deserialization"),
    (9, "JSON", 2_530_964, (".json", ".jsonc"), "jq empty", "hardcoded secrets/tokens, permissive CORS/IAM/policy configs"),
    (10, "HTML", 2_337_476, (".html", ".htm"), "htmlhint", "HTML comments, inline scripts, missing CSP/SRI, form CSRF"),
    (11, "C++", 2_194_835, (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx"), "clang-tidy / ASan+UBSan", "buffer overflow, UAF, integer overflow, memory lifetime"),
    (12, "Dart", 1_824_302, (".dart",), "dart analyze", "hardcoded mobile keys, insecure storage, cleartext HTTP"),
    (13, "YAML", 1_223_103, (".yaml", ".yml"), "yamllint", "CI/CD workflow injection, unsafe yaml.load, leaked secrets"),
    (14, "Go", 1_114_415, (".go",), "go vet ./... && govulncheck", "template injection, race conditions, SSRF, path join"),
    (15, "C", 1_001_893, (".c", ".h"), "cppcheck / clang-tidy / ASan", "stack/heap overflow, format strings, signedness, UAF"),
    (16, "Shell", 743_879, (".sh", ".bash", ".zsh"), "shellcheck", "unquoted variables, command injection, wildcard globbing, PATH"),
    (17, "Rust", 620_278, (".rs",), "cargo clippy && cargo audit", "unsafe blocks, FFI boundaries, integer wrap in release"),
    (18, "SQL", 560_312, (".sql",), "sqlfluff", "dynamic SQL string concat, overbroad GRANTs, missing parameterization"),
    (19, "Swift", 452_458, (".swift",), "swiftlint", "Keychain misuse, ATS bypass, hardcoded API secrets"),
    (20, "Dockerfile", 295_239, ("dockerfile",), "hadolint", "root user, leaked build-arg secrets, unpinned :latest images"),
    (21, "Lua", 281_456, (".lua",), "luacheck", "sandbox escapes (load/os.execute), Redis EVAL injection"),
    (22, "Ruby", 215_684, (".rb", ".rake"), "rubocop && brakeman", "ERB/SSTI, Marshal.load, YAML.load, mass assignment"),
    (23, "XML", 178_199, (".xml", ".xsl", ".xsd"), "xmllint", "XXE external entities, XPath injection, AndroidManifest flags"),
    (24, "R", 154_102, (".r",), "lintr", "unsafe parse/eval, untrusted RDS deserialization"),
    (25, "Makefile", 102_222, ("makefile", "gnumakefile", ".mk"), "checkmake", "shell injection via env vars, unsafe clean/rm paths"),
    (26, "TeX", 86_927, (".tex", ".sty", ".cls"), "chktex", "\\write18 shell escape, arbitrary file \\input"),
    (27, "Verilog", 75_854, (".v", ".vh"), "verilator --lint-only", "hardware trojans, lock/access state-machine flaws, latches"),
    (28, "Scala", 57_888, (".scala",), "scalafix", "unsafe deserialization, regex DoS, XML/XXE"),
    (29, "reStructuredText", 47_196, (".rst",), "rstcheck", "raw HTML directives, secret leaks in documentation"),
    (30, "SystemVerilog", 40_784, (".sv", ".svh"), "verilator --lint-only", "SoC privilege/debug bus locks, assertion coverage"),
    (31, "Julia", 33_891, (".jl",), "JET.jl", "eval/Meta.parse injection, untrusted serialization"),
    (32, "Pascal", 24_334, (".pas", ".pp", ".dpr"), "fpc -vw", "range checks disabled, legacy buffer handling"),
    (33, "Haskell", 22_168, (".hs", ".lhs"), "hlint", "unsafePerformIO, partial functions, parser DoS"),
    (34, "Cuda", 20_783, (".cu", ".cuh"), "nvcc -Xcompiler -Wall && compute-sanitizer", "GPU buffer bounds, shared-memory races, host-device sync"),
    (35, "Visual Basic .NET", 19_615, (".vb",), "dotnet format", "deserialization, SQL concat, legacy COM interop"),
    (36, "VHDL", 17_478, (".vhd", ".vhdl"), "ghdl -s", "state-machine lock bypass, timing/reset faults"),
    (37, "Perl", 10_680, (".pl", ".pm"), "perlcritic", "two-arg open(), eval string, regex ReDoS"),
    (38, "Fortran", 3_786, (".f", ".f90", ".f95", ".f03"), "gfortran -Wall -fcheck=all", "array bounds checking, legacy common-block aliasing"),
    (39, "Common Lisp", 3_274, (".lisp", ".cl", ".lsp"), "sbcl --eval", "reader macro eval (#.), untrusted read()"),
    (40, "Mathematica", 989, (".wl", ".m", ".nb"), "Wolfram Workbench", "dynamic ToExpression evaluation, file I/O"),
    (41, "Assembly", 244, (".asm", ".s", ".S"), "nasm/as + readelf + objdump", "calling conventions, stack alignment, syscall ABI, NX/PIE"),
)

_BY_NAME = {row[1].lower(): row for row in LANGUAGES}
_BY_EXT: dict[str, tuple[int, str, int, tuple[str, ...], str, str]] = {}
for _row in LANGUAGES:
    for _ext in _row[3]:
        _BY_EXT[_ext.lower()] = _row

_SAFE_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SAFE_COMMIT_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")


def detect_language_from_path(rel_path: str) -> tuple[int, str, int, tuple[str, ...], str, str] | None:
    cleaned = rel_path.strip().replace("\\", "/")
    if not cleaned:
        return None
    name = PurePosixPath(cleaned).name.lower()
    if name in _BY_EXT:
        return _BY_EXT[name]
    if name.startswith("dockerfile"):
        return _BY_NAME["dockerfile"]
    if name.startswith("makefile"):
        return _BY_NAME["makefile"]
    suffix = PurePosixPath(cleaned).suffix.lower()
    return _BY_EXT.get(suffix)


def build_pinned_raw_url(repo: str, commit_id: str, rel_path: str) -> str:
    repo = repo.strip()
    commit_id = commit_id.strip()
    rel = rel_path.strip().replace("\\", "/").lstrip("/")
    if not _SAFE_REPO_RE.fullmatch(repo):
        raise ValueError("Invalid repo format (expected 'owner/repo').")
    if not _SAFE_COMMIT_RE.fullmatch(commit_id):
        raise ValueError("Invalid commit_id (expected 7–40 hex characters).")
    parts = PurePosixPath(rel).parts
    if not parts or any(p in ("..", ".") for p in parts):
        raise ValueError("Invalid rel_path (must be a clean relative path without '..').")
    return f"https://raw.githubusercontent.com/{repo}/{commit_id}/{'/'.join(parts)}"


def build_streaming_queries(language: str, limit: int = 50, repo_filter: str = "") -> dict[str, str]:
    row = _BY_NAME.get(language.strip().lower())
    lang = row[1] if row else language.strip()
    limit = max(1, min(int(limit), 10_000))
    safe_lang = lang.replace("'", "''")
    where = f"language = '{safe_lang}'"
    if repo_filter.strip():
        safe_repo = repo_filter.strip().replace("'", "''")
        where += f" AND repo LIKE '%{safe_repo}%'"
    duckdb_sql = (
        f"SELECT repo, commit_id, rel_path, language\n"
        f"FROM read_parquet('hf://datasets/{DATASET_ID}/{CONFIG_NAME}/part_*.parquet')\n"
        f"WHERE {where}\n"
        f"LIMIT {limit};"
    )
    repo_cond = f' and "{repo_filter.strip()}" in r["repo"]' if repo_filter.strip() else ""
    py_stream = (
        f"from datasets import load_dataset\n\n"
        f"ds = load_dataset('{DATASET_ID}', '{CONFIG_NAME}', split='train', streaming=True)\n"
        f"matches = []\n"
        f"for r in ds:\n"
        f"    if r['language'] == {lang!r}{repo_cond}:\n"
        f"        matches.append((r['repo'], r['commit_id'], r['rel_path']))\n"
        f"        if len(matches) >= {limit}:\n"
        f"            break\n"
        f"print(f'Collected {{len(matches)}} pinned file records.')"
    )
    return {"duckdb_sql": duckdb_sql, "python_streaming": py_stream}


class NemotronCodeTool(BaseTool):
    name = "nemotron_code_meta"
    category = "skills"
    description = (
        "Offline helper for nvidia/Nemotron-Pretraining-Code-v3 metadata: dataset overview, 41-language catalog, "
        "language/linter/security detection from rel_path, DuckDB & HF streaming queries, and safe pinned raw GitHub URLs."
    )
    parameters_schema = {
        "type": "object",
        "properties": {
            "op": {"type": "string", "enum": ["overview", "languages", "detect", "query", "raw_url"], "default": "overview"},
            "language": {"type": "string", "description": "Language name (e.g. Python, Rust, Verilog, Assembly)"},
            "rel_path": {"type": "string", "description": "Repository-relative file path"},
            "repo": {"type": "string", "description": "GitHub owner/repo"},
            "commit_id": {"type": "string", "description": "7-40 hex commit hash"},
            "repo_filter": {"type": "string", "description": "Optional substring filter for repo"},
            "limit": {"type": "integer", "default": 50},
        },
    }

    async def execute(
        self,
        op: str = "overview",
        language: str = "",
        rel_path: str = "",
        repo: str = "",
        commit_id: str = "",
        repo_filter: str = "",
        limit: int = 50,
        **_: Any,
    ) -> ToolResult:
        if op == "overview":
            text = (
                f"Dataset: {DATASET_ID} ({CONFIG_NAME})\n"
                f"License: {LICENSE} | Created: {CREATED_DATE} | GitHub cutoff: {CUTOFF_DATE}\n"
                f"Scale: {TOTAL_RECORDS} records, {TOTAL_TOKENS} tokens, {TOTAL_STORAGE}\n"
                f"Columns: repo, rel_path, language (41 detected languages), commit_id (7-char hash)\n"
                f"Important: Contains metadata ONLY (not raw source code). Use together with v1 + v2."
            )
            return ToolResult(text=text, data={"dataset": DATASET_ID, "languages_count": len(LANGUAGES)})

        if op == "languages":
            lines = [f"#{r} {name}: {count:,} files (in 62.71M HF viewer index)" for r, name, count, *_ in LANGUAGES]
            return ToolResult(text="\n".join(lines), data={"count": len(LANGUAGES)})

        if op == "detect":
            row = detect_language_from_path(rel_path) if rel_path else _BY_NAME.get(language.strip().lower())
            if row is None:
                return ToolResult(success=False, error="Could not map path/language to the 41 Nemotron-Code-v3 languages.")
            rank, name, count, exts, linter, sec_focus = row
            text = (
                f"Language: {name} (Nemotron-v3 rank #{rank}/41, {count:,} indexed files)\n"
                f"Extensions: {', '.join(exts)}\n"
                f"Recommended linter/check: {linter}\n"
                f"Security/CTF audit focus: {sec_focus}"
            )
            return ToolResult(
                text=text,
                data={"rank": rank, "language": name, "count": count, "linter": linter, "security_focus": sec_focus},
            )

        if op == "query":
            if not language.strip():
                return ToolResult(success=False, error="Provide 'language' (e.g. 'Python', 'Rust', 'Verilog').")
            queries = build_streaming_queries(language, limit=limit, repo_filter=repo_filter)
            text = f"--- DuckDB SQL ---\n{queries['duckdb_sql']}\n\n--- Python Streaming ---\n{queries['python_streaming']}"
            return ToolResult(text=text, data=queries)

        if op == "raw_url":
            try:
                url = build_pinned_raw_url(repo, commit_id, rel_path)
            except ValueError as exc:
                return ToolResult(success=False, error=str(exc))
            return ToolResult(text=url, data={"url": url})

        return ToolResult(success=False, error=f"Unknown op '{op}'.")
