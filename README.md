# Pi Core Power 6.1 (PCP 6.1)

**Pi Core Power 6.1 (PCP 6.1)** is a modular, accuracy-first, multilingual, multi-agent AI assistant system designed for high reliability, explicit epistemic honesty, permission-gated long-term memory, and plugin-based tool execution.

## Key Capabilities

1. **Identity & Multilingual Core (28 Languages)**
   - First-class support for **Hindi (हिन्दी)**, **Hinglish**, and **English**, plus **25+ additional languages** (Marathi, Bengali, Tamil, Telugu, Gujarati, Kannada, Malayalam, Punjabi, Urdu, Spanish, French, German, Portuguese, Italian, Dutch, Russian, Japanese, Korean, Chinese, Arabic, Turkish, Indonesian, Vietnamese, Thai, Polish).
   - Smart, friendly, direct, honest personality; keeps Chain-of-Thought inside internal `<thinking>` traces and presents a clean `<answer>`.

2. **Accuracy-First Verification Engine**
   - Multi-stage verification: `Draft -> Self-Critique -> Claim Extraction -> Web Cross-Check -> Hallucination Detector -> Confidence Score`.
   - Automatically searches factual, research, recent, and low-confidence questions; includes source links and flags unverified claims rather than presenting them as certain.
   - Leads with the best-supported answer, describes material evidence limits without a forced disclaimer prefix, and returns calibrated reliability scores (`high` / `medium` / `low`) with source links.
   - Ambiguity Clarifier asks concise clarifying questions before guessing on underspecified inputs.

3. **Configurable Brain Layer & Easy Model Switching**
   - Supports **Google Gemini**, **Anthropic Claude**, **OpenAI**, and **OpenAI-compatible Local Models (Ollama/vLLM)** via [`config/models.yaml`](config/models.yaml).
   - Loads the project-root `.env` before provider initialization; Gemini tries standard API-key mode first (including `AQ.` keys), then falls back to Vertex AI if initialization fails. Defaults are Gemini 3.0 Flash / Pro, with Gemini 3.1 Flash Lite as a last-resort fallback when a selected model returns 404.
   - Switch providers/models at runtime via CLI (`/model`), REST API (`POST /api/config/model`), or the Web Studio sidebar.
   - Web chat streams response chunks over Server-Sent Events and reports TTFT plus total latency. Select **Critical / Instant**, **Balanced**, or **Deep Pro** from the sidebar.

4. **Router + Multi-Agent Mode**
   - Classifies requests into `chat`, `code`, `math`, `research`, `image`, `file`, and `automation`.
   - Complex tasks automatically engage **Multi-Agent Mode**: `PlannerAgent -> ResearcherAgent -> CoderAgent -> CriticAgent` with a live Pending / Running / Completed / Failed checklist, bounded retries, sandbox verification, and revision loops.
   - The Coder can make workspace edits and returns unified diffs; the Researcher runs multiple focused searches, reads top results, and cites source URLs.
   - Urgent requests use the Gemini Flash fast path; detected real-world emergencies immediately show concise safety steps and emergency contacts.

5. **Workspace Explorer & Permission-Gated Terminal**
   - The Web Studio includes a root-confined file explorer/editor, code search, unified diffs, generated-code artifacts, and a sandboxed HTML preview.
   - Workspace operations reject traversal and symlink escapes and protect `.env*` files. Set `PCP_WORKSPACE_ROOT` to change the workspace; by default it is the project directory.
   - `PCP_RULES.md` provides persistent project instructions. Project memory is stored separately from user memory in the configured ChromaDB.
   - PowerShell inspection commands run automatically. Other commands wait for an Allow / Reject approval in the live chat or terminal panel; API key, token, secret, and password environment variables are not passed to subprocesses.

6. **Short-Term & Permission-Gated Long-Term Memory**
   - **Short-Term**: SQLite-backed conversation history with sliding token budget (`data/pcp_state.db`).
   - **Long-Term**: ChromaDB vector store (`data/chroma_db`) that **requires explicit consent** before saving preferences.

