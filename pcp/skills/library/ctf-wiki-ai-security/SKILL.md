---
name: ctf-wiki-ai-security
description: AI and ML security analysis guide modeled on ctf-wiki (docs/ai). Covers security-for-AI (adversarial examples, data poisoning, evasion, model extraction/inversion, prompt injection, RAG risks) and AI-for-security (safe anomaly detection, malware/log triage, verification).
metadata:
  category: CTF
  keywords: "ctf-wiki-ai-security, ai security, ml security, adversarial example, data poisoning, model inversion, membership inference, prompt injection, llm security, rag security, ai ctf, ai for security, security for ai"
---

# CTF Wiki — AI / ML Security (`ctf-wiki/docs/ai`)

Structured guide modeled on CTF Wiki's `ai` section (`fundamentals`, `security-for-ai`, `ai-for-security`). For authorized AI CTF labs, model-safety testing, and defensive engineering.

## 1. Security for AI (Attack Surface & Mitigations)
| Risk Category | Concept | Defensive Mitigation |
| --- | --- | --- |
| **Evasion / Adversarial Examples** | Small input perturbations change classifier confidence/label | Input normalization, adversarial training, ensemble checks, confidence thresholds |
| **Data Poisoning / Backdoors** | Corrupted training samples inject hidden trigger behavior | Provenance checks, dataset sanitization, outlier filtering, spectral/activation audits |
| **Model Extraction / Stealing** | Repeated queries approximate weights or decision boundary | Rate limiting, query auditing, output rounding/truncation, watermarking |
| **Model Inversion / Membership Inference** | Confidence vectors leak training-data attributes or presence | Differential privacy, regularization, suppress fine-grained probability outputs |
| **LLM Prompt Injection** | Untrusted retrieved/user text overrides system instructions | Separate trusted instructions from data, strict tool allowlists, least privilege, output validation |
| **RAG / Tool Boundary Abuse** | Poisoned docs trigger unintended tool calls or data leaks | Document provenance, per-user ACL filtering before retrieval, human approval for sensitive actions |
| **Unsafe Model Serialization** | Untrusted `pickle`/checkpoint files execute code on load | Use `safetensors` / ONNX / verified signatures; never `pickle.load` untrusted files |

## 2. AI for Security (Defensive Workflows)
- **Triage & clustering**: Group high-volume logs, alerts, or `strings` outputs while keeping deterministic rule checks as ground truth.
- **False-positive control**: Measure precision/recall, separate model inference from verified evidence, and never let an LLM claim a command ran or vulnerability is confirmed without tool output.

## Response Format (Match User Language)
1. **Threat Model & Asset** — Data, model weights, pipeline, or agent tool boundary.
2. **Failure Mode / Mechanism** — Plain explanation of why the ML/LLM vulnerability happens.
3. **Safe Lab Evaluation Check** — Bounded local test or evaluation metric.
4. **Hardening Plan** — Concrete defense-in-depth controls.
