---
name: nemotron-3-models
description: Verified architecture, routing, reasoning-budget, sampling, and deployment guide for NVIDIA Nemotron 3.5 Lightning (30B-A3B BF16), Nemotron 3.5 Super VL (120B-A12B NVFP4), and Nemotron 3 Ultra (550B-A55B NVFP4), integrated into Pi Core Power via the OpenAI-compatible NVIDIA provider.
metadata:
  category: Coding
  keywords: "nemotron-3, nemotron 3.5, nemotron lightning, nemotron super vl, nemotron ultra, nvfp4, mamba-2, latentmoe, enable_thinking, dspark, lilicorr, nvidia nim, vllm nemotron, dgxs spark, c-radio"
---

# NVIDIA Nemotron 3 & 3.5 Model Suite Guide

Grounded directly in the verified Hugging Face model cards and already wired into Pi Core Power's `nvidia` provider (`config/models.yaml` → `https://integrate.api.nvidia.com/v1` or custom `NVIDIA_BASE_URL`).

> **Hosting Note:** 30B/120B/550B weights **cannot** run inside Vercel serverless functions. Use them in PCP 6.1 by setting **`NVIDIA_API_KEY`** (NVIDIA Build/NIM) or pointing **`NVIDIA_BASE_URL`** to your own GPU server (`vLLM` / `SGLang` / `DGX Spark`).

## Verified Comparison Matrix
| Model | Params (Active) | Architecture & Precision | Context | Modalities & Key Strengths | Hardware (Self-Hosted) | License / Release |
| --- | --- | --- | --- | --- | --- | --- |
| **`Nemotron-3.5-Lightning-30B-A3B-BF16`** | **30B (3B)** | Mamba-2 + MoE + Attention, **BF16** (DSpark spec decode) | **1M** (`256K` on 1×H100) | Text/Code; fast routing, **best for SFT/RL/distillation & custom quantization** | 1× H100/A100 80GB (use NVFP4 for serving) | `OpenMDW-1.1` (Aug 11, 2026) |
| **`Nemotron-3.5-Super-VL-120B-A12B-NVFP4`** | **120B (12B)** | Mamba-2 + MoE + Attention + **C-RADIO vision encoder**, **NVFP4** (LiLiCorr MTP) | **1M** | **Text + Image + Video → Text**; reasoning, coding, OCR/docs, visual CTF agents | 1× DGX Spark / RTX PRO 6000 / H200 / 2× H100 / GB200 | `OpenMDW-1.1` |
| **`Nemotron-3-Ultra-550B-A55B-NVFP4`** | **550B (55B)** | **LatentMoE** Mamba-2 + MoE + Attention + MTP, **NVFP4** | **1M** | Frontier reasoning, agentic tool use, long-context RAG, **supports Hindi + 11 languages** | 4× GB200/B200/GB300/B300 or 8× H100 | `OpenMDW-1.1` (Jun 4, 2026) |

## Smart Routing Inside Pi Core Power (`nvidia` provider)
- **`fast` / default:** `nvidia/nemotron-3.5-lightning-30b-a3b` — low latency triage, quick chat, code completion.
- **`balanced` / `agent` / `vision_model`:** `nvidia/nemotron-3.5-super-vl-120b-a12b` — coding/CTF agent runs, screenshots, docs, visual stego/image questions.
- **`best`:** `nvidia/nemotron-3-ultra-550b-a55b` — hardest multi-step reasoning, Hindi/multilingual long-context synthesis, complex audits.

## Official Sampling & Reasoning Settings
- **Reasoning Toggle (built into PCP's `Extended Thinking` checkbox!):**
  - Off (fast): `extra_body={"chat_template_kwargs": {"enable_thinking": False}}`
  - Medium budget: `{"enable_thinking": True, "medium_effort": True}` (Super VL & Ultra)
  - Full reasoning: `{"enable_thinking": True}` (tokens share `max_tokens` budget!)
  - Tool calls + reasoning on Ultra: include `"force_nonempty_content": True`
- **Recommended Sampling:**
  - Text / Reasoning: `temperature=1.0, top_p=0.95`
  - Vision (Super VL): `temperature=0.6, top_p=0.95`

## Enable on Vercel / Local
```env
NVIDIA_API_KEY=nvapi-...
# Optional: self-hosted vLLM/SGLang endpoint
NVIDIA_BASE_URL=
# Optional: make Nemotron the default provider
PCP_PROVIDER=nvidia
PCP_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b
```
