// Each browser role has its own chat preference cookie. Never store the pairing code in JS storage.
window.chatLearning = (() => {
  const dialog = document.getElementById("chatLearning");
  const open = document.getElementById("openChatLearning");
  const part = name => document.getElementById("cl" + name);
  const toggleKey = () => "pcp-chat-learning-" + (state.auth.owner ? "owner" : "guest");
  let active = false;
  let factsOn = false;
  let offset = 0;
  let busy = false;
  let profile = null;
  let view = 0;

  function renderFacts(cards) {
    const list = part("FactList");
    list.replaceChildren();
    const sources = {user:"You · unverified", corrected:"Your correction", ai:"AI agreement · unverified",
      explanation:"AI explanation · unverified", cited:"AI reply with supporting source text"};
    for (const card of cards) {
      const item = document.createElement("li");
      const title = document.createElement("strong");
      title.textContent = card.topic;
      const source = document.createElement("small");
      const field = document.createElement("textarea");
      field.setAttribute("aria-label", "Value for " + card.topic);
      field.rows = Math.min(10, Math.max(2, Math.ceil(card.value.length / 38) + card.value.split("\n").length - 1));
      field.value = card.value;
      const count = () => {
        source.textContent = sources[card.source] + " · " + card.date + " · " +
          Array.from(field.value).length.toLocaleString() + " characters";
      };
      field.oninput = count;
      count();
      const actions = document.createElement("div");
      actions.className = "cl-buttons";
      const save = document.createElement("button");
      save.textContent = "Save correction";
      save.onclick = () => {
        const value = field.value.trim();
        if (value && value !== card.value) void action("correct",{fact_id:card.id, value});
      };
      const remove = document.createElement("button");
      remove.textContent = "Forget";
      remove.onclick = () => {
        if (confirm("Forget this fact and retrain the model on linked devices?")) void action("forget",{fact_id:card.id});
      };
      actions.append(save,remove);
      item.append(title,field,source,actions);
      list.appendChild(item);
    }
  }

  function hideCode() {
    part("Code").hidden = true;
    part("Code").value = "";
    part("Input").value = "";
    part("Show").textContent = "Show code";
  }

  function render() {
    const turns = profile?.turns || 0;
    const preferences = [...(profile?.preferences || [])];
    if (profile?.followup_language) preferences.push(profile.followup_language + " follow-ups");
    open.textContent = active ? "Chat learning · On" : "Chat learning · Off";
    part("Enabled").checked = active;
    part("FactsEnabled").checked = active && factsOn;
    part("FactsEnabled").disabled = !active;
    const knowledge = profile?.knowledge || {};
    const count = knowledge.count || 0;
    part("FactSummary").textContent = count + (count === 1 ? " saved fact" : " saved facts");
    part("FactStats").textContent = count
      ? (knowledge.models || ["PCP Fact LM v1"]).join(" + ") + " · " +
        knowledge.parameters.toLocaleString() + " weights · Revision " + knowledge.version
      : "Try a topic followed by a colon and your notes. Then ask about the topic in a new chat.";
    part("FactPages").hidden = count <= 10;
    part("FactPage").textContent = (1 + Math.floor(offset / 10)) + " / " + Math.ceil(count / 10);
    part("Turns").textContent = profile ? turns.toLocaleString() : "–";
    part("Weights").textContent = profile ? profile.parameters.toLocaleString() : "–";
    part("Feedback").textContent = profile ? profile.feedback.toLocaleString() : "–";
    part("Learned").textContent = !active ? "Paused on this device. Saved weights stay available." :
      !profile ? "Checking your profile…" : !turns ? "Send a chat to start learning." :
      preferences.length ? "For your latest chat · " + preferences.join(" · ") : "Learning your preferences across chats.";
    part("Teach").hidden = !turns || !active;
    part("Paired").hidden = !profile?.revision;
    for (const button of dialog.querySelectorAll("button:not(#clClose)")) button.disabled = busy;
    part("Reset").disabled = busy || !(turns || count);
    part("FactPrev").disabled = busy || offset === 0;
    part("FactNext").disabled = busy || offset + 10 >= count;
  }

  async function action(action, extra = {}) {
    if (busy) return;
    const revision = profile?.revision;
    const body = {action, ...extra};
    let refreshFacts = false;
    if (["reset","feedback","forget","correct"].includes(action)) body.revision = revision;
    if (action === "reset" && !confirm("Erase all saved chat facts and preference weights on every linked device? Chat history and Web Tutor will stay as they are.")) return;
    if (action === "leave" && !confirm("Unlink this device? Save your private code first to reconnect later.")) return;
    if (action === "join") {
      body.code = part("Input").value.trim();
      if (!/^[A-Za-z0-9_-]{32}$/.test(body.code)) {
        part("Notice").textContent = "Enter the full 32-character chat code.";
        return;
      }
      if (profile?.turns && !confirm("Switch to this chat profile? Save your current code first. The profiles stay separate.")) return;
    }
    const current = view;
    busy = true;
    if (action !== "facts") part("Notice").textContent = "";
    render();
    try {
      const response = await fetch("/api/chat/learning", {
        method:"POST", credentials:"same-origin", cache:"no-store",
        headers:{"Content-Type":"application/json","X-PCP-Learning":"chat"},
        body:JSON.stringify(body), signal:AbortSignal.timeout(16000)
      });
      const result = await response.json();
      if (!response.ok) {
        part("Notice").textContent = typeof result.detail === "string" ? result.detail : "Refresh to retry.";
        return;
      }
      if (action === "code") {
        if (current === view && !document.hidden && dialog.open && part("Pair").open) {
          part("Code").value = result.code;
          part("Code").hidden = false;
          part("Show").textContent = "Hide code";
          part("Code").select();
        }
        return;
      }
      if (action !== "status") hideCode();
      if (action !== "status" || profile?.revision === revision || !profile) profile = result;
      refreshFacts = action !== "facts";
      if (action === "facts") {
        offset = body.offset;
        if (current === view && dialog.open && part("Facts").open) renderFacts(result.facts || []);
      } else if (["reset","join","leave","correct","forget"].includes(action)) {
        renderFacts([]);
        offset = 0;
      }
      if (action !== "facts") part("Notice").textContent = ({
        feedback:"Preference updated.", reset:"Chat model reset.", join:"Connected to your chat profile.",
        leave:"Unlinked. Your next enabled chat will start a fresh profile.",
        correct:"Fact corrected and weights retrained.", forget:"Fact removed and model updated."
      })[action] || "";
    } catch {
      part("Notice").textContent = "Could not reach chat learning. Refresh to retry.";
    } finally {
      busy = false;
      render();
      if (refreshFacts && dialog.open && part("Facts").open) loadFacts();
    }
  }

  function loadFacts(start = offset) {
    if (!profile?.knowledge?.count) { renderFacts([]); return; }
    void action("facts",{offset:start});
  }

  function show() {
    if (!dialog.open) dialog.showModal();
    render();
    void action("status");
  }

  function record(row, stats) {
    if (stats.updated || stats.fact_used) {
      profile = stats;
      render();
      if (dialog.open && part("Facts").open) loadFacts(0);
    }
    const button = document.createElement("button");
    button.type = "button";
    button.className = "chip";
    button.textContent = stats.fact_used ? "Saved fact · Review" : stats.fact_trained ? "Fact learned · Review" :
      !stats.updated ? "Learning unavailable" :
      stats.applied?.length ? "Adapted · " + stats.applied.join(" · ") : "Chat learning · " + stats.turns;
    button.onclick = () => {
      show();
      if (stats.fact_used || stats.fact_trained) part("Facts").open = true;
    };
    row.querySelector(".meta-bar")?.appendChild(button);
  }

  function bind() {
    if (!state.auth.chat_learning) return;
    try {
      active = localStorage.getItem(toggleKey()) !== "off";
      factsOn = localStorage.getItem(toggleKey()+"-facts") !== "off";
    }
    catch { active = false; }
    open.hidden = false;
    open.onclick = show;
    part("FactsEnabled").onchange = e => {
      factsOn = e.target.checked;
      try { localStorage.setItem(toggleKey()+"-facts",factsOn ? "on" : "off"); }
      catch { part("Notice").textContent = "This setting lasts only until you reload."; }
      render();
    };
    part("Facts").ontoggle = () => {
      if (part("Facts").open) loadFacts(0);
      else { offset = 0; renderFacts([]); }
    };
    part("FactPrev").onclick = () => loadFacts(offset - 10);
    part("FactNext").onclick = () => loadFacts(offset + 10);
    part("Enabled").onchange = e => {
      active = e.target.checked;
      try { localStorage.setItem(toggleKey(), active ? "on" : "off"); }
      catch { part("Notice").textContent = "This setting lasts only until you reload."; }
      render();
    };
    part("Close").onclick = () => dialog.close();
    part("Refresh").onclick = () => action("status");
    part("Reset").onclick = () => action("reset");
    for (const button of dialog.querySelectorAll("[data-preference]")) {
      button.onclick = () => action("feedback",{label:button.dataset.preference});
    }
    part("Show").onclick = () => part("Code").hidden ? action("code") : hideCode();
    part("Join").onclick = () => action("join");
    part("Leave").onclick = () => action("leave");
    part("Input").onkeydown = e => { if (e.key === "Enter") part("Join").click(); };
    part("Pair").ontoggle = () => { if (!part("Pair").open) hideCode(); };
    dialog.addEventListener("close", () => {
      view++;
      hideCode();
      part("Facts").open = false;
      renderFacts([]);
      if (profile) delete profile.facts;
    });
    document.addEventListener("visibilitychange", () => { if (document.hidden) hideCode(); });
    window.addEventListener("storage", e => {
      if (e.key === toggleKey()+"-facts") {
        factsOn = e.newValue !== "off";
        render();
      } else if (e.key === toggleKey()) {
        active = e.newValue !== "off";
        render();
      }
    });
    render();
  }

  return {bind, record, enabled:() => active, factsEnabled:() => active && factsOn};
})();