7. **Plugin-Based Tool Layer (7 Core Categories + Auto-Discovery)**
   - **Web**: `web_search` (DuckDuckGo `ddgs`, optional Tavily) + `web_read` (SSRF-guarded `httpx` + BeautifulSoup).
   - **Code Sandbox**: `python_sandbox` (isolated subprocess, AST policy checks, env secret stripping, artifact capture).
   - **Files**: `file_reader` & `file_writer` for **PDF, DOCX, XLSX, CSV, JSON, Markdown, TXT, Images**.
   - **Math**: `math_solver` powered by SymPy (algebra, equation solving, calculus, statistics, unit conversion).
   - **Image**: `image_understand` (Pillow + Vision LLM) & `image_generate` (Gemini Imagen / OpenAI).
   - **Voice**: `voice_stt` (Whisper / Gemini) & `voice_tts` (Multilingual neural voices via `edge-tts` + OpenAI TTS).
   - **API Connector**: `api_connector` for live Weather (Open-Meteo), Maps/Distance (Nominatim), News (RSS), FX Rates (Frankfurter), Wikipedia, and custom REST connectors in [`config/connectors.yaml`](config/connectors.yaml).
   - Drop custom `BaseTool` modules into `plugins/` for automatic discovery.

8. **Safety Layer**
   - Pre- and post-execution guards politely refuse weapons/CBRN, malware/cyberattacks, self-harm facilitation, and privacy violations in the user's language, plus AST enforcement in Python sandbox.

---

## Quick Start

```powershell
cd C:\Users\patel\.gemini\antigravity\scratch\pi-core-power
copy .env.example .env
# Add GEMINI_API_KEY, ANTHROPIC_API_KEY, or OPENAI_API_KEY in .env

# Run diagnostics
.\pcp.cmd doctor

# Launch Web Studio UI & FastAPI server (http://127.0.0.1:8000)
.\pcp.cmd serve

# Or launch Interactive CLI REPL
.\pcp.cmd chat

# Or ask one question
.\pcp.cmd ask "Solve 3*x**2 - 12 = 0"
```

## Running Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```

## Vercel Serverless Deployment

The root `requirements.txt` contains the lean runtime set used by Vercel. `python-multipart` is included because the FastAPI upload and voice endpoints declare multipart form fields. Deploy the project with Vercel's Python runtime; `api/index.py` exports the FastAPI app and `vercel.json` sends incoming routes to it.

On Vercel, configured data, upload, output, plugin, SQLite, and ChromaDB paths are redirected under `/tmp/pi-core-power`. Serverless `/tmp` storage is temporary and is not shared across cold starts. Long-term and project vector indexes fall back to SQLite when ChromaDB is unavailable. The lean deployment does not install optional Claude/OpenAI, MCP, document parsing, image, math, or voice SDKs; Gemini and core chat/workspace functionality remain available.

## Claude-Style Workspace Features

- **Extended Thinking**: Enable the chat-bar toggle for a brief user-facing reasoning outline and elapsed-time accordion. Anthropic requests native adaptive thinking and presents only a concise user-facing outline; other providers use the same outline format. Hidden/private scratch reasoning is not displayed.
- **Projects**: Create a project in the Web Studio, add project instructions, and upload PDF, DOCX, text, CSV, Markdown, or supported code files. Each project has an isolated ChromaDB collection; relevant passages are retrieved for its chats and cited as project sources. Uploads are limited to 10 MB per file.
- **Artifacts**: The right drawer keeps generated code and report versions, shows version diffs, and provides copy/download controls. HTML/JS previews run in a sandboxed iframe; Mermaid rendering loads Mermaid from jsDelivr.
- **MCP tools**: Configure external servers in [`config/mcp_servers.json`](config/mcp_servers.json). Supported transports are `stdio` (including `npx` commands), `streamable-http`, and `sse`. Use `${ENVIRONMENT_VARIABLE}` references for credentials instead of writing secrets into the JSON file. Tools annotated read-only can run directly; other MCP calls require a per-call Allow/Reject decision in the live chat.

Example MCP configuration:

```json
{
  "servers": [
    {
      "name": "local-tools",
      "transport": "stdio",
      "command": "npx",
      "args": ["-y", "your-mcp-server-package"],
      "env": {}
    },
    {
      "name": "remote-tools",
      "transport": "streamable-http",
      "url": "https://mcp.example.com/mcp",
      "headers": {
        "Authorization": "Bearer ${MCP_SERVER_TOKEN}"
      }
    }
  ]
}
```

The chat input supports `/init` (generate `PCP.md`), `/review` (review `git diff`), `/fix <issue>` (prepare a unified diff and wait for approval before applying), `/test` (request approval before running the project `.venv` pytest suite), and `/compact` (save a compact summary of the current session). Writing style presets are available in the Web Studio sidebar.
