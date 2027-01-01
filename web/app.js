const state = {
  sessionId: "web-" + Math.random().toString(36).slice(2, 8),
  modelStatus: null,
  attachments: [],
  mode: "deep",
  auth: { owner: false, login_available: false },
  tasks: [],
  workspaceChanges: [],
  activeProjectId: "",
  projectSessions: {},
  artifactVersions: {},
  activeArtifactId: "",
  activeArtifactVersion: 0,
  streaming: false,
  reasoning: false,
  activeController: null,
  sessionEpoch: 0,
  welcomeNode: null,
  voicePlaying: false,
  liveVoiceMode: false,
  liveVoiceRecognition: null,
  awaitingVoiceRequest: false,
  micListening: false,
  microphoneStream: null,
  microphoneContext: null,
  microphoneAnalyser: null,
  microphoneSamples: null,
  playbackContext: null,
  playbackAnalyser: null,
  playbackSamples: null,
  playbackAudio: null,
  speechMode: "",
  speechToken: 0,
  speechBoundaryStart: 0,
  speechBoundaryDuration: 220,
  speechBoundaryPeak: 0,
  voiceAmplitude: 0,
  pulse: 0,
};

const el = (id) => document.getElementById(id);
let drawerCloseTimer = 0;
const modeDescriptions = {
  critical: "Fastest model, live output, and immediate action-first responses.",
  balanced: "Smart routing, parallel tools, and quick verification.",
  deep: "Your chosen model with a silent Critic review and full verification.",
  code: "Reads, edits and tests files step by step. Commands wait for your approval.",
  browser: "Opens live pages, inspects DOM/console/network errors, audits a11y/perf, and verifies results.",
  ctf: "Decodes, analyses and solves challenge files, and explains each step.",
};

function visualState() {
  if (state.mode === "critical") return "critical";
  if (state.reasoning) return "thinking";
  if (state.streaming || state.voicePlaying) return "streaming";
  return "idle";
}

function updateCoreState() {
  const mode = visualState();
  const shell = document.querySelector(".app-shell");
  if (!shell) return;
  document.body.dataset.aiState = mode;
  shell.classList.remove("state-idle", "state-thinking", "state-streaming", "state-critical");
  shell.classList.add(`state-${mode}`);
  const labels = {
    idle: ["Ready", "Ready"],
    thinking: ["Thinking…", "Planning and checking the answer"],
    streaming: ["Writing…", "Writing the answer"],
    critical: ["Instant mode", "Short, action-first answers"],
  };
  const [header, hero] = labels[mode];
  if (el("coreStatusText")) el("coreStatusText").textContent = header;
  if (el("coreStateText")) el("coreStateText").textContent = hero;
}

function pulseCore(amount = 0.35) {
  state.pulse = Math.min(1, state.pulse + amount);
}

async function init() {
  el("sessionLabel").textContent = `Session: ${state.sessionId}`;
  bindEvents();
  await loadAuth();
  window.chatLearning?.bind();
  const loaders = [loadHealthAndModels(), loadLanguages(), loadTools()];
  if (state.auth.owner) loaders.push(loadProjects());
  await Promise.allSettled(loaders);
  updateCoreState();
}

function notify(message) {
  const box = el("notice");
  box.textContent = message;
  box.classList.remove("hidden");
  window.clearTimeout(notify.timer);
  notify.timer = window.setTimeout(() => box.classList.add("hidden"), 6000);
}

window.addEventListener("unhandledrejection", (event) => {
  if (event.reason?.fromApi) event.preventDefault();
});

// Refusals carry a sentence for the person, so show it and stop the caller.
async function apiFetch(url, options) {
  const res = await fetch(url, options);
  if (![401, 403, 413, 429].includes(res.status)) return res;
  let detail = "That is not allowed.";
  try {
    detail = (await res.json()).detail || detail;
  } catch {
    // Keep the general message when the body is not JSON.
  }
  notify(detail);
  const error = new Error(detail);
  error.fromApi = true;
  throw error;
}

function postJson(url, body) {
  return apiFetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

async function loadAuth() {
  try {
    state.auth = await (await fetch("/api/auth/status")).json();
  } catch {
    notify("The server did not answer. Check that it is running.");
  }
  document.body.classList.toggle("is-guest", !state.auth.owner);
  document.body.classList.toggle("practice-enabled", !!(state.auth.practice_enabled || state.auth.local_practice));
  el("practiceEngines").textContent = state.auth.local_practice ? "Chromium + Python" : "Browser + Python";
  const button = el("authBtn");
  button.classList.toggle("hidden", !state.auth.login_available);
  button.textContent = state.auth.owner ? "Sign out" : "Owner sign-in";
}

async function onAuthButton() {
  if (state.auth.owner) {
    await postJson("/api/auth/logout", {});
    window.location.reload();
    return;
  }
  el("modalTitle").textContent = "Owner sign-in";
  const form = document.createElement("form");
  form.className = "signin-form";
  form.innerHTML = `
    <label for="tokenInput">Access token</label>
    <input id="tokenInput" type="password" autocomplete="current-password" required />
    <button class="btn-primary" type="submit">Sign in</button>
    <p class="muted">This is the PCP_ACCESS_TOKEN value set on the server.</p>`;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    await postJson("/api/auth/login", { token: el("tokenInput").value });
    window.location.reload();
  });
  el("modalBody").replaceChildren(form);
  el("modalBackdrop").classList.remove("hidden");
  el("tokenInput").focus();
}

function applyModelStatus(status) {
  state.modelStatus = status;
  el("providerSelect").value = status.active.provider;
  populateModels(status.active.provider, status.active.model);
  updateActiveBadges(status);
}

async function choosePreset(preset) {
  const data = await (await postJson("/api/config/preset", { preset })).json();
  applyModelStatus(data.status);
  const unsaved = data.switched.saved === false ? " until the server restarts" : "";
  notify(`Using ${data.switched.model}${unsaved}.`);
}

async function discoverModels() {
  const provider = el("providerSelect").value;
  const res = await postJson(`/api/config/models/${encodeURIComponent(provider)}/discover`, {});
  const data = await res.json();
  if (!res.ok) {
    notify(data.detail || "The model list could not be loaded.");
    return;
  }
  state.modelStatus = data.status;
  populateModels(provider, el("modelSelect").value);
  notify(`${data.models.length} models are available for ${provider}.`);
}

function toggleCard({ title, note, enabled, onToggle, onUse }) {
  const card = document.createElement("div");
  card.className = "card-item";
  const text = document.createElement("div");
  const name = document.createElement("strong");
  name.textContent = title;
  const small = document.createElement("small");
  small.textContent = note;
  text.append(name, document.createElement("br"), small);
  const actions = document.createElement("div");
  actions.className = "card-actions";
  if (onUse && enabled) {
    const use = document.createElement("button");
    use.className = "btn-secondary";
    use.textContent = "Use";
    use.addEventListener("click", onUse);
    actions.appendChild(use);
  }
  if (state.auth.owner) {
    const toggle = document.createElement("button");
    toggle.className = "btn-ghost";
    toggle.textContent = enabled ? "Turn off" : "Turn on";
    toggle.setAttribute("aria-label", `${toggle.textContent} ${title}`);
    toggle.addEventListener("click", () => onToggle(!enabled));
    actions.appendChild(toggle);
  }
  card.append(text, actions);
  return card;
}

function emptyNote(message) {
  const note = document.createElement("p");
  note.textContent = message;
  return note;
}

