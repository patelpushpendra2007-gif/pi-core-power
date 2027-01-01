# Pi Core Power 6.1 (PCP 6.1)

**Pi Core Power 6.1 (PCP 6.1)** is a modular, accuracy-first, multilingual, multi-agent AI assistant system designed for high reliability, explicit epistemic honesty, permission-gated long-term memory, and plugin-based tool execution.

Open source under the [MIT licence](LICENSE). Live demo: <https://pi-core-power-61-eta.vercel.app/>

## What is in it

| Part | What it does |
|---|---|
| **Coding Agent** | Reads, edits and checks files in your workspace step by step. Commands wait for your approval. |
| **CTF Solver** | Peels encodings and simple ciphers, solves textbook-weak RSA, identifies hashes, triages files, and explains each step. |
| **Skills** | Instruction files that load when a message needs them. Type `/skill-name` to choose one, or add your own. |
| **Plugins** | Your own tools and skills in one folder, off until you turn them on. |
| **Best / Balanced / Fast** | One click picks a model tier. Each answer shows the model that really replied. |
| **Kilo Code** | Use Kilo Gateway models here, or use PCP's skills and CTF tools inside Kilo Code. |

### Chat learning

Open **Chat learning** above the conversation. On deployments with storage, Web
Studio enables a private reply preference model by default. It learns across
sessions from successful ordinary chat turns, including streamed replies.
For example, ask *Explain rainbows in simple words with an example*. Start a
new session and ask *Explain why clouds look white*. The **Adapted** button
shows which preferences were offered to the answering model. The provider may
still choose different wording. Pick a feedback button for a stronger correction.

The server updates a small set of softmax classifiers using online gradient
descent. They learn length, format, terminology, examples, tone and language
for ambiguous follow-ups. Explicit cues have stronger influence than the weak
balanced default on unmarked turns. A current request or selected writing style
takes priority. These classifiers personalize response presentation. They leave
the provider's generative weights unchanged. Personal facts still use the
separate Memory Vault consent flow. Earlier chat history is never replayed to train.

The panel shows training updates, parameter count and corrections. Parameter
count measures model size. It can stay constant as weight values change.

- **Learn from my chats** pauses learning and personalization on this device.
- **Sync chat learning** shows a private pairing code after the first update.
  Use **Connect** on another device. Switching profiles keeps each profile separate.
  Use a chat code here, and a Web Tutor code for Web Practice.
- **Reset chat model** clears the facts and both models on linked devices. **Unlink this device**
  removes its cookie. Save the code privately if you plan to reconnect.

Chat learning uses local SQLite in development and private Blob storage on Vercel.
API clients opt in with `learn_chat: true` on `/api/chat` or `/api/chat/stream`
and retain the device cookie across requests. Paused chats, urgent or refused
requests, clarifications, failed provider calls and specialist CTF sessions skip
training. Web Practice uses its own topic model. Learning outages leave chat available.

#### Train a personal language model

**Pi Seed v2** is a small experimental byte-level language model trained from
random initialization. Its core has 1,044,859 trainable parameters. The
[original dialogues](pcp/pi_seed.txt) and [new material](pcp/pi_seed_v2.txt)
yield 630 prompt–answer examples including alternate wordings. Rebuild the
checkpoint with `python scripts/train_pi_seed.py`. The packaged neural network
reproduced 626 of the 630 training answers in a reconstruction test. This measures
memorization. It says little about accuracy on new questions.

Open **Chat learning** and enable **Train my Pi Seed model**. Training starts
enabled for the owner when chat learning is active. Guests opt in on each device.
**Pi Seed only** is the initial selection unless you already chose **Auto**.

- **Pi Seed only** runs on this server without outside AI, web search, tools or
  saved-fact lookup. It combines neural generation with [local solvers](pcp/local_reasoning.py)
  for supported forms of algebra, polynomial calculus, successive percentage
  changes, shortest paths and simple chains of rules. It can compare two known
  definitions. Results identify the source. Unfamiliar prompts can receive a
  high-confidence guess or an abstention. Check answers before relying on them.
- **Auto** can answer with a saved fact, a local solution or a neural reply
  matching a training fingerprint. Other requests can use external AI.
- To try a new problem, send `Solve x+y+z=6, 2x-y+z=3, x+2y-z=2` or
  `Integrate 3x^2 + 2x from 0 to 4`. Try `Compare velocity and acceleration`.
  For more examples, open **Try a problem or teach an answer** in the panel.
