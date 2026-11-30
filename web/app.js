const state = {
  sessionId: "web-" + Math.random().toString(36).slice(2, 8),
  modelStatus: null,
  attachments: [],
  mode: "balanced",
  tasks: [],
  workspaceChanges: [],
};

const el = (id) => document.getElementById(id);
const modeDescriptions = {
  critical: "Fastest model, live output, and immediate action-first responses.",
  balanced: "Smart routing, parallel tools, and quick verification.",
  deep: "Gemini 3.0 Pro with full verification for complex work.",
};

async function init() {
  el("sessionLabel").textContent = `Session: ${state.sessionId}`;
  await Promise.all([loadHealthAndModels(), loadLanguages(), loadTools()]);
  bindEvents();
}

async function loadHealthAndModels() {
  const res = await fetch("/api/config/model");
  const data = await res.json();
  state.modelStatus = data;

  const provSel = el("providerSelect");
  provSel.innerHTML = "";
  for (const [name, info] of Object.entries(data.providers)) {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = `${name.toUpperCase()} ${info.configured ? "✓" : "(Needs Key)"}`;
    if (name === data.active.provider) opt.selected = true;
    provSel.appendChild(opt);
  }
  populateModels(data.active.provider, data.active.model);
  updateActiveBadges(data);
}

function populateModels(providerName, selectedModel) {
  const info = state.modelStatus?.providers?.[providerName];
  const modSel = el("modelSelect");
  modSel.innerHTML = "";
  const models = info?.available_models || [];
  for (const m of models) {
    const opt = document.createElement("option");
    opt.value = m;
    opt.textContent = m;
    if (m === selectedModel || (!selectedModel && m === info.default_model)) opt.selected = true;
    modSel.appendChild(opt);
  }
  el("providerStatus").textContent = info?.configured
    ? `Ready (${providerName})`
    : `Set ${info?.api_key_env || "API Key"} in .env for LLM generation`;
}

function updateActiveBadges(data) {
  el("activeBrainBadge").textContent = `Brain: ${data.active.provider}:${data.active.model}`;
}

async function loadLanguages() {
  const res = await fetch("/api/languages");
  const data = await res.json();
  const sel = el("langSelect");
  for (const l of data.languages) {
    const opt = document.createElement("option");
    opt.value = l.code;
    opt.textContent = `${l.name} (${l.native_name})`;
    sel.appendChild(opt);
  }
}

async function loadTools() {
  const res = await fetch("/api/tools");
  const data = await res.json();
  el("toolsCount").textContent = String(data.tools.length);
}

function bindEvents() {
  el("responseModeSelect").addEventListener("change", (event) => {
    state.mode = event.target.value;
    el("responseModeHint").textContent = modeDescriptions[state.mode];
  });

  el("providerSelect").addEventListener("change", (e) => {
    populateModels(e.target.value, null);
  });

  el("switchModelBtn").addEventListener("click", async () => {
    const provider = el("providerSelect").value;
    const model = el("modelSelect").value;
    const res = await fetch("/api/config/model", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider, model, persist: true }),
    });
    const data = await res.json();
    state.modelStatus = data.status;
    updateActiveBadges(data.status);
    populateModels(provider, model);
  });

  el("sendBtn").addEventListener("click", sendMessage);
  el("promptInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });

  document.querySelectorAll(".chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      el("promptInput").value = btn.dataset.prompt;
      sendMessage();
    });
  });

  el("attachBtn").addEventListener("click", () => el("fileInput").click());
  el("fileInput").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    const res = await fetch("/api/files/upload", { method: "POST", body: form });
    const data = await res.json();
    state.attachments.push(data.attachment);
    renderAttachments();
    e.target.value = "";
  });

  el("micBtn").addEventListener("click", startVoiceInput);
  el("openMemoryBtn").addEventListener("click", openMemoryModal);
  el("openToolsBtn").addEventListener("click", openToolsModal);
  el("toggleArtifactsBtn").addEventListener("click", () => setArtifactsOpen(true));
  el("closeArtifactsBtn").addEventListener("click", () => setArtifactsOpen(false));
  el("refreshWorkspaceBtn").addEventListener("click", loadWorkspaceFiles);
  el("workspaceSearchBtn").addEventListener("click", searchWorkspace);
  el("saveWorkspaceFileBtn").addEventListener("click", saveWorkspaceFile);
  el("saveWorkspaceRulesBtn").addEventListener("click", saveWorkspaceRules);
  el("saveProjectMemoryBtn").addEventListener("click", saveProjectMemory);
  el("runTerminalBtn").addEventListener("click", runTerminalCommand);
  el("copyArtifactBtn").addEventListener("click", copyArtifact);
  el("downloadArtifactBtn").addEventListener("click", downloadArtifact);
  el("closeModalBtn").addEventListener("click", () => el("modalBackdrop").classList.add("hidden"));
  el("newChatBtn").addEventListener("click", () => {
    state.sessionId = "web-" + Math.random().toString(36).slice(2, 8);
    el("sessionLabel").textContent = `Session: ${state.sessionId}`;
    el("chatFeed").innerHTML = "";
  });
}