async function openSkillsModal() {
  const data = await (await apiFetch("/api/skills")).json();
  el("modalTitle").textContent = `Skills (${data.skills.length})`;
  const cards = data.skills.map((skill) => toggleCard({
    title: `/${skill.name}`,
    note: `${skill.category} · ${skill.description}`,
    enabled: skill.enabled,
    onUse: () => {
      el("promptInput").value = `/${skill.name} `;
      el("modalBackdrop").classList.add("hidden");
      el("promptInput").focus();
    },
    onToggle: async (enabled) => {
      await postJson(`/api/skills/${encodeURIComponent(skill.name)}`, { enabled });
      await openSkillsModal();
    },
  }));
  const empty = emptyNote("No skills yet. Add a folder with a SKILL.md file to skills/ in your workspace.");
  const errors = (data.errors || []).map((message) => emptyNote(`Skipped ${message}`));
  const children = [...(cards.length ? cards : [empty]), ...errors];
  if (state.auth.owner) {
    const details = document.createElement("details");
    details.className = "card-item";
    const summary = document.createElement("summary");
    summary.textContent = "+ Create custom skill (SKILL.md)";
    summary.style.cursor = "pointer";
    summary.style.fontWeight = "600";
    const form = document.createElement("form");
    form.style.cssText = "display:flex;flex-direction:column;gap:8px;margin-top:10px;";
    form.innerHTML = `
      <input name="name" placeholder="slug-name (e.g., api-audit)" required pattern="[a-z0-9]+(?:-[a-z0-9]+)*" />
      <input name="description" placeholder="Short description of when to use it" required />
      <input name="keywords" placeholder="Trigger keywords (comma-separated, optional)" />
      <textarea name="instructions" rows="4" placeholder="Step-by-step Markdown instructions" required></textarea>
      <button type="submit" class="btn-primary">Save Custom Skill</button>
    `;
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(form);
      const res = await postJson("/api/skills/create", {
        name: String(fd.get("name") || "").trim(),
        description: String(fd.get("description") || "").trim(),
        keywords: String(fd.get("keywords") || "").trim(),
        instructions: String(fd.get("instructions") || "").trim(),
        category: "custom",
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: "Failed to save skill." }));
        notify(err.detail || "Failed to save skill.");
        return;
      }
      notify("Custom skill saved.");
      await openSkillsModal();
    });
    details.append(summary, form);
    children.unshift(details);
  }
  el("modalBody").replaceChildren(...children);
  el("modalBackdrop").classList.remove("hidden");
}

async function openExtensionsModal() {
  const data = await (await apiFetch("/api/extensions")).json();
  el("modalTitle").textContent = `Plugins (${data.plugins.length})`;
  const cards = data.plugins.map((plugin) => toggleCard({
    title: `${plugin.name} ${plugin.version}`,
    note: [
      plugin.error || plugin.description,
      plugin.runs_code ? "Runs Python code with full access." : "",
      plugin.permissions.length ? `Uses: ${plugin.permissions.join(", ")}.` : "",
    ].filter(Boolean).join(" "),
    enabled: plugin.enabled,
    onToggle: async (enabled) => {
      const res = await postJson(`/api/extensions/${encodeURIComponent(plugin.name)}`, { enabled });
      if (!res.ok) notify((await res.json()).detail);
      await Promise.all([openExtensionsModal(), loadTools()]);
    },
  }));
  el("modalBody").replaceChildren(...(cards.length ? cards : [emptyNote("No plugins yet. Run: pcp plugin new my-plugin")]));
  el("modalBackdrop").classList.remove("hidden");
}

async function loadHealthAndModels() {
  const res = await apiFetch("/api/config/model");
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
  const res = await apiFetch("/api/languages");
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
  const res = await apiFetch("/api/tools");
  const data = await res.json();
  el("toolsCount").textContent = String(data.tools.length);
}

function bindEvents() {
  el("chatFeed").addEventListener("click", async (event) => {
    const button = event.target.closest("[data-copy-code]");
    if (!button) return;
    const code = button.closest(".code-block")?.querySelector("code")?.textContent || "";
    try {
      await navigator.clipboard.writeText(code);
      button.textContent = "Copied";
    } catch {
      button.textContent = "Copy failed";
    }
    window.setTimeout(() => { button.textContent = "Copy"; }, 1400);
  });
  el("responseModeSelect").addEventListener("change", (event) => {
    state.mode = event.target.value;
    el("responseModeHint").textContent = modeDescriptions[state.mode];
    updateCoreState();
    const shell = document.querySelector(".app-shell");
    shell.classList.remove("mode-changing");
    requestAnimationFrame(() => shell.classList.add("mode-changing"));
    window.setTimeout(() => shell.classList.remove("mode-changing"), 350);
  });
  el("liveVoiceBtn").addEventListener("click", toggleLiveVoiceMode);
  el("projectSelect").addEventListener("change", selectProject);
  el("createProjectBtn").addEventListener("click", createProject);
  el("saveProjectInstructionsBtn").addEventListener("click", saveProjectInstructions);
  el("uploadProjectFileBtn").addEventListener("click", () => el("projectFileInput").click());
  el("projectFileInput").addEventListener("change", uploadProjectFile);
  el("artifactVersionSelect").addEventListener("change", selectArtifactVersion);

  el("providerSelect").addEventListener("change", (e) => {
    populateModels(e.target.value, null);
  });

  el("switchModelBtn").addEventListener("click", async () => {
    const provider = el("providerSelect").value;
    const model = el("modelSelect").value;
    const res = await apiFetch("/api/config/model", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider, model, persist: true }),
    });
    const data = await res.json();
    state.modelStatus = data.status;
    updateActiveBadges(data.status);
    populateModels(provider, model);
  });

  document.querySelectorAll("[data-preset]").forEach((button) => {
    button.addEventListener("click", () => choosePreset(button.dataset.preset));
  });
  el("discoverModelsBtn").addEventListener("click", discoverModels);
  el("openSkillsBtn").addEventListener("click", openSkillsModal);
  el("openExtensionsBtn").addEventListener("click", openExtensionsModal);
  el("authBtn").addEventListener("click", onAuthButton);

  el("sendBtn").addEventListener("click", sendMessage);
  el("promptInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });

  document.querySelectorAll(".chip[data-prompt]").forEach((btn) => {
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
    const res = await apiFetch("/api/files/upload", { method: "POST", body: form });
    const data = await res.json();
    state.attachments.push(data.attachment);
    renderAttachments();
    e.target.value = "";
  });

  el("micBtn").addEventListener("click", startVoiceInput);
  el("openMemoryBtn").addEventListener("click", openMemoryModal);
  el("openToolsBtn").addEventListener("click", openToolsModal);
  el("openCapabilitiesBtn")?.addEventListener("click", openCapabilitiesModal);
  el("openSchedulesBtn")?.addEventListener("click", openSchedulesModal);
  el("sidebarCtfLabBtn")?.addEventListener("click", () => window.pcpCtfLab?.open());
  el("sidebarToggleBtn")?.addEventListener("click", () => {
    const shell = document.querySelector(".app-shell");
    const open = shell?.classList.toggle("sidebar-open");
    el("sidebarToggleBtn")?.setAttribute("aria-expanded", String(Boolean(open)));
  });
  document.querySelector(".workspace")?.addEventListener("click", (e) => {
    if (e.target.closest("#sidebarToggleBtn")) return;
    const shell = document.querySelector(".app-shell");
    if (shell?.classList.contains("sidebar-open")) {
      shell.classList.remove("sidebar-open");
      el("sidebarToggleBtn")?.setAttribute("aria-expanded", "false");
    }
  });
  el("toggleArtifactsBtn").addEventListener("click", () => {
    const isHidden = el("artifactsDrawer").classList.contains("hidden");
    setArtifactsOpen(isHidden);
  });
  el("closeArtifactsBtn").addEventListener("click", () => setArtifactsOpen(false));
  el("stopBtn")?.addEventListener("click", () => {
    if (state.activeController) {
      state.activeController.abort();
      notify("Stopped current response.");
    }
  });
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
    if (!state.welcomeNode) {
      state.welcomeNode = document.querySelector("#chatFeed .welcome-card");
    }
    if (state.activeController) {
      state.activeController.abort();
      state.activeController = null;
    }
    state.sessionEpoch += 1;
    state.streaming = false;
    state.reasoning = false;
    state.tasks = [];
    state.attachments = [];
    renderAttachments();
    renderArtifactTasks([]);
    setStreamingControls(false);
    el("promptInput").value = "";
    state.sessionId = "web-" + Math.random().toString(36).slice(2, 8);
    el("sessionLabel").textContent = `Session: ${state.sessionId}`;
    const feed = el("chatFeed");
    feed.innerHTML = "";
    if (state.welcomeNode) feed.appendChild(state.welcomeNode);
    updateCoreState();
    notify("Started a fresh session.");
  });
}

