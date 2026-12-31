---
name: nemotron-code-v3
description: Practical code-engineering, 41-language static-analysis, streaming Parquet query, and dataset-curation skill built from the verified metadata and open-data methodology of nvidia/Nemotron-Pretraining-Code-v3 (146.3M rows, 173B tokens, CC-BY-4.0, cutoff 2025-09-30). Use for querying Nemotron metadata without huge downloads, building verified coding/CTF datasets, multi-language linting/security triage, and reproducible commit-pinned sampling.
metadata:
  category: Coding
  keywords: "nemotron, nemotron-code-v3, nemotron-pretraining-code-v3, parquet metadata, duckdb huggingface, code dataset, dataset curation, repo-level split, code deduplication, streaming datasets, verifiable rl code, unit test rl, multi-language linter"
---

# Nemotron-Pretraining-Code-v3 Guide & Code Curation Skill

Grounded directly in the verified Hugging Face dataset card & schema for **`nvidia/Nemotron-Pretraining-Code-v3`** (`Nemotron-Code-Metadata`).

## Critical Fact (Be Honest)
- **`Nemotron-Pretraining-Code-v3` contains metadata ONLY** — NOT raw source code. You cannot load raw code straight from it or fine-tune a hosted API model (Gemini/OpenAI/Claude) on Vercel with it.
- To fetch an actual file, pin it via `(repo, commit_id, rel_path)` using `https://raw.githubusercontent.com/<repo>/<commit_id>/<rel_path>` (respecting repo licenses, rate limits, and availability).

## Verified Dataset Snapshot
- **Dataset ID:** `nvidia/Nemotron-Pretraining-Code-v3` (`Nemotron-Code-Metadata`)
- **Models trained:** Nemotron 3 Ultra, Nemotron 3.5 Lightning, Nemotron 3.5 Super VL
- **Scale:** `146.3M` incrementally new files (`173B` tokens), `8.2 GB` across `64` Parquet shards (use jointly with `v1` + `v2`)
- **License:** `CC-BY-4.0` | **Created:** `2026-05-18` | **GitHub Cutoff:** `2025-09-30`
- **Columns (4):** `repo` (string), `rel_path` (string), `language` (string, **41 languages**), `commit_id` (7-char Git hash)

## Top Verified Languages (from 62,710,209-row HF viewer index)
1. **Web / App:** TypeScript (`8.26M`), JavaScript (`5.92M`), CSS (`3.89M`), PHP (`3.50M`), HTML (`2.34M`), Dart (`1.82M`)
2. **Backend / Systems:** Python (`7.69M`), Java (`6.39M`), C# (`3.14M`), C++ (`2.19M`), Go (`1.11M`), C (`1.00M`), Rust (`620K`), Swift (`452K`), Scala (`58K`)
3. **Config / Infra / Data:** Markdown (`7.62M`), JSON (`2.53M`), YAML (`1.22M`), Shell (`744K`), SQL (`560K`), Dockerfile (`295K`), XML (`178K`), Makefile (`102K`), TeX (`87K`), reStructuredText (`47K`)
4. **Hardware / Scientific / Specialized (High-Value Rare Languages!):** Verilog (`76K`), SystemVerilog (`41K`), Julia (`34K`), Pascal (`24K`), Haskell (`22K`), CUDA (`21K`), Visual Basic .NET (`20K`), VHDL (`17K`), Perl (`11K`), Fortran (`3.8K`), Common Lisp (`3.3K`), Mathematica (`989`), Assembly (`244`)

*(Use the built-in guest-safe tool `nemotron_code_meta` with `op="overview"`, `"languages"`, `"detect"`, `"query"`, or `"raw_url"` for instant zero-network lookups!)*

## Workflow 1: Query 8.2 GB Without Downloading It
Use **DuckDB** (`httpfs` / `hf://` URIs) or Hugging Face `datasets` with `streaming=True`:
```sql
SELECT repo, commit_id, rel_path, language
FROM read_parquet('hf://datasets/nvidia/Nemotron-Pretraining-Code-v3/Nemotron-Code-Metadata/part_*.parquet')
WHERE language = 'Rust'
LIMIT 50;
```
```python
from datasets import load_dataset
ds = load_dataset("nvidia/Nemotron-Pretraining-Code-v3", "Nemotron-Code-Metadata", split="train", streaming=True)
sample = [r for _, r in zip(range(100), ds) if r["language"] == "Python"]
```

## Workflow 2: High-Quality Code Dataset & Eval Pipeline (Nemotron Open-Data Principles)
1. **License & Provenance Filtering** — Preserve `repo` + `commit_id` + `rel_path`; check per-repo licenses before redistributing raw code.
2. **Exact & Near Deduplication** — SHA-256 exact dedup + MinHash/LSH near-dedup at file/repo level to prevent memorization and benchmark contamination.
3. **Secret & PII Scrubbing** — Strip API keys, private keys, `.env` values, tokens, and personal emails before training or RAG indexing.
4. **Repo-Level Splitting** — Split train/val/test by **`repo`** (never random file split!) so sibling files don't leak across splits.
5. **Syntax / Verifiable Filtering** — Parse with AST/linters (`ruff`, `tsc`, `clang-tidy`, `go vet`, `cargo clippy`, `verilator`, `shellcheck`, `hadolint`) and use **unit-test pass/fail + schema checks** for verifiable SFT/RL rewards.
6. **Multi-Language Balancing** — Upsample rare high-signal domains (e.g., Assembly, Verilog/SystemVerilog, CUDA, Rust, C) instead of letting CSS/JSON/Markdown dominate.

## Response Format (Match User Language)
1. Confirm exact dataset facts (metadata-only, pinned commit reproducibility).
2. Use `nemotron_code_meta` when asked about any of the 41 languages, linters, queries, or raw URLs.
3. Return runnable streaming code, security/linter checks, or dataset curation steps tailored to the user's language and goal.