function renderAttachments() {
  const tray = el("attachmentTray");
  if (!state.attachments.length) {
    tray.classList.add("hidden");
    tray.innerHTML = "";
    return;
  }
  tray.classList.remove("hidden");
  tray.innerHTML =
    "<span>Attached:</span> " +
    state.attachments
      .map(
        (a, i) =>
          `<span class="tag-pill">${escapeHtml(a.filename)} (${a.kind}) <button onclick="removeAtt(${i})">×</button></span>`
      )
      .join(" ");
}

window.removeAtt = (idx) => {
  state.attachments.splice(idx, 1);
  renderAttachments();
};

async function sendMessage() {
  const input = el("promptInput");
  const text = input.value.trim();
  if (!text && !state.attachments.length) return;

  appendUserBubble(text || "[Attachment]");
  input.value = "";

  const pending = appendAssistantPending(state.mode);
  state.tasks = [];
  renderArtifactTasks(state.tasks);
  const payload = {
    message: text,
    session_id: state.sessionId,
    preferred_language: el("langSelect").value || null,
    multi_agent: el("multiAgentToggle").checked,
    verify: el("forceVerifyToggle").checked ? true : null,
    mode: state.mode,
    attachments: [...state.attachments],
  };
  state.attachments = [];
  renderAttachments();

  try {
    const res = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    let completed = null;
    let failed = false;
    await consumeSSE(res, (event) => {
      if (event.event === "status") {
        pending.bubble.textContent = `${modeLabels[state.mode]} · ${event.stage}`;
      } else if (event.event === "plan") {
        state.tasks = event.tasks || [];
        renderTaskChecklist(pending.checklist, state.tasks);
        renderArtifactTasks(state.tasks);
      } else if (event.event === "task_update") {
        const index = state.tasks.findIndex((task) => task.step_id === event.task?.step_id);
        if (index >= 0) state.tasks[index] = event.task;
        else if (event.task) state.tasks.push(event.task);
        renderTaskChecklist(pending.checklist, state.tasks);
        renderArtifactTasks(state.tasks);
      } else if (event.event === "verification") {
        renderVerificationStatus(event);
      } else if (event.event === "terminal_approval") {
        setArtifactsOpen(true);
        renderTerminalResult(event.approval);
      } else if (event.event === "artifact") {
        renderArtifactEvent(event);
      } else if (event.event === "delta") {
        if (!pending.started) {
          pending.started = true;
          pending.bubble.textContent = "";
        }
        pending.bubble.textContent += event.text;
        el("chatFeed").scrollTop = el("chatFeed").scrollHeight;
      } else if (event.event === "complete") {
        completed = event.response;
      } else if (event.event === "error") {
        failed = true;
        pending.bubble.textContent = `Request error: ${event.message}`;
      }
    });
    if (completed) {
      pending.row.remove();
      appendAssistantResponse(completed);
      renderResponseArtifacts(completed);
      renderMemoryConsent(completed.pending_memory_proposals || []);
    } else if (!failed) {
      pending.bubble.textContent = "The response stream ended before completion.";
    }
  } catch (err) {
    pending.bubble.textContent = "Request error: " + err.message;
  }
}