function setStreamingControls(active) {
  const stopBtn = el("stopBtn");
  const sendBtn = el("sendBtn");
  if (stopBtn) stopBtn.classList.toggle("hidden", !active);
  if (sendBtn) sendBtn.disabled = active;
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
  if (window.chatLearning?.baseOnly() && (text.startsWith("/") || state.attachments.length ||
      state.activeProjectId || ["code","ctf"].includes(state.mode) || el("forceVerifyToggle").checked)) {
    notify("Pi Seed only supports regular text. Switch to Auto for other tasks.");
    return;
  }
  if (state.streaming && state.activeController) state.activeController.abort();

  if (!state.welcomeNode) {
    state.welcomeNode = document.querySelector("#chatFeed .welcome-card");
  }
  if (state.liveVoiceMode) {
    state.awaitingVoiceRequest = true;
    stopLiveRecognition();
  }
  appendUserBubble(text || "[Attachment]");
  input.value = "";

  const myEpoch = state.sessionEpoch;
  const controller = new AbortController();
  state.activeController = controller;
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
    extended_thinking: el("extendedThinkingToggle").checked,
    response_style: el("responseStyleSelect").value,
    learn_chat: window.chatLearning?.enabled() || false,
    learn_facts: window.chatLearning?.factsEnabled() || false,
    learn_base: window.chatLearning?.baseEnabled() || false,
    base_only: window.chatLearning?.baseOnly() || false,
    project_id: state.activeProjectId || null,
    attachments: [...state.attachments],
  };
  state.attachments = [];
  renderAttachments();
  state.streaming = true;
  state.awaitingVoiceRequest = false;
  state.reasoning = payload.extended_thinking || payload.multi_agent;
  setStreamingControls(true);
  if (state.liveVoiceMode) updateVoiceCaption("Processing your request…");
  updateCoreState();

  try {
    if (CODE_COMMANDS.has(text.trim().split(/\s+/)[0])) {
      await runCodeSlashCommand(text, pending);
      return;
    }
    if (!state.auth.local_practice && /^\/web-basics\s+solve\s+(all|[1-9]|10)$/.test(text)) {
      payload.practice_choices = await practiceBrowserChoices();
    }
    if (!payload.attachments.length && text.startsWith("/web-basics")) {
      if (window.tutorLearning) Object.assign(payload, await window.tutorLearning.prepare(text));
    }
    const res = await apiFetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    let completed = null;
    let failed = false;
    await consumeSSE(res, (event) => {
      if (myEpoch !== state.sessionEpoch) return;
      if (event.event === "status") {
        pending.bubble.textContent = `${modeLabels[state.mode]} · ${event.stage}`;
      } else if (event.event === "plan") {
        state.reasoning = true;
        updateCoreState();
        state.tasks = event.tasks || [];
        renderTaskChecklist(pending.checklist, state.tasks);
        renderArtifactTasks(state.tasks);
      } else if (event.event === "task_update") {
        state.reasoning = true;
        updateCoreState();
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
      } else if (event.event === "mcp_approval") {
        setArtifactsOpen(true);
        renderMCPApproval(event.approval);
      } else if (event.event === "artifact") {
        renderArtifactEvent(event);
      } else if (event.event === "delta") {
        pulseCore(0.18);
        if (!state.reasoning) updateCoreState();
        if (!pending.started) {
          pending.started = true;
          pending.bubble.textContent = "";
        }
        pending.buffer += event.text;
        pending.bubble.innerHTML = renderMarkdown(pending.buffer);
        el("chatFeed").scrollTop = el("chatFeed").scrollHeight;
      } else if (event.event === "complete") {
        completed = event.response;
      } else if (event.event === "error") {
        failed = true;
        pending.bubble.textContent = `Request error: ${event.message}`;
      }
    });
    if (myEpoch !== state.sessionEpoch) return;
    if (completed) {
      pending.row.remove();
      appendAssistantResponse(completed, text);
      if (completed.provider_used === "web-practice" || completed.provider_used === "local-practice") {
        el("chatFeed").lastElementChild.scrollIntoView({ block: "start" });
      }
      renderResponseArtifacts(completed);
      renderMemoryConsent(completed.pending_memory_proposals || []);
      if (state.liveVoiceMode && completed.answer) {
        void speakText(completed.answer, completed.language?.code || "en");
      }
    } else if (!failed) {
      pending.bubble.textContent = "The response stream ended before completion.";
    }
  } catch (err) {
    if (err.name === "AbortError") {
      if (myEpoch === state.sessionEpoch) {
        pending.bubble.textContent = pending.buffer ? `${pending.buffer}\n\n[Stopped by user]` : "Response cancelled.";
      }
      return;
    }
    if (myEpoch === state.sessionEpoch) pending.bubble.textContent = "Request error: " + err.message;
  } finally {
    if (state.activeController === controller) state.activeController = null;
    if (myEpoch === state.sessionEpoch) {
      state.streaming = false;
      state.reasoning = false;
      setStreamingControls(false);
      updateCoreState();
      if (state.liveVoiceMode && !state.voicePlaying) {
        window.setTimeout(resumeLiveListening, 350);
      }
    }
  }
}

// Any other /word is a skill, which the server looks up.
const CODE_COMMANDS = new Set(["/init", "/review", "/fix", "/test", "/compact"]);

const modeLabels = {
  critical: "Critical / Instant",
  balanced: "Balanced",
  deep: "Deep Pro",
  code: "Coding Agent",
  ctf: "CTF Solver",
};

async function runCodeSlashCommand(text, pending) {
  const [command, ...args] = text.trim().split(/\s+/);
  const routes = {
    "/init": ["/api/code/init", {}],
    "/review": ["/api/code/review", {}],
    "/test": ["/api/code/test", {}],
    "/compact": ["/api/code/compact", {
      session_id: state.sessionId,
      language: el("langSelect").value || "en",
    }],
  };
  let endpoint;
  let body;
  if (command === "/fix") {
    const issue = args.join(" ").trim();
    if (!issue) {
      pending.bubble.textContent = "Usage: /fix <issue>";
      return;
    }
    endpoint = "/api/code/fix";
    body = { content: issue };
  } else {
    [endpoint, body] = routes[command];
  }
  const response = await apiFetch(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const result = await response.json();
  if (!response.ok) {
    pending.bubble.textContent = result.detail || `${command} failed.`;
    return;
  }
  if (command === "/init") {
    pending.bubble.textContent = "PCP.md generated from the workspace inventory and current rules.";
    appendArtifactDiff(result.path, result.diff);
    showArtifactCode(result.path, result.content);
    setArtifactsOpen(true);
  } else if (command === "/review") {
    pending.bubble.textContent = result.review || "Review completed.";
    if (result.diff) {
      appendArtifactDiff("git diff", result.diff);
      setArtifactsOpen(true);
    }
  } else if (command === "/fix") {
    renderFixProposal(pending.bubble, result);
  } else if (command === "/test") {
    pending.bubble.textContent = result.status === "approval_required"
      ? "Test execution is waiting for your approval."
      : `${result.status || "Tests finished"}${result.output ? `\n${result.output}` : ""}`;
    setArtifactsOpen(true);
    renderTerminalResult(result);
  } else {
    pending.bubble.textContent = `Conversation compacted.\n${result.summary}`;
  }
}

function renderFixProposal(container, proposal) {
  container.replaceChildren();
  const card = document.createElement("div");
  card.className = "fix-proposal";
  const heading = document.createElement("strong");
  heading.textContent = "Proposed changes (not yet applied)";
  card.appendChild(heading);
  for (const patch of proposal.patches || []) {
    const label = document.createElement("p");
    label.textContent = patch.path;
    const diff = document.createElement("pre");
    diff.textContent = patch.diff;
    card.append(label, diff);
  }
  const allow = document.createElement("button");
  allow.className = "btn-primary";
  allow.textContent = "Apply Fix";
  const reject = document.createElement("button");
  reject.className = "btn-ghost";
  reject.textContent = "Reject";
  allow.addEventListener("click", async () => {
    const response = await apiFetch(`/api/code/fix/${encodeURIComponent(proposal.approval_id)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approved: true }),
    });
    const result = await response.json();
    if (!response.ok) {
      container.textContent = result.detail || "Could not apply the proposed fix.";
      return;
    }
    container.textContent = "Fix applied after approval.";
    for (const item of result.applied || []) appendArtifactDiff(item.path, item.diff);
    setArtifactsOpen(true);
  });
  reject.addEventListener("click", async () => {
    await apiFetch(`/api/code/fix/${encodeURIComponent(proposal.approval_id)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approved: false }),
    });
    container.textContent = "Proposed fix rejected; no files were changed.";
  });
  card.append(allow, reject);
  container.appendChild(card);
}