- In **Pi Seed only**, send `Teach: What is the capital of Navora? | Lumen Bay`
  or a simple statement such as *The color of Selora is deep violet.* Ask
  *What is the capital of Navora?* or *What is the color of Selora?* in a fresh
  chat on a linked device. Lessons are user assertions and can be wrong.

Each profile gets a private copy of the [network](pcp/base_lm.py). It predicts
bytes using 24 bytes of context and a learned embedding of prompt features.
On eligible turns, backpropagation updates all layers. A step samples at most
1,024 positions from the turn and rehearses public examples. Model-generated
replies train on the prompt alone to avoid reinforcing guesses. User lessons,
local solutions and eligible completed Auto exchanges can train on answers too.
The panel displays accepted updates and the last training loss. Updates can be
skipped for sensitive inputs, tools, files, specialist modes, verification,
failed optimization, timeouts or storage errors. A lower loss on one sample
does not guarantee better results elsewhere.

To preserve earlier learning, Pi Seed trains an independent decoder for the
first eligible answer to each normalized question. These additional weights
grow with new answers. A matching question can recall the protected answer
even after later updates. A taught *What is …?* definition also works with
*Define …* and *… kya hai?*. Other wording may miss the match. Conflicting
lessons leave a protected answer intact. An existing v1 personal checkpoint
is kept for replies that still match its training fingerprints. The packaged
v2 seed also remains available. These safeguards reduce forgetting but cannot
preserve every generation. Storage and server resources are finite.

**Restore original weights** clears personal Pi Seed weights, v1 snapshots and
protected answers across linked devices. Preferences and saved facts stay.
Correcting or forgetting a saved fact resets the shared layers of your private
model, removes its v1 snapshot and drops protected answers linked to that fact.
Other protected answers remain. Use the full Pi Seed reset to remove independently
taught copies. Turning off training pauses Pi Seed on this device.

API clients send `learn_chat: true` and `learn_base: true` on ordinary text calls
to either chat endpoint. Add `base_only: true` to require Pi Seed and keep the
device cookie. No training is shared across profiles. Old chat history is not
replayed and no outside model weights are changed.

#### Learn and review facts

**Learn facts automatically** is on by default for Web Studio users with chat learning
enabled. It applies to new ordinary text conversations. Use sample data and keep private
information out of chat. API clients also set `learn_facts: true` to enable this option.

Try the fictional statement *The capital of Navora is Lumen Bay.* Open a new session
and ask *Navora ki rajdhani kya hai?* A matching reply displays **PCP Fact LM v1**.
Open **Chat learning → Saved facts** to inspect the topic, answer, origin and date.
**Save correction** retrains the affected weights. **Forget** removes the example and
rebuilds the affected model on all linked devices. This leaves normal chat history alone.
Use **Force Web Cross-Check Verification** to bypass direct recall.

For longer notes, start with a topic followed by a colon and one or more paragraphs.
For example, try *Navora Lake: A shallow inlet carries rainwater through reed beds.
Roots slow the water and allow fine sediment to settle. The southern shore has blue lilies.*
Ask *Explain Navora Lake in detail* in a new session. The multiline editor in **Saved facts**
shows the full text and character count. Corrections use the same message budget as chat
(20,000 characters for guests and 200,000 for owners). Learning has no separate answer
length cap. Server time, storage, provider limits and the existing chat limits still apply.

Ordinary text turns can teach direct assertions, notes and educational explanations.
The app may make one additional provider call using the current message, adding cost
and latency. An independent pass never sees the original answer. For a short answer it
checks agreement on the value and topic. For an explanation it proposes important
terms that should occur in the answer. The overlap check cannot verify all claims.
An eligible passage is saved as plain text with its origin. Paragraphs are preserved
and simple Markdown is normalized. Review unverified text and correct mistakes.
Ambiguous, sensitive, tool-oriented, attachment and project turns can be skipped.

The [private neural models](pcp/fact_model.py) learn exact recall. Short facts retain
the character model. Longer or multiline answers use **PCP Fact Net v2**. It trains
position embeddings and binary output weights with gradient descent on UTF-8 data
in independent 4 KiB windows. Window boundaries can cross a Unicode character.
The decoder assembles all predicted bytes before decoding the text. The server checks
the complete output against the reference both before committing weights and at recall.
If the topic or generated text fails to match, ordinary chat handles the question.
Saving a new passage leaves unrelated passage weights alone. These models do not
update the external provider's weights or teach it to reason about the passage.

### Practice web fundamentals