const modeLabels = {
  critical: "Critical / Instant",
  balanced: "Balanced",
  deep: "Deep Pro",
};

async function consumeSSE(response, onEvent) {
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || `HTTP ${response.status}`);
  }
  if (!response.body) throw new Error("Streaming response body is unavailable.");

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const dispatch = (block) => {
    const data = block
      .split(/\r?\n/)
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trimStart())
      .join("\n");
    if (data) onEvent(JSON.parse(data));
  };

  while (true) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
    let boundary = /\r?\n\r?\n/.exec(buffer);
    while (boundary) {
      dispatch(buffer.slice(0, boundary.index));
      buffer = buffer.slice(boundary.index + boundary[0].length);
      boundary = /\r?\n\r?\n/.exec(buffer);
    }
    if (done) break;
  }
  if (buffer.trim()) dispatch(buffer);
}

function setArtifactsOpen(open) {
  const drawer = el("artifactsDrawer");
  drawer.classList.toggle("hidden", !open);
  document.querySelector(".app-shell").classList.toggle("artifacts-open", open);
  if (open) {
    loadWorkspaceFiles();
    loadWorkspaceRules();
    loadProjectMemories();
  }
}

function renderTaskChecklist(target, tasks) {
  if (!target) return;
  target.replaceChildren();
  if (!tasks.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "No active plan.";
    target.appendChild(empty);
    return;
  }
  for (const task of tasks) {
    const row = document.createElement("div");
    row.className = "task-item";
    row.dataset.status = task.status || "pending";
    const icon = document.createElement("span");
    icon.className = "task-status";
    icon.textContent = ({ pending: "○", running: "◌", completed: "✓", failed: "!" })[task.status] || "○";
    const text = document.createElement("span");
    text.textContent = `${task.step_id}. ${task.task} · ${task.status} (attempt ${task.attempts || 0})`;
    row.append(icon, text);
    if (task.error) {
      const error = document.createElement("small");
      error.className = "muted";
      error.textContent = task.error;
      text.appendChild(error);
    }
    target.appendChild(row);
  }
}

function renderArtifactTasks(tasks) {
  renderTaskChecklist(el("taskChecklist"), tasks);
}

function renderVerificationStatus(event) {
  const logs = el("artifactLogs");
  const item = document.createElement("div");
  item.className = "card-item";
  item.textContent = `Verify: ${event.status} — ${event.feedback || ""}`;
  logs.prepend(item);
}

function renderArtifactEvent(event) {
  if (event.kind === "diff") {
    appendArtifactDiff(event.path || "Workspace edit", event.diff || "");
  } else if (event.kind === "code") {
    showArtifactCode(event.path || "generated.txt", event.content || "");
  } else if (event.kind === "log") {
    const log = document.createElement("pre");
    log.className = "artifact-code";
    log.textContent = event.text || "";
    el("artifactLogs").prepend(log);
  }
}

function renderResponseArtifacts(resp) {
  state.tasks = resp.task_checklist || state.tasks;
  renderArtifactTasks(state.tasks);
  state.workspaceChanges = resp.workspace_changes || [];
  el("artifactDiffs").replaceChildren();
  for (const change of state.workspaceChanges) {
    appendArtifactDiff(change.path, change.diff);
    showArtifactCode(change.path, change.content);
  }

  const logs = el("artifactLogs");
  logs.replaceChildren();
  for (const trace of resp.tool_traces || []) {
    const entry = document.createElement("pre");
    entry.className = "artifact-code";
    entry.textContent = `${trace.tool_name} · ${trace.success ? "completed" : "failed"} · ${trace.duration_ms}ms\n${trace.output_preview || trace.error || ""}`;
    logs.appendChild(entry);
  }

  if (!state.workspaceChanges.length) {
    const code = String(resp.answer || "").match(/```(?:html|css|javascript|js|typescript|ts|python)?\s*([\s\S]*?)```/i);
    if (code) showArtifactCode("generated-code.txt", code[1].trim());
    else showArtifactCode("", "");
  }
}