async function loadProjects() {
  const response = await apiFetch("/api/projects");
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || "Could not load projects.");
  const select = el("projectSelect");
  select.replaceChildren(new Option("No project", ""));
  for (const project of data.projects || []) {
    select.add(new Option(project.name, project.id));
  }
  if (state.activeProjectId && (data.projects || []).some((p) => p.id === state.activeProjectId)) {
    select.value = state.activeProjectId;
  } else {
    state.activeProjectId = "";
    select.value = "";
  }
  renderProjectDetails((data.projects || []).find((p) => p.id === state.activeProjectId));
}

function renderProjectDetails(project) {
  el("projectInstructions").value = project?.instructions || "";
  const list = el("projectDocuments");
  list.replaceChildren();
  for (const projectDocument of project?.documents || []) {
    const item = document.createElement("div");
    item.className = "card-item project-doc";
    item.textContent = `${projectDocument.name} · ${projectDocument.chunks} indexed chunks`;
    list.appendChild(item);
  }
}

function selectProject() {
  state.activeProjectId = el("projectSelect").value;
  const key = state.activeProjectId || "";
  if (!state.projectSessions[key]) {
    state.projectSessions[key] = state.activeProjectId ? `project-${state.activeProjectId.slice(0, 16)}` : state.sessionId;
  }
  state.sessionId = state.projectSessions[key];
  el("sessionLabel").textContent = `Session: ${state.sessionId}`;
  loadProjects();
}

async function createProject() {
  const name = el("projectNameInput").value.trim();
  if (!name) return;
  const response = await apiFetch("/api/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, instructions: el("projectInstructions").value }),
  });
  const data = await response.json();
  if (!response.ok) {
    el("providerStatus").textContent = data.detail || "Project creation failed.";
    return;
  }
  state.activeProjectId = data.project.id;
  state.projectSessions[data.project.id] = `project-${data.project.id.slice(0, 16)}`;
  state.sessionId = state.projectSessions[data.project.id];
  el("projectNameInput").value = "";
  el("sessionLabel").textContent = `Session: ${state.sessionId}`;
  await loadProjects();
}

async function saveProjectInstructions() {
  if (!state.activeProjectId) return;
  const response = await apiFetch(`/api/projects/${encodeURIComponent(state.activeProjectId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ instructions: el("projectInstructions").value }),
  });
  const data = await response.json();
  if (response.ok) renderProjectDetails(data.project);
  else el("providerStatus").textContent = data.detail || "Could not save project instructions.";
}

async function uploadProjectFile(event) {
  const file = event.target.files?.[0];
  if (!file) return;
  if (!state.activeProjectId) {
    el("providerStatus").textContent = "Select a project before adding knowledge files.";
    event.target.value = "";
    return;
  }
  const form = new FormData();
  form.append("file", file);
  const response = await apiFetch(`/api/projects/${encodeURIComponent(state.activeProjectId)}/files`, {
    method: "POST",
    body: form,
  });
  const data = await response.json();
  el("providerStatus").textContent = response.ok
    ? `Indexed ${data.document.name} into project knowledge.`
    : (data.detail || "Project file indexing failed.");
  event.target.value = "";
  if (response.ok) await loadProjects();
}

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
  const shell = document.querySelector(".app-shell");
  window.clearTimeout(drawerCloseTimer);
  if (open) {
    drawer.classList.remove("hidden");
    shell.classList.add("artifacts-open");
    requestAnimationFrame(() => drawer.classList.add("is-open"));
    if (!state.auth.owner) return;
    loadWorkspaceFiles();
    loadWorkspaceRules();
    loadProjectMemories();
  } else {
    drawer.classList.remove("is-open");
    drawerCloseTimer = window.setTimeout(() => {
      drawer.classList.add("hidden");
      shell.classList.remove("artifacts-open");
    }, 370);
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
    const answer = String(resp.answer || "");
    const blocks = [...answer.matchAll(/```([A-Za-z0-9_+-]*)\s*\n([\s\S]*?)```/g)];
    const artifactBlock = blocks.find((match) =>
      ["html", "css", "js", "javascript", "svg", "mermaid", "mmd"].includes(match[1].toLowerCase())
    ) || blocks[0];
    if (artifactBlock) {
      const language = artifactBlock[1].toLowerCase() || "text";
      const extension = language === "javascript" ? "js" : language === "mmd" ? "mermaid" : language;
      showArtifactCode(`generated-artifact.${extension}`, artifactBlock[2].trim(), language);
    } else {
      showArtifactCode("report.md", answer, "markdown");
    }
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

function showArtifactCode(path, content, kind = "") {
  const artifactId = path || "generated-code.txt";
  const versions = state.artifactVersions[artifactId] || [];
  if (!versions.length || versions[versions.length - 1].content !== content) {
    const previous = versions[versions.length - 1]?.content || "";
    versions.push({
      version: versions.length + 1,
      content,
      kind,
      diff: versions.length ? makeArtifactDiff(previous, content) : "",
    });
    state.artifactVersions[artifactId] = versions;
  }
  state.activeArtifactId = artifactId;
  state.activeArtifactVersion = versions.length;
  el("artifactVersionSelect").replaceChildren(
    ...versions.map((item) => new Option(`v${item.version}`, String(item.version)))
  );
  el("artifactVersionSelect").value = String(state.activeArtifactVersion);
  paintArtifactVersion(artifactId, versions[versions.length - 1]);
}

function selectArtifactVersion() {
  const version = Number(el("artifactVersionSelect").value);
  const item = state.artifactVersions[state.activeArtifactId]?.[version - 1];
  if (!item) return;
  state.activeArtifactVersion = version;
  paintArtifactVersion(state.activeArtifactId, item);
}

function paintArtifactVersion(path, item) {
  const codeElement = el("artifactCode");
  codeElement.innerHTML = highlightCode(item.content);
  codeElement.dataset.path = path || "generated-code.txt";
  codeElement.dataset.content = item.content;
  updatePreview(path, item.content, item.kind);
  const diff = el("artifactVersionDiff");
  diff.replaceChildren();
  if (item.diff) {
    const pre = document.createElement("pre");
    pre.className = "artifact-code artifact-version-diff";
    pre.textContent = item.diff;
    diff.appendChild(pre);
  }
}

function makeArtifactDiff(before, after) {
  const oldLines = String(before).split("\n");
  const newLines = String(after).split("\n");
  let prefix = 0;
  while (prefix < oldLines.length && prefix < newLines.length && oldLines[prefix] === newLines[prefix]) prefix += 1;
  let suffix = 0;
  while (
    suffix < oldLines.length - prefix &&
    suffix < newLines.length - prefix &&
    oldLines[oldLines.length - 1 - suffix] === newLines[newLines.length - 1 - suffix]
  ) suffix += 1;
  const removed = oldLines.slice(prefix, oldLines.length - suffix);
  const added = newLines.slice(prefix, newLines.length - suffix);
  return [
    `@@ -${prefix + 1},${removed.length} +${prefix + 1},${added.length} @@`,
    ...removed.map((line) => `-${line}`),
    ...added.map((line) => `+${line}`),
  ].join("\n");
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

function updatePreview(path, content, kind = "") {
  const iframe = el("artifactPreview");
  const extension = String(path || "").split(".").pop().toLowerCase();
  const mode = kind || extension;
  let preview = content || "";
  let scriptPolicy = "script-src 'none'";
  if (mode === "markdown" || mode === "md") {
    preview = `<main class="artifact-markdown">${renderMarkdown(content, false)}</main>`;
  } else if (mode === "mermaid" || mode === "mmd") {
    scriptPolicy = "script-src https://cdn.jsdelivr.net 'unsafe-inline'";
    preview = `<pre class="mermaid">${escapeHtml(content)}</pre><script type="module">import mermaid from 'https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs'; mermaid.initialize({startOnLoad:false,securityLevel:'strict'}); await mermaid.run();</script>`;
  } else if (mode === "svg" || extension === "svg") {
    preview = content.trim().startsWith("<svg")
      ? content
      : `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 400">${content}</svg>`;
  } else if (extension === "css" || mode === "css") {
    preview = `<style>${preview.replace(/<\/style/gi, "<\\/style")}</style><main>CSS preview</main>`;
  } else if (extension === "js" || mode === "js" || mode === "javascript") {
    scriptPolicy = "script-src 'unsafe-inline'";
    preview = `<main id="preview">JavaScript preview</main><script>${preview.replace(/<\/script/gi, "<\\/script")}</script>`;
  } else if (extension === "html" || mode === "html") {
    scriptPolicy = "script-src 'unsafe-inline'";
  }
  const csp = `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; ${scriptPolicy}; style-src 'unsafe-inline'; img-src data: blob:; connect-src 'none'; form-action 'none'; base-uri 'none'">`;
  iframe.srcdoc = `<!doctype html><html><head>${csp}<meta charset="utf-8"></head><body>${preview}</body></html>`;
}