Select **Web Practice** at the top of Web Studio to ask your own question or try the ten-question
practice set in Hinglish or English.

#### Ask your own question

Select **Apna question** or **My question**, enter one concept question or calculation and choose
**Solve & Show**. Use the examples menu for ideas or type directly in chat.

- `/web-basics ask Flexbox aur Grid mein farak kya hai?`
- `/web-basics ask Why should an image have alt text?`
- `/web-basics ask 1180px grid mein 4 equal columns aur 20px gap hai. Har column kitna wide hai?`
- `/web-basics ask How many UTF-8 bytes are in "Pi 😊"?`
- `/web-basics ask Count the top-level keys in this JSON object {"name":"Pi","menu":[1,2]}`

For concept questions, **PCP Web Tutor v1** runs on the app server. A trained classifier selects
a written explanation and example from 24 topics in English and Hinglish. Look for its model
name under the reply. It can miss a topic or choose a related one. Try naming the specific
concept if that happens. This base classifier runs without an external inference service.
See the [training data, measured results and rebuild instructions](training/web_tutor/README.md).

#### Auto-learning

**Web Practice → Apna question / My question** has an **Auto-learning** switch, on by
default. It applies to concept questions from the panel and `/web-basics ask` in chat.
After a strong topic prediction that also matches a unique lesson in the reference text,
the browser learns the wording. Try asking *CSS Grid or flexbox for mosaic tiles?*
and then *Mosaic tiles*. Look for **Learned in this browser** and **Used saved learning**.

For a new web concept, try *What does the IntersectionObserver API do in a browser?*
When the base match is weak, the configured AI provider can draft a bilingual lesson and
review it in a second call. These calls send the question to the provider and can cost
money. A lesson that passes both checks appears as **Web Tutor · AI lesson**. Future
matches use **Web Tutor · saved lesson**. Check important details yourself. If the
provider is unavailable or declines, the tutor falls back to the base lessons or asks
for a clearer question. Expand the example count to see your new topics.

If a topic is wrong or missing, choose one under the reply and click **Teach** or
**Sikhao**. Choose **None of these** to teach the tutor to decline a similar question.
Your correction applies to future matches. You can pause both learning and personalization,
undo the last update, or clear the saved examples from the question panel.
Your personal Web Tutor topic model automatically refits its weights after each new
example, correction or undo. Try a second question, *CSS Grid or flexbox for gallery
cards?*, followed by *Mosaic gallery*. Look for **Web Tutor · personal model** when
learned weights help select a lesson. Exact repeats can reuse a saved label directly.
The model works in your browser by default. With sync enabled, the server retrains
and saves it for paired devices. The weight count indicates model size, not accuracy.
The shared base classifier and the external chat provider keep their original weights.

#### Device sync

Existing examples stay in this browser until you opt in. The browser keeps one undo
snapshot. New examples no longer evict older ones based on a fixed count.

1. From **Web Practice → My question → Device sync**, choose **Start sync** on one device.
2. Use **Show code** and save it privately. Anyone with this code can read and edit the
   learning profile. You need a paired browser or the code to recover access.
3. Enter that code on your other device and choose **Connect**. This merges its existing
   examples with the server profile. Wait for **Synced**.

The app syncs after edits and before concept questions, with retries when connectivity
returns. Use **Sync now** to refresh manually. **Unlink** removes the browser copy.
**Clear** on a linked device clears the shared learning at the next successful sync.
The app sends large imports in batches and displays one page of examples at a time.
Server predictions use the entire saved profile. The app sets no fixed total profile
size. Browser capacity, hosting quotas, available memory and request time still apply.
Use sample data only.