function appendArtifactDiff(path, diff) {
  const block = document.createElement("details");
  block.className = "trace-details";
  block.open = true;
  const summary = document.createElement("summary");
  summary.textContent = path;
  const pre = document.createElement("pre");
  pre.className = "artifact-code";
  pre.textContent = diff || "(No content changes)";
  block.append(summary, pre);
  el("artifactDiffs").appendChild(block);
}

function showArtifactCode(path, content) {
  const codeElement = el("artifactCode");
  codeElement.innerHTML = highlightCode(content);
  codeElement.dataset.path = path || "generated-code.txt";
  codeElement.dataset.content = content;
  updatePreview(path, content);
}

function highlightCode(content) {
  const escaped = escapeHtml(content);
  const tokenPattern = /(&quot;[^&\n]*?&quot;|&#39;[^&\n]*?&#39;|\/\/[^\n]*|#[^\n]*|\b(?:async|await|class|const|def|else|for|from|function|if|import|let|new|return|var|while)\b|\b\d+(?:\.\d+)?\b)/g;
  return escaped.replace(tokenPattern, (token) => {
    const type = token.startsWith("//") || token.startsWith("#")
      ? "comment"
      : token.startsWith("&quot;") || token.startsWith("&#39;")
        ? "string"
        : /^\d/.test(token)
          ? "number"
          : "keyword";
    return `<span class="syntax-${type}">${token}</span>`;
  });
}

function updatePreview(path, content) {
  const iframe = el("artifactPreview");
  const extension = String(path || "").split(".").pop().toLowerCase();
  const csp = `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; connect-src 'none'; form-action 'none'; base-uri 'none'">`;
  let preview = content || "";
  if (extension === "css") {
    preview = `<style>${preview.replace(/<\/style/gi, "<\\/style")}</style><main>CSS preview</main>`;
  } else if (extension === "js" || extension === "javascript") {
    preview = `<main id="preview">JavaScript preview</main><script>${preview.replace(/<\/script/gi, "<\\/script")}</script>`;
  }
  iframe.srcdoc = `<!doctype html><html><head>${csp}<meta charset="utf-8"></head><body>${preview}</body></html>`;
}

async function loadWorkspaceFiles() {
  const path = el("workspacePath").value || ".";
  const response = await fetch(`/api/workspace/files?path=${encodeURIComponent(path)}`);
  const data = await response.json();
  const container = el("workspaceFiles");
  container.replaceChildren();
  if (!response.ok) {
    el("workspaceStatus").textContent = data.detail || "Could not list workspace files.";
    return;
  }
  for (const file of data.files || []) {
    const button = document.createElement("button");
    button.className = "workspace-file-button";
    button.textContent = `${file.is_dir ? "▸ " : "📄 "}${file.name}`;
    button.addEventListener("click", () => {
      if (file.is_dir) {
        el("workspacePath").value = file.path;
        loadWorkspaceFiles();
      } else {
        openWorkspaceFile(file.path);
      }
    });
    container.appendChild(button);
  }
}

async function openWorkspaceFile(path) {
  const response = await fetch(`/api/workspace/file?path=${encodeURIComponent(path)}`);
  const data = await response.json();
  if (!response.ok) {
    el("workspaceStatus").textContent = data.detail || "Could not read file.";
    return;
  }
  el("workspaceFilePath").value = data.path;
  el("workspaceEditor").value = data.content;
  el("workspaceStatus").textContent = data.truncated ? "File preview truncated." : "Loaded.";
  showArtifactCode(data.path, data.content);
}

async function searchWorkspace() {
  const query = el("workspaceSearchInput").value.trim();
  if (!query) return;
  const response = await fetch(`/api/workspace/search?q=${encodeURIComponent(query)}`);
  const data = await response.json();
  const container = el("workspaceSearchResults");
  container.replaceChildren();
  if (!response.ok) {
    el("workspaceStatus").textContent = data.detail || "Search failed.";
    return;
  }
  for (const result of data.results || []) {
    const button = document.createElement("button");
    button.className = "workspace-file-button";
    button.textContent = `${result.path}:${result.line} ${result.text}`;
    button.addEventListener("click", () => openWorkspaceFile(result.path));
    container.appendChild(button);
  }
}

async function saveWorkspaceFile() {
  const path = el("workspaceFilePath").value.trim();
  if (!path) {
    el("workspaceStatus").textContent = "Choose a workspace file first.";
    return;
  }
  const response = await fetch("/api/workspace/file", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path, content: el("workspaceEditor").value }),
  });
  const data = await response.json();
  if (!response.ok) {
    el("workspaceStatus").textContent = data.detail || "Save failed.";
    return;
  }
  el("workspaceStatus").textContent = "Saved; unified diff captured.";
  el("workspaceDiff").textContent = data.diff;
  appendArtifactDiff(data.path, data.diff);
  showArtifactCode(data.path, data.content);
}