function renderMarkdown(markdown, copyButtons = true) {
  const mathExpressions = [];
  let insideCodeFence = false;
  const lines = [];
  let proseLines = [];
  const protectProseMath = () => {
    if (!proseLines.length) return;
    const protectedText = proseLines.join("\n").replace(
      /\$\$[\s\S]+?\$\$|\$(?!\$)[^$\r\n]+?\$/g,
      (math) => {
        const marker = `\u0000MATH${mathExpressions.length}\u0000`;
        mathExpressions.push(math);
        return marker;
      },
    );
    lines.push(...protectedText.split("\n"));
    proseLines = [];
  };
  for (const line of String(markdown).split(/\r?\n/)) {
    if (!insideCodeFence && /^\s*```[\w+-]*\s*$/.test(line)) {
      protectProseMath();
      lines.push(line);
      insideCodeFence = true;
      continue;
    }
    if (insideCodeFence) {
      lines.push(line);
      if (/^\s*```\s*$/.test(line)) insideCodeFence = false;
      continue;
    }
    proseLines.push(line);
  }
  protectProseMath();

  const inline = (text) => {
    const codeSpans = [];
    let safe = escapeHtml(text).replace(/`([^`]+)`/g, (_match, code) => {
      const marker = `\u0000${codeSpans.length}\u0000`;
      codeSpans.push(`<code>${code}</code>`);
      return marker;
    });
    safe = safe
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/\*([^*]+)\*/g, "<em>$1</em>");
    return safe.replace(/\u0000(\d+)\u0000/g, (_match, index) => codeSpans[Number(index)]);
  };
  const output = [];
  const isList = (line) => /^\s*(?:[-*+]|\d+[.)])\s+/.test(line);
  const isTableSeparator = (line) =>
    /^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
  const isBlockStart = (index) => {
    const line = lines[index] || "";
    return /^\s*```/.test(line) || /^#{1,6}\s+/.test(line) || /^\s*>/.test(line) ||
      isList(line) || (line.includes("|") && isTableSeparator(lines[index + 1] || ""));
  };
  const cells = (line) => {
    const value = line.trim().replace(/^\|/, "").replace(/\|$/, "");
    return value.split("|").map((cell) => cell.trim());
  };

  for (let index = 0; index < lines.length;) {
    const line = lines[index];
    if (!line.trim()) {
      index += 1;
      continue;
    }

    const fence = /^\s*```([\w+-]*)\s*$/.exec(line);
    if (fence) {
      const language = (fence[1] || "text").toLowerCase().replace(/[^a-z0-9_+-]/g, "");
      const codeLines = [];
      index += 1;
      while (index < lines.length && !/^\s*```\s*$/.test(lines[index])) {
        codeLines.push(lines[index]);
        index += 1;
      }
      if (index < lines.length) index += 1;
      const copyButton = copyButtons
        ? '<button class="code-copy-btn" type="button" data-copy-code>Copy</button>'
        : "";
      output.push(
        `<div class="code-block"><div class="code-block-header"><span>${escapeHtml(language)}</span>${copyButton}</div>` +
        `<pre><code class="language-${language}">${highlightCode(codeLines.join("\n"))}</code></pre></div>`,
      );
      continue;
    }

    const heading = /^(#{1,6})\s+(.+)$/.exec(line);
    if (heading) {
      const level = heading[1].length;
      output.push(`<h${level}>${inline(heading[2])}</h${level}>`);
      index += 1;
      continue;
    }

    if (/^\s*>/.test(line)) {
      const quoteLines = [];
      while (index < lines.length && /^\s*>/.test(lines[index])) {
        quoteLines.push(lines[index].replace(/^\s*>\s?/, ""));
        index += 1;
      }
      output.push(`<blockquote><p>${inline(quoteLines.join(" "))}</p></blockquote>`);
      continue;
    }

    if (line.includes("|") && isTableSeparator(lines[index + 1] || "")) {
      const headers = cells(line);
      index += 2;
      const rows = [];
      while (index < lines.length && lines[index].includes("|") && lines[index].trim()) {
        rows.push(cells(lines[index]));
        index += 1;
      }
      output.push(
        `<div class="markdown-table-wrap"><table><thead><tr>${headers.map((cell) => `<th>${inline(cell)}</th>`).join("")}</tr></thead>` +
        `<tbody>${rows.map((row) => `<tr>${headers.map((_header, cellIndex) => `<td>${inline(row[cellIndex] || "")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`,
      );
      continue;
    }

    if (isList(line)) {
      const orderedMatch = /^\s*(\d+)[.)]\s+/.exec(line);
      const ordered = Boolean(orderedMatch);
      const tag = ordered ? "ol" : "ul";
      const startNum = orderedMatch ? Number(orderedMatch[1]) : 1;
      const startAttr = ordered && startNum !== 1 ? ` start="${startNum}"` : "";
      const items = [];
      while (index < lines.length && isList(lines[index]) && /^\s*\d+[.)]\s+/.test(lines[index]) === ordered) {
        items.push(lines[index].replace(/^\s*(?:[-*+]|\d+[.)])\s+/, ""));
        index += 1;
      }
      output.push(`<${tag}${startAttr}>${items.map((item) => `<li>${inline(item)}</li>`).join("")}</${tag}>`);
      continue;
    }

    const paragraph = [line];
    index += 1;
    while (index < lines.length && lines[index].trim() && !isBlockStart(index)) {
      paragraph.push(lines[index]);
      index += 1;
    }
    output.push(`<p>${inline(paragraph.join(" "))}</p>`);
  }
  return output.join("\n").replace(/\u0000MATH(\d+)\u0000/g, (_match, index) =>
    escapeHtml(mathExpressions[Number(index)]));
}

async function loadWorkspaceFiles() {
  const path = el("workspacePath").value || ".";
  const response = await apiFetch(`/api/workspace/files?path=${encodeURIComponent(path)}`);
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
  const response = await apiFetch(`/api/workspace/file?path=${encodeURIComponent(path)}`);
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
  const response = await apiFetch(`/api/workspace/search?q=${encodeURIComponent(query)}`);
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
  const response = await apiFetch("/api/workspace/file", {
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
  const response = await apiFetch("/api/workspace/rules");
  const data = await response.json();
  if (response.ok) el("workspaceRulesEditor").value = data.content || "";
}

async function saveWorkspaceRules() {
  const response = await apiFetch("/api/workspace/rules", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path: "PCP_RULES.md", content: el("workspaceRulesEditor").value }),
  });
  const data = await response.json();
  el("workspaceStatus").textContent = response.ok ? "PCP_RULES.md saved." : (data.detail || "Rules save failed.");
}