Development uses SQLite under `data/`. For Vercel deployments connect a private
[Blob store](https://vercel.com/docs/vercel-blob/private-storage) to the project and
redeploy. Without a store, browser learning still works.

#### Calculations

Supported calculations include CSS box and grid widths, percentages, vw, rem, em, proportional
image sizing, RGB and hex colors, HTTP status and conditional GET simulations, JSON counts,
UTF-8 bytes, JavaScript string length and GET form encoding for a field named `q`.
Use up to 500 characters per question and 120 for quoted text or a JSON value. Use sample
data only. Leave out personal information, credentials, links, attachments and scripts.

For calculations, Web Studio compares a fixed server-side Python result with a separate check in your
open browser. You see the inputs, result and explanation or a warning if the checks disagree.
For the grid above, three gaps take up 60px, leaving 1120px for four 280px columns.
If a layout question needs help with wording, the configured chat model may receive the
question to identify the calculation and its numbers. The app validates them before use.
Guest chat limits apply. The checks do not navigate to websites or run user commands.

#### Practice set

Predict how the browser handles links, forms, HTML, JSON, redirects, caching and UTF-8.
Use **Hint** before answering or **Retry missed** after the round. Closing the panel keeps
your place until you reload the page. The quiz uses a static question set and needs no model or API key.

To run the same questions in a terminal from a project checkout, use `pcp web-practice`
or `pcp web-practice --lang en`. On Windows, use `.\pcp.cmd web-practice`.

For an explanation from your configured chat model, select **Draft in chat** after an answer
or type `/web-basics 304 milne par bhi browser mein article kaise dikhta hai?`
Review the message and press Send when ready. The quiz does not share your score with chat.

#### Solve & Show on the live site

Open **Web Practice** and choose **Solve & Show** for the current question or **Solve all 10**
for a worked set. You can also type `/web-basics solve 3` or `/web-basics solve all` in chat.
The results appear in chat without changing your quiz score. The buttons leave your draft and
attachments alone. No model key is needed for these ten demonstrations.

On the hosted site, the open browser calculates choices from the examples with browser APIs.
Only the ten choice letters accompany the chat command. A fixed Python program checks the
bundled examples independently on the server. The app displays a worked answer only when
the results agree. Redirects and cache responses are simulations. No external page is opened.
The normal guest chat limits apply.

#### Optional local Chromium checks

From a local checkout with the project virtual environment activated, install the optional browser once.

```powershell
python -m pip install -e ".[full,practice]"
python -m playwright install --only-shell chromium
python -m pcp serve
```

Open the local address shown in the terminal to use the same controls, or run
`python -m pcp web-practice --solve all --lang en`. Only the local owner uses the offline
Playwright Chromium context. The hosted site has no access to the owner's browser or terminal.

### Add a skill

Create `skills/my-skill/SKILL.md` in your workspace, then restart PCP:

```markdown
---
name: my-skill
description: What it does and when to use it.
metadata:
  category: coding
  keywords: "phrase people type, another phrase"
---
The steps to follow.
```

### Add a plugin

```bash
pcp plugin new my-plugin       # creates plugins/my-plugin with a working tool and skill
pcp plugin enable my-plugin    # its code now runs with PCP's own rights
pcp plugin install ./folder    # copies a plugin that you downloaded; it stays off
```

Single `.py` files placed directly in `plugins/` still load at start without being turned on.

### Use with Kilo Code

```bash
pcp kilo setup path/to/project  # adds skills to .kilo/skills and the MCP server to kilo.json
```

To use Kilo's models in PCP, set `KILO_API_KEY` and choose the `kilo` provider.

### Host it safely

A hosted copy treats everyone as a visitor who can only chat. Set `PCP_ACCESS_TOKEN` to a long random value, then use
**Owner sign-in** to reach files, memory, plugins and settings. See [SECURITY.md](SECURITY.md) for the limits, and
[CONTRIBUTING.md](CONTRIBUTING.md) to help build it.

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
   - Supports **Google Gemini**, **Anthropic Claude**, **OpenAI**, **Kilo Gateway**, and **OpenAI-compatible Local Models (Ollama/vLLM)** via [`config/models.yaml`](config/models.yaml).
   - Loads the project-root `.env` before provider initialization; Gemini tries standard API-key mode first (including `AQ.` keys), then falls back to Vertex AI if initialization fails. The default is Gemini 4 Argon. If your key cannot use the chosen model, Gemini 3.8 Flash, 3.6 Flash and then 3.1 Flash Lite are tried.
   - Switch providers/models at runtime via CLI (`/model`), REST API (`POST /api/config/model`), or the Web Studio sidebar.
   - Web chat streams response chunks over Server-Sent Events and reports TTFT plus total latency. Select **Critical / Instant**, **Balanced**, **Deep Pro**, **Coding Agent** or **CTF Solver** from the sidebar.

4. **Router + Multi-Agent Mode**
   - Classifies requests into `chat`, `code`, `math`, `research`, `image`, `file`, and `automation`.
   - Complex tasks automatically engage **Multi-Agent Mode**: `PlannerAgent -> ResearcherAgent -> CoderAgent -> CriticAgent` with a live Pending / Running / Completed / Failed checklist, bounded retries, sandbox verification, and revision loops.
   - The Coder can make workspace edits and returns unified diffs; the Researcher runs multiple focused searches, reads top results, and cites source URLs.
   - Urgent requests use the active provider's fast model; detected real-world emergencies immediately show concise safety steps and emergency contacts.

5. **Workspace Explorer & Permission-Gated Terminal**
   - The Web Studio includes a root-confined file explorer/editor, code search, unified diffs, generated-code artifacts, and a sandboxed HTML preview.
   - Workspace operations reject traversal and symlink escapes and protect `.env*` files. Set `PCP_WORKSPACE_ROOT` to change the workspace; by default it is the project directory.
   - `PCP_RULES.md` provides persistent project instructions. Project memory is stored separately from user memory in the configured ChromaDB.
   - Inspection commands (PowerShell on Windows, bash elsewhere) run automatically. Other commands wait for an Allow / Reject approval in the live chat or terminal panel; API key, token, secret, and password environment variables are not passed to subprocesses.

6. **Short-Term & Permission-Gated Long-Term Memory**
   - **Short-Term**: SQLite-backed conversation history with sliding token budget (`data/pcp_state.db`).
   - **Long-Term**: ChromaDB vector store (`data/chroma_db`) that **requires explicit consent** before saving preferences.

7. **Plugin-Based Tool Layer (7 Core Categories + Auto-Discovery)**
   - **Web**: `web_search` (DuckDuckGo `ddgs`, optional Tavily) + `web_read` (SSRF-guarded `httpx` + BeautifulSoup).
   - **Code Sandbox**: `python_sandbox` (separate process, import allowlist, time and memory limits, env secret stripping, artifact capture).
   - **Files**: `file_reader` & `file_writer` for **PDF, DOCX, XLSX, CSV, JSON, Markdown, TXT, Images**.
   - **Math**: `math_solver` powered by SymPy (algebra, equation solving, calculus, statistics, unit conversion).
   - **Image**: `image_understand` (Pillow + Vision LLM) & `image_generate` (Gemini / OpenAI).
   - **Voice**: `voice_stt` (Whisper / Gemini) & `voice_tts` (Multilingual neural voices via `edge-tts` + OpenAI TTS).
   - **API Connector**: `api_connector` for live Weather (Open-Meteo), Maps/Distance (Nominatim), News (RSS), FX Rates (Frankfurter), Wikipedia, and custom REST connectors in [`config/connectors.yaml`](config/connectors.yaml).
   - `ctf_decode`, `ctf_rsa`, `hash_identify` and `file_triage` for challenge files.

8. **Safety Layer**
   - Pre- and post-execution guards politely refuse weapons/CBRN, malware/cyberattacks, self-harm facilitation, and privacy violations in the user's language, plus AST enforcement in Python sandbox.

---

## Quick Start

Needs Python 3.11 to 3.13. On Linux and macOS, use `pcp` instead of `.\pcp.cmd`.

```powershell
git clone https://github.com/patelpushpendra2007-gif/pi-core-power
cd pi-core-power
python -m venv .venv
.\.venv\Scripts\activate          # Linux and macOS: source .venv/bin/activate
pip install -e ".[full,dev]"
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

```bash
pytest -q
```

## Vercel Serverless Deployment

The root `requirements.txt` contains the lean runtime set used by Vercel. `python-multipart` is included because the FastAPI upload and voice endpoints declare multipart form fields. Deploy the project with Vercel's Python runtime; `api/index.py` exports the FastAPI app and `vercel.json` sends incoming routes to it.

On Vercel, configured data, upload, output, plugin, SQLite, and ChromaDB paths are redirected under `/tmp/pi-core-power`. Serverless `/tmp` storage is temporary and is not shared across cold starts. Long-term and project vector indexes fall back to SQLite when ChromaDB is unavailable. The lean deployment does not install the optional MCP, document parsing, image, math, or voice SDKs; Gemini, Claude, OpenAI, Kilo and chat remain available. Settings changed on the site last until that server instance restarts, so set `PCP_PROVIDER` and `PCP_MODEL` as environment variables to keep a choice.

## Claude-Style Workspace Features

- **Thinking depth**: every response mode sets how hard the model thinks. Critical and Balanced use a low
  level, Deep, Coding Agent and CTF Solver use medium, and the **Extended Thinking** toggle raises any mode to
  high. Gemini 3 and newer get this as a `thinking_level` (their temperature stays at Google's default, as Google
  recommends); Claude gets it as `effort`. Deeper thinking costs tokens and time, not extra requests, so it works
  on the free Gemini quota. With Extended Thinking on, Gemini's thought summary appears under "Thought Process".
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