async function loadWorkspaceRules() {
  const response = await fetch("/api/workspace/rules");
  const data = await response.json();
  if (response.ok) el("workspaceRulesEditor").value = data.content || "";
}

async function saveWorkspaceRules() {
  const response = await fetch("/api/workspace/rules", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path: "PCP_RULES.md", content: el("workspaceRulesEditor").value }),
  });
  const data = await response.json();
  el("workspaceStatus").textContent = response.ok ? "PCP_RULES.md saved." : (data.detail || "Rules save failed.");
}

async function loadProjectMemories() {
  const response = await fetch("/api/workspace/memory");
  const data = await response.json();
  const container = el("projectMemories");
  container.replaceChildren();
  for (const memory of data.memories || []) {
    const entry = document.createElement("div");
    entry.className = "card-item";
    entry.textContent = memory.content;
    container.appendChild(entry);
  }
}

async function saveProjectMemory() {
  const content = el("projectMemoryInput").value.trim();
  if (!content) return;
  const response = await fetch("/api/workspace/memory", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ content }),
  });
  const data = await response.json();
  if (!response.ok) {
    el("workspaceStatus").textContent = data.detail || "Project memory save failed.";
    return;
  }
  el("projectMemoryInput").value = "";
  loadProjectMemories();
}

async function runTerminalCommand() {
  const command = el("terminalCommand").value.trim();
  if (!command) return;
  const response = await fetch("/api/workspace/terminal", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ command }),
  });
  const result = await response.json();
  renderTerminalResult(result);
}

function renderTerminalResult(result) {
  const container = el("terminalResult");
  container.replaceChildren();
  if (result.status === "approval_required") {
    const card = document.createElement("div");
    card.className = "approval-card";
    const message = document.createElement("p");
    message.textContent = result.message;
    const command = document.createElement("pre");
    command.textContent = result.command;
    const allow = document.createElement("button");
    allow.className = "btn-primary";
    allow.textContent = "Allow";
    const reject = document.createElement("button");
    reject.className = "btn-ghost";
    reject.textContent = "Reject";
    allow.addEventListener("click", () => resolveTerminalApproval(result.approval_id, true));
    reject.addEventListener("click", () => resolveTerminalApproval(result.approval_id, false));
    card.append(message, command, allow, reject);
    container.appendChild(card);
    return;
  }
  const output = document.createElement("pre");
  output.className = "artifact-code";
  output.textContent = `${result.status || "unknown"}${result.return_code == null ? "" : ` · exit ${result.return_code}`}\n${result.output || result.error || result.message || ""}`;
  container.appendChild(output);
}