async function loadProjectMemories() {
  const response = await apiFetch("/api/workspace/memory");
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
  const response = await apiFetch("/api/workspace/memory", {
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
  const response = await apiFetch("/api/workspace/terminal", {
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

function renderMCPApproval(approval) {
  const container = el("terminalResult");
  const card = document.createElement("div");
  card.className = "approval-card";
  const message = document.createElement("p");
  message.textContent = `MCP tool ${approval.server}.${approval.tool} requests permission.`;
  const args = document.createElement("pre");
  args.textContent = JSON.stringify(approval.arguments || {}, null, 2);
  const allow = document.createElement("button");
  allow.className = "btn-primary";
  allow.textContent = "Allow";
  const reject = document.createElement("button");
  reject.className = "btn-ghost";
  reject.textContent = "Reject";
  const decide = async (approved) => {
    allow.disabled = true;
    reject.disabled = true;
    const response = await apiFetch(`/api/mcp/approvals/${encodeURIComponent(approval.approval_id)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approved }),
    });
    const result = await response.json();
    message.textContent = response.ok
      ? `MCP call ${result.status}.`
      : (result.detail || "Could not resolve MCP permission.");
  };
  allow.addEventListener("click", () => decide(true));
  reject.addEventListener("click", () => decide(false));
  card.append(message, args, allow, reject);
  container.prepend(card);
}

async function resolveTerminalApproval(approvalId, approved) {
  const response = await apiFetch(`/api/workspace/terminal/${encodeURIComponent(approvalId)}`, {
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
  return { row, bubble, checklist, started: false, buffer: "" };
}

function appendAssistantResponse(resp, message = "") {
  if (resp.practice_example) resp.answer = verifyPracticeExample(resp);
  const row = document.createElement("div");
  row.className = "msg-row assistant";

  const v = resp.verification;
  const citations = resp.sources?.length ? resp.sources : (v?.sources || []);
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
      ${resp.model_used ? `<span class="tag-pill">Model: ${escapeHtml(resp.model_used)}${
        resp.model_requested && resp.model_used !== resp.model_requested ? ` (${escapeHtml(resp.model_requested)} did not answer)` : ""
      }</span>` : ""}
      ${(resp.skills_used || []).map((name) => `<span class="tag-pill">Skill: ${escapeHtml(name)}</span>`).join("")}
      <span class="tag-pill">TTFT: ${resp.ttft_ms ?? resp.latency_ms} ms</span>
      <span class="tag-pill">Total: ${resp.latency_ms} ms</span>
      <button id="${speakBtnId}" class="chip" title="Read aloud via Neural TTS">🔊 Listen</button>
      <button type="button" class="chip js-copy-answer" title="Copy answer as Markdown">📋 Copy</button>
    </div>
  `;

  const detectedFlags = window.pcpCtfLab?.extractFlags ? window.pcpCtfLab.extractFlags(resp.answer || "") : [];
  const flagBarHtml = detectedFlags.length
    ? `<div class="flag-detected-bar">
        <div class="ctf-row">${detectedFlags.map((f) => `<span>🚩 <code>${escapeHtml(f)}</code></span>`).join(" ")}</div>
        <div class="ctf-row">
          <button type="button" class="chip js-copy-flag" data-flag="${escapeHtml(detectedFlags[0])}">Copy Flag</button>
          <button type="button" class="chip js-save-flag" data-flag="${escapeHtml(detectedFlags[0])}">Save to Tracker</button>
        </div>
      </div>`
    : "";

  let detailsHtml = "";
  if (citations.length) {
    detailsHtml += `<details class="trace-details" open><summary>Sources (${citations.length})</summary><ul>${citations
      .map((source) => !/^https?:\/\//i.test(source.url)
        ? `<li><span class="source-link">${escapeHtml(source.title)}</span></li>`
        : `<li><a class="source-link" href="${escapeHtml(source.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(source.title)}</a></li>`)
      .join("")}</ul></details>`;
  }
  if (resp.agent_steps?.length) {
    const stepLabel = resp.agent_steps.length === 1 ? "step" : "steps";
    detailsHtml += `<details class="trace-details"><summary>Multi-Agent Collaboration (${resp.agent_steps.length} ${stepLabel})</summary>${resp.agent_steps
      .map((a) => `<div class="trace-card"><strong>${escapeHtml(a.agent_name)}</strong> <span class="tag-pill">${a.duration_ms} ms</span><div>${escapeHtml(a.action)}</div><pre>${escapeHtml(a.output)}</pre></div>`)
      .join("")}</details>`;
  }
  if (resp.tool_traces?.length) {
    detailsHtml += `<details class="trace-details"><summary>Tool Calls (${resp.tool_traces.length})</summary>${resp.tool_traces
      .map((t) => `<div class="trace-card"><div class="ctf-row"><strong>${escapeHtml(t.tool_name)}</strong> <span class="conf-badge ${t.success ? "conf-high" : "conf-low"}">${t.success ? "OK" : "ERR"} · ${t.duration_ms}ms</span></div><pre>${escapeHtml(t.output_preview || t.error)}</pre></div>`)
      .join("")}</details>`;
  }
  if (resp.artifacts?.length) {
    detailsHtml += `<details class="trace-details" open><summary>Generated Files / Artifacts</summary>${resp.artifacts
      .map((p) => `<div><a class="source-link" href="/api/outputs/file?path=${encodeURIComponent(p)}" target="_blank">${escapeHtml(p)}</a></div>`)
      .join("")}</details>`;
  }
  const thoughtHtml = resp.internal_thinking
    ? `<details class="thought-process"><summary>Thought Process · ${Number(resp.thinking_seconds || 0).toFixed(1)}s</summary><pre>${escapeHtml(resp.internal_thinking)}</pre></details>`
    : "";
  row.innerHTML = `${thoughtHtml}<div class="msg-bubble markdown-body">${renderMarkdown(resp.answer)}</div>${flagBarHtml}${metaHtml}${detailsHtml}`;
  if (resp.tutor_feedback) window.tutorLearning?.attach(row, message, resp);
  if (resp.chat_learning) window.chatLearning?.record(row, resp.chat_learning);
  el("chatFeed").appendChild(row);
  const messageElement = row.querySelector(".markdown-body");
  if (typeof window.renderMathInElement === "function" && messageElement) {
    window.renderMathInElement(messageElement, {
      delimiters: [
        { left: "$$", right: "$$", display: true },
        { left: "$", right: "$", display: false },
      ],
      throwOnError: false,
    });
  }
  el("chatFeed").scrollTop = el("chatFeed").scrollHeight;

  if (resp.workspace_changes?.length) {
    state.workspaceChanges = resp.workspace_changes;
  }

  el(speakBtnId).addEventListener("click", () => {
    void speakText(resp.answer.slice(0, 1200), resp.language?.code || "en");
  });
  row.querySelector(".js-copy-answer")?.addEventListener("click", () => {
    void window.pcpCtfLab?.copyText(resp.answer || "", "Answer copied!");
  });
  row.querySelector(".js-copy-flag")?.addEventListener("click", (e) => {
    void window.pcpCtfLab?.copyText(e.currentTarget.dataset.flag, "Flag copied!");
  });
  row.querySelector(".js-save-flag")?.addEventListener("click", (e) => {
    window.pcpCtfLab?.saveFlag({
      title: (message || "Chat CTF Challenge").slice(0, 50),
      category: "Misc",
      flag: e.currentTarget.dataset.flag,
      notes: "Captured from Pi Core Power AI chat.",
    });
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
  await apiFetch("/api/memory/consent", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ proposal_id: proposalId, approved }),
  });
  el("memoryConsentBanner").classList.add("hidden");
};

async function openMemoryModal() {
  const res = await apiFetch("/api/memory");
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
    : "<p>No long-term memories stored yet. Chat learning has separate controls.</p>";
  el("modalBackdrop").classList.remove("hidden");
}

window.deleteMem = async (id) => {
  await apiFetch(`/api/memory/${id}`, { method: "DELETE" });
  openMemoryModal();
};

async function openToolsModal() {
  const res = await apiFetch("/api/tools");
  const data = await res.json();
  el("modalTitle").textContent = `Loaded Plugin Tools (${data.tools.length})`;
  el("modalBody").innerHTML = data.tools
    .map(
      (t) => `<div class="card-item"><div><strong>${escapeHtml(t.name)}</strong> (${escapeHtml(t.category)})<br><small>${escapeHtml(t.description)}</small></div></div>`
    )
    .join("");
  el("modalBackdrop").classList.remove("hidden");
}

async function openCapabilitiesModal() {
  const res = await apiFetch("/api/capabilities");
  const data = await res.json();
  el("modalTitle").textContent = `PCP 6.1 Capabilities Matrix (${data.available_tools}/${data.total_tools} tools)`;
  const summary = `<div class="card-item"><div><strong>Active Model:</strong> ${escapeHtml(data.active_provider || "none")} / ${escapeHtml(data.active_model || "none")}<br><small>Skills: ${data.enabled_skills_count}/${data.skills_count} enabled · MCP Connected: ${data.mcp_connected} · Scheduled Jobs: ${data.scheduled_tasks_count}</small></div></div>`;
  const rows = (data.pillars || [])
    .map(
      (p) => `<div class="card-item"><div><strong>${p.ready ? "✅" : "⚠️"} ${escapeHtml(p.name)}</strong><br><small>${escapeHtml(p.detail)}</small></div></div>`
    )
    .join("");
  el("modalBody").innerHTML = summary + rows;
  el("modalBackdrop").classList.remove("hidden");
}

async function openSchedulesModal() {
  const res = await apiFetch("/api/schedules");
  const data = await res.json();
  const tasks = data.tasks || [];
  el("modalTitle").textContent = `Scheduler & Cron (${tasks.length})`;
  const formHtml = `
    <form id="scheduleCreateForm" class="card-item" style="display:flex;flex-direction:column;gap:8px;">
      <input id="schedTitle" placeholder="Task title (e.g., Daily repo check)" required />
      <textarea id="schedPrompt" rows="2" placeholder="Instructions to run when due" required></textarea>
      <div class="inline-controls">
        <select id="schedType">
          <option value="cron">Recurring (cron)</option>
          <option value="one_off">One-off (UTC ISO)</option>
        </select>
        <input id="schedExpr" placeholder="0 9 * * 1-5 or 2027-01-02T09:00:00Z" required />
      </div>
      <div class="inline-controls">
        <button type="submit" class="btn-primary">Create Scheduled Task</button>
        <button type="button" id="schedRunDueBtn" class="btn-secondary">Run due now</button>
      </div>
    </form>`;
  const listHtml = tasks.length
    ? tasks
        .map(
          (t) => `<div class="card-item">
            <div>
              <strong>${escapeHtml(t.title)}</strong> <small>[${escapeHtml(t.state)} · ${escapeHtml(t.schedule_type)}]</small><br>
              <small>${escapeHtml(t.cron_expression || t.fire_time)} · Next: ${escapeHtml(t.next_run_at)}</small><br>
              <small>${escapeHtml(t.prompt)}</small>
              ${t.last_status ? `<br><small><strong>Last (${escapeHtml(t.last_status)}):</strong> ${escapeHtml((t.last_output || "").slice(0, 180))}</small>` : ""}
            </div>
            <div style="display:flex;gap:6px;">
              <button type="button" class="btn-secondary" data-sched-toggle="${escapeHtml(t.id)}" data-next-state="${t.state === "active" ? "paused" : "active"}">${t.state === "active" ? "Pause" : "Resume"}</button>
              <button type="button" class="btn-ghost" data-sched-delete="${escapeHtml(t.id)}">Delete</button>
            </div>
          </div>`
        )
        .join("")
    : `<p class="muted">No scheduled tasks yet.</p>`;
  const body = el("modalBody");
  body.innerHTML = formHtml + listHtml;
  el("modalBackdrop").classList.remove("hidden");

  el("schedRunDueBtn")?.addEventListener("click", async () => {
    const resp = await postJson("/api/schedules/run-due", {});
    const out = await resp.json().catch(() => ({ count: 0 }));
    notify(`Executed ${out.count || 0} due scheduled task(s).`);
    openSchedulesModal();
  });

  el("scheduleCreateForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const kind = el("schedType").value;
    const expr = el("schedExpr").value.trim();
    const payload = {
      title: el("schedTitle").value.trim(),
      prompt: el("schedPrompt").value.trim(),
      schedule_type: kind,
      cron_expression: kind === "cron" ? expr : "",
      fire_time: kind === "one_off" ? expr : "",
    };
    const resp = await postJson("/api/schedules", payload);
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({ detail: "Failed to create schedule." }));
      notify(err.detail || "Failed to create schedule.");
      return;
    }
    notify("Scheduled task saved.");
    openSchedulesModal();
  });
  body.querySelectorAll("[data-sched-toggle]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await postJson(`/api/schedules/${encodeURIComponent(btn.dataset.schedToggle)}/state`, {
        state: btn.dataset.nextState,
      });
      openSchedulesModal();
    });
  });
  body.querySelectorAll("[data-sched-delete]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await apiFetch(`/api/schedules/${encodeURIComponent(btn.dataset.schedDelete)}`, { method: "DELETE" });
      openSchedulesModal();
    });
  });
}

function updateVoiceCaption(text) {
  const caption = el("liveVoiceCaptions");
  if (caption) caption.textContent = text;
}

function syncLiveVoiceUI() {
  const shell = document.querySelector(".app-shell");
  const button = el("liveVoiceBtn");
  shell?.classList.toggle("live-voice-mode", state.liveVoiceMode);
  const caption = el("liveVoiceCaptions");
  if (caption) caption.hidden = !state.liveVoiceMode;
  if (!button) return;
  button.setAttribute("aria-pressed", String(state.liveVoiceMode));
  button.textContent = state.liveVoiceMode ? "Live Voice · On" : "Live Voice";
  button.title = state.liveVoiceMode
    ? "Stop hands-free Live Voice HUD"
    : "Start hands-free Live Voice HUD";
}

async function startMicrophoneMonitor() {
  if (state.microphoneStream && state.microphoneAnalyser) return true;
  const getUserMedia = navigator.mediaDevices?.getUserMedia;
  const AudioContextConstructor = window.AudioContext || window.webkitAudioContext;
  if (!getUserMedia || !AudioContextConstructor) {
    updateVoiceCaption("Live microphone analysis is unavailable in this browser.");
    return false;
  }
  try {
    const stream = await getUserMedia.call(navigator.mediaDevices, {
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      video: false,
    });
    const context = new AudioContextConstructor();
    const analyser = context.createAnalyser();
    analyser.fftSize = 512;
    analyser.smoothingTimeConstant = 0.76;
    context.createMediaStreamSource(stream).connect(analyser);
    state.microphoneStream = stream;
    state.microphoneContext = context;
    state.microphoneAnalyser = analyser;
    state.microphoneSamples = new Uint8Array(analyser.fftSize);
    state.micListening = true;
    await context.resume();
    return true;
  } catch (error) {
    state.microphoneStream?.getTracks().forEach((track) => track.stop());
    state.microphoneStream = null;
    state.microphoneContext?.close().catch(() => {});
    state.microphoneContext = null;
    state.microphoneAnalyser = null;
    state.microphoneSamples = null;
    state.micListening = false;
    updateVoiceCaption(`Microphone access failed: ${error.name || "permission unavailable"}.`);
    return false;
  }
}

async function stopMicrophoneMonitor() {
  state.micListening = false;
  state.microphoneStream?.getTracks().forEach((track) => track.stop());
  state.microphoneStream = null;
  state.microphoneAnalyser = null;
  state.microphoneSamples = null;
  if (state.microphoneContext) {
    const context = state.microphoneContext;
    state.microphoneContext = null;
    try {
      await context.close();
    } catch {
      // The audio context may already be closed by the browser.
    }
  }
}

function stopLiveRecognition() {
  const recognition = state.liveVoiceRecognition;
  state.liveVoiceRecognition = null;
  if (!recognition) return;
  try {
    recognition.stop();
  } catch {
    // Recognition may have ended naturally between a result and this call.
  }
}

function startLiveRecognition() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!state.liveVoiceMode || state.streaming || state.voicePlaying || state.awaitingVoiceRequest ||
    state.liveVoiceRecognition || !SpeechRecognition) return;
  const recognition = new SpeechRecognition();
  const language = el("langSelect").value;
  recognition.lang = language === "hi" || language === "hinglish"
    ? "hi-IN"
    : language === "en" || !language
      ? "en-IN"
      : language;
  recognition.continuous = true;
  recognition.interimResults = true;
  state.liveVoiceRecognition = recognition;
  recognition.onstart = () => {
    el("micBtn").classList.add("recording");
    updateVoiceCaption("Listening — speak naturally.");
  };
  recognition.onresult = (event) => {
    let interim = "";
    const finalParts = [];
    for (let index = event.resultIndex || 0; index < event.results.length; index += 1) {
      const result = event.results[index];
      const transcript = result[0]?.transcript?.trim();
      if (!transcript) continue;
      if (result.isFinal) finalParts.push(transcript);
      else interim += `${transcript} `;
    }
    if (interim.trim()) updateVoiceCaption(`You: ${interim.trim()}`);
    const finalText = finalParts.join(" ").trim();
    if (!finalText || state.streaming || state.awaitingVoiceRequest) return;
    state.awaitingVoiceRequest = true;
    el("promptInput").value = finalText;
    updateVoiceCaption(`You: ${finalText}`);
    pulseCore(0.45);
    stopLiveRecognition();
    window.setTimeout(() => {
      if (!state.liveVoiceMode || !state.awaitingVoiceRequest || state.streaming) return;
      void sendMessage();
    }, 60);
  };
  recognition.onerror = (event) => {
    if (!state.liveVoiceMode) return;
    if (event.error === "not-allowed" || event.error === "service-not-allowed") {
      void stopLiveVoiceMode("Browser speech recognition permission was denied.");
    } else if (event.error !== "no-speech" && event.error !== "aborted") {
      updateVoiceCaption(`Voice recognition error: ${event.error}.`);
    }
  };
  recognition.onend = () => {
    el("micBtn").classList.remove("recording");
    if (state.liveVoiceRecognition === recognition) state.liveVoiceRecognition = null;
    if (state.liveVoiceMode && !state.streaming && !state.voicePlaying && !state.awaitingVoiceRequest) {
      window.setTimeout(startLiveRecognition, 380);
    }
  };
  try {
    recognition.start();
  } catch (error) {
    state.liveVoiceRecognition = null;
    updateVoiceCaption(`Could not start voice recognition: ${error.name || "unknown error"}.`);
  }
}

function resumeLiveListening() {
  if (!state.liveVoiceMode || state.streaming || state.voicePlaying || state.awaitingVoiceRequest) return;
  updateVoiceCaption("Listening — speak naturally.");
  startLiveRecognition();
}

async function toggleLiveVoiceMode() {
  if (state.liveVoiceMode) {
    await stopLiveVoiceMode();
    return;
  }
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    const msg = "Live Voice needs browser Speech Recognition (Chrome/Edge with mic enabled).";
    updateVoiceCaption(msg);
    notify(msg);
    return;
  }
  state.liveVoiceMode = true;
  syncLiveVoiceUI();
  updateVoiceCaption("Requesting microphone access…");
  const microphoneReady = await startMicrophoneMonitor();
  if (!state.liveVoiceMode) return;
  if (!microphoneReady) {
    const msg = "Live Voice is off — microphone permission is required.";
    await stopLiveVoiceMode(msg);
    notify(msg);
    return;
  }
  startLiveRecognition();
}

async function stopLiveVoiceMode(message = "Live Voice HUD standing by.") {
  state.liveVoiceMode = false;
  state.awaitingVoiceRequest = false;
  stopLiveRecognition();
  state.speechToken += 1;
  if (window.speechSynthesis) window.speechSynthesis.cancel();
  if (state.playbackAudio) {
    state.playbackAudio.pause();
    state.playbackAudio = null;
  }
  state.voicePlaying = false;
  state.speechMode = "";
  state.voiceAmplitude = 0;
  if (state.playbackContext) {
    const context = state.playbackContext;
    state.playbackContext = null;
    try {
      await context.close();
    } catch {
      // The browser may close the audio context while stopping playback.
    }
  }
  await stopMicrophoneMonitor();
  syncLiveVoiceUI();
  updateVoiceCaption(message);
  updateCoreState();
}

function finishSpeech(token) {
  if (token !== state.speechToken) return;
  state.voicePlaying = false;
  state.speechMode = "";
  state.speechBoundaryPeak = 0;
  state.voiceAmplitude = 0;
  state.playbackAnalyser = null;
  state.playbackSamples = null;
  state.playbackAudio = null;
  if (state.playbackContext) {
    const context = state.playbackContext;
    state.playbackContext = null;
    context.close().catch(() => {});
  }
  updateCoreState();
  if (state.liveVoiceMode) window.setTimeout(resumeLiveListening, 350);
}

function speechLanguage(language) {
  if (language === "hi" || language === "hinglish") return "hi-IN";
  if (language === "en" || !language) return "en-IN";
  return language;
}

async function speakText(text, language) {
  const spokenText = String(text || "").trim();
  if (!spokenText) return;
  if (state.liveVoiceRecognition) {
    state.awaitingVoiceRequest = true;
    stopLiveRecognition();
  }
  state.awaitingVoiceRequest = false;
  const token = ++state.speechToken;
  state.voicePlaying = true;
  state.speechMode = "pending";
  state.speechBoundaryStart = performance.now();
  state.speechBoundaryDuration = 240;
  state.speechBoundaryPeak = 0.28;
  updateCoreState();
  pulseCore(0.7);
  if (state.liveVoiceMode) updateVoiceCaption(spokenText);

  if (window.speechSynthesis && window.SpeechSynthesisUtterance) {
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(spokenText.slice(0, 1600));
    utterance.lang = speechLanguage(language);
    state.speechMode = "synthesis";
    utterance.onstart = () => {
      if (token !== state.speechToken) return;
      state.voicePlaying = true;
      state.speechBoundaryStart = performance.now();
      state.speechBoundaryPeak = 0.38;
      updateCoreState();
    };
    utterance.onboundary = (event) => {
      if (token !== state.speechToken) return;
      const character = utterance.text.charAt(event.charIndex || 0).toLowerCase();
      const isVowel = /[aeiouаеёиоуыэюя]/i.test(character);
      state.speechBoundaryStart = performance.now();
      state.speechBoundaryDuration = Math.max(130, Math.min(440, (event.charLength || 4) * 55));
      state.speechBoundaryPeak = isVowel ? 0.98 : 0.56;
      pulseCore(isVowel ? 0.22 : 0.12);
    };
    utterance.onend = () => finishSpeech(token);
    utterance.onerror = () => finishSpeech(token);
    window.speechSynthesis.speak(utterance);
    return;
  }

  try {
    const response = await apiFetch("/api/voice/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: spokenText.slice(0, 1200), language: language || "en" }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Speech generation failed.");
    const audio = new Audio(result.url);
    state.playbackAudio = audio;
    state.speechMode = "audio";
    const AudioContextConstructor = window.AudioContext || window.webkitAudioContext;
    if (AudioContextConstructor) {
      try {
        const context = new AudioContextConstructor();
        const analyser = context.createAnalyser();
        analyser.fftSize = 512;
        const source = context.createMediaElementSource(audio);
        source.connect(analyser);
        analyser.connect(context.destination);
        state.playbackContext = context;
        state.playbackAnalyser = analyser;
        state.playbackSamples = new Uint8Array(analyser.fftSize);
        await context.resume();
      } catch {
        state.playbackAnalyser = null;
        state.playbackSamples = null;
      }
    }
    audio.addEventListener("ended", () => finishSpeech(token), { once: true });
    audio.addEventListener("error", () => finishSpeech(token), { once: true });
    await audio.play();
  } catch (error) {
    finishSpeech(token);
    if (state.liveVoiceMode) updateVoiceCaption(`Could not play speech: ${error.message}`);
  }
}

function startVoiceInput() {
  if (state.liveVoiceMode) {
    void stopLiveVoiceMode();
    return;
  }
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    notify("Voice input is unavailable in this browser. Try Chrome or Edge.");
    return;
  }
  const recognition = new SpeechRecognition();
  recognition.lang = speechLanguage(el("langSelect").value);
  el("micBtn").classList.add("recording");
  notify("Listening… speak into your microphone.");
  void startMicrophoneMonitor();
  recognition.onresult = (event) => {
    el("promptInput").value = event.results[0][0].transcript;
    el("micBtn").classList.remove("recording");
  };
  recognition.onerror = (event) => {
    el("micBtn").classList.remove("recording");
    if (event.error && event.error !== "aborted") {
      notify(`Voice input error: ${event.error}`);
    }
  };
  recognition.onend = () => {
    el("micBtn").classList.remove("recording");
    if (!state.liveVoiceMode) void stopMicrophoneMonitor();
  };
  try {
    recognition.start();
  } catch (error) {
    el("micBtn").classList.remove("recording");
    void stopMicrophoneMonitor();
    const msg = `Could not start voice input: ${error.name || "unknown error"}.`;
    updateVoiceCaption(msg);
    notify(msg);
  }
}

function escapeHtml(str) {
  return String(str || "").replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
}

init();