async function resolveTerminalApproval(approvalId, approved) {
  const response = await fetch(`/api/workspace/terminal/${encodeURIComponent(approvalId)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ approved }),
  });
  const result = await response.json();
  renderTerminalResult(result);
}

async function copyArtifact() {
  await navigator.clipboard.writeText(el("artifactCode").dataset.content || "");
}

function downloadArtifact() {
  const code = el("artifactCode");
  const blob = new Blob([code.dataset.content || ""], { type: "text/plain;charset=utf-8" });
  const anchor = document.createElement("a");
  anchor.href = URL.createObjectURL(blob);
  anchor.download = (code.dataset.path || "generated-code.txt").split(/[\\/]/).pop();
  anchor.click();
  URL.revokeObjectURL(anchor.href);
}

function appendUserBubble(text) {
  const row = document.createElement("div");
  row.className = "msg-row user";
  row.innerHTML = `<div class="msg-bubble">${escapeHtml(text)}</div>`;
  el("chatFeed").appendChild(row);
  el("chatFeed").scrollTop = el("chatFeed").scrollHeight;
}

function appendAssistantPending(mode) {
  const row = document.createElement("div");
  row.className = "msg-row assistant";
  const checklist = document.createElement("div");
  checklist.className = "task-checklist";
  row.appendChild(checklist);
  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";
  bubble.textContent = `${modeLabels[mode]} · Connecting...`;
  row.appendChild(bubble);
  el("chatFeed").appendChild(row);
  el("chatFeed").scrollTop = el("chatFeed").scrollHeight;
  return { row, bubble, checklist, started: false };
}

function appendAssistantResponse(resp) {
  const row = document.createElement("div");
  row.className = "msg-row assistant";

  const v = resp.verification;
  let confHtml = "";
  if (v) {
    const cls = v.confidence_band === "high" ? "conf-high" : v.confidence_band === "medium" ? "conf-medium" : "conf-low";
    confHtml = `<span class="conf-badge ${cls}">Confidence: ${Math.round(v.confidence_score * 100)}% (${v.confidence_band.toUpperCase()})</span>`;
  }

  const speakBtnId = "tts-" + Math.random().toString(36).slice(2, 8);
  const metaHtml = `
    <div class="meta-bar">
      ${confHtml}
      <span class="tag-pill">${escapeHtml(resp.language?.name || "English")}</span>
      <span class="tag-pill">Route: ${escapeHtml(resp.route?.primary_intent || "chat")}</span>
      <span class="tag-pill">TTFT: ${resp.ttft_ms ?? resp.latency_ms} ms</span>
      <span class="tag-pill">Total: ${resp.latency_ms} ms</span>
      <button id="${speakBtnId}" class="chip" title="Read aloud via Neural TTS">🔊 Listen</button>
    </div>
  `;

  let detailsHtml = "";
  if (v?.sources?.length) {
    detailsHtml += `<details class="trace-details" open><summary>Sources (${v.sources.length})</summary><ul>${v.sources
      .map((s) => `<li><a class="source-link" href="${escapeHtml(s.url)}" target="_blank">${escapeHtml(s.title)}</a></li>`)
      .join("")}</ul></details>`;
  }
  if (resp.agent_steps?.length) {
    detailsHtml += `<details class="trace-details"><summary>Multi-Agent Collaboration (${resp.agent_steps.length} steps)</summary>${resp.agent_steps
      .map((a) => `<div><strong>${escapeHtml(a.agent_name)}</strong> (${a.duration_ms}ms): ${escapeHtml(a.action)}<pre>${escapeHtml(a.output)}</pre></div>`)
      .join("")}</details>`;
  }
  if (resp.tool_traces?.length) {
    detailsHtml += `<details class="trace-details"><summary>Tool Calls (${resp.tool_traces.length})</summary>${resp.tool_traces
      .map((t) => `<div><strong>${escapeHtml(t.tool_name)}</strong> [${t.success ? "OK" : "ERR"} · ${t.duration_ms}ms]: ${escapeHtml(t.output_preview || t.error)}</div>`)
      .join("")}</details>`;
  }
  if (resp.artifacts?.length) {
    detailsHtml += `<details class="trace-details" open><summary>Generated Files / Artifacts</summary>${resp.artifacts
      .map((p) => `<div><a class="source-link" href="/api/outputs/file?path=${encodeURIComponent(p)}" target="_blank">${escapeHtml(p)}</a></div>`)
      .join("")}</details>`;
  }
  if (resp.internal_thinking) {
    detailsHtml += `<details class="trace-details"><summary>Internal Reasoning (Chain-of-Thought)</summary><pre>${escapeHtml(resp.internal_thinking)}</pre></details>`;
  }

  row.innerHTML = `<div class="msg-bubble">${escapeHtml(resp.answer)}</div>${metaHtml}${detailsHtml}`;
  el("chatFeed").appendChild(row);
  el("chatFeed").scrollTop = el("chatFeed").scrollHeight;

  if (resp.workspace_changes?.length) {
    state.workspaceChanges = resp.workspace_changes;
  }

  el(speakBtnId).addEventListener("click", async () => {
    const r = await fetch("/api/voice/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: resp.answer.slice(0, 1200), language: resp.language?.code || "en" }),
    });
    if (r.ok) {
      const d = await r.json();
      new Audio(d.url).play();
    }
  });
}

function renderMemoryConsent(proposals) {
  const banner = el("memoryConsentBanner");
  if (!proposals.length) {
    banner.classList.add("hidden");
    return;
  }
  const p = proposals[0];
  banner.classList.remove("hidden");
  banner.innerHTML = `
    <span>🧠 <strong>Memory Permission:</strong> ${escapeHtml(p.prompt_text)}</span>
    <div>
      <button class="btn-primary" onclick="decideMemory('${p.proposal_id}', true)">Allow & Save</button>
      <button class="btn-ghost" onclick="decideMemory('${p.proposal_id}', false)">Decline</button>
    </div>
  `;
}

window.decideMemory = async (proposalId, approved) => {
  await fetch("/api/memory/consent", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ proposal_id: proposalId, approved }),
  });
  el("memoryConsentBanner").classList.add("hidden");
};

async function openMemoryModal() {
  const res = await fetch("/api/memory");
  const data = await res.json();
  el("modalTitle").textContent = `ChromaDB Long-Term Memory (${data.memories.length})`;
  const body = el("modalBody");
  body.innerHTML = data.memories.length
    ? data.memories
        .map(
          (m) => `
          <div class="card-item">
            <div><strong>[${escapeHtml(m.category)}]</strong> ${escapeHtml(m.content)}<br><small>Consent: ${escapeHtml(m.consent_type)}</small></div>
            <button class="btn-ghost" onclick="deleteMem('${m.id}')">Delete</button>
          </div>`
        )
        .join("")
    : "<p>No long-term memories stored yet. Preferences are only saved with your permission.</p>";
  el("modalBackdrop").classList.remove("hidden");
}

window.deleteMem = async (id) => {
  await fetch(`/api/memory/${id}`, { method: "DELETE" });
  openMemoryModal();
};

async function openToolsModal() {
  const res = await fetch("/api/tools");
  const data = await res.json();
  el("modalTitle").textContent = `Loaded Plugin Tools (${data.tools.length})`;
  el("modalBody").innerHTML = data.tools
    .map(
      (t) => `<div class="card-item"><div><strong>${escapeHtml(t.name)}</strong> (${escapeHtml(t.category)})<br><small>${escapeHtml(t.description)}</small></div></div>`
    )
    .join("");
  el("modalBackdrop").classList.remove("hidden");
}

function startVoiceInput() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    alert("Browser speech recognition unavailable here. You can upload an audio clip via 📎 instead.");
    return;
  }
  const rec = new SpeechRecognition();
  const langVal = el("langSelect").value;
  rec.lang = langVal === "hi" || langVal === "hinglish" ? "hi-IN" : "en-IN";
  el("micBtn").classList.add("recording");
  rec.onresult = (evt) => {
    el("promptInput").value = evt.results[0][0].transcript;
    el("micBtn").classList.remove("recording");
  };
  rec.onerror = () => el("micBtn").classList.remove("recording");
  rec.onend = () => el("micBtn").classList.remove("recording");
  rec.start();
}

function escapeHtml(str) {
  return String(str || "").replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
}

init();
