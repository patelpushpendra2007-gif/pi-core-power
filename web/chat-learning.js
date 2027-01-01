// Each browser role has its own chat preference cookie. Never store the pairing code in JS storage.
window.chatLearning = (() => {
  const dialog = document.getElementById("chatLearning");
  const open = document.getElementById("openChatLearning");
  const part = name => document.getElementById("cl" + name);
  const toggleKey = () => "pcp-chat-learning-" + (state.auth.owner ? "owner" : "guest");
  let active = false;
  let busy = false;
  let profile = null;
  let view = 0;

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
    part("Turns").textContent = profile ? turns.toLocaleString() : "–";
    part("Weights").textContent = profile ? profile.parameters.toLocaleString() : "–";
    part("Feedback").textContent = profile ? profile.feedback.toLocaleString() : "–";
    part("Learned").textContent = !active ? "Paused on this device. Saved weights stay available." :
      !profile ? "Checking your profile…" : !turns ? "Send a chat to start learning." :
      preferences.length ? "For your latest chat · " + preferences.join(" · ") : "Learning your preferences across chats.";
    part("Teach").hidden = !turns || !active;
    part("Paired").hidden = !profile?.revision;
    for (const button of dialog.querySelectorAll("button:not(#clClose)")) button.disabled = busy;
    part("Reset").disabled = busy || !turns;
  }

  async function action(action, extra = {}) {
    if (busy) return;
    const revision = profile?.revision;
    const body = {action, ...extra};
    if (["reset","feedback"].includes(action)) body.revision = revision;
    if (action === "reset" && !confirm("Reset chat preferences on every linked device? Chat history and Web Tutor will stay as they are.")) return;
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
    part("Notice").textContent = "";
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
      part("Notice").textContent = ({
        feedback:"Preference updated.", reset:"Chat model reset.", join:"Connected to your chat profile.",
        leave:"Unlinked. Your next enabled chat will start a fresh profile."
      })[action] || "";
    } catch {
      part("Notice").textContent = "Could not reach chat learning. Refresh to retry.";
    } finally {
      busy = false;
      render();
    }
  }

  function show() {
    if (!dialog.open) dialog.showModal();
    render();
    void action("status");
  }

  function record(row, stats) {
    if (stats.updated) {
      profile = stats;
      render();
    }
    const button = document.createElement("button");
    button.type = "button";
    button.className = "chip";
    button.textContent = !stats.updated ? "Learning unavailable" :
      stats.applied?.length ? "Adapted · " + stats.applied.join(" · ") : "Chat learning · " + stats.turns;
    button.onclick = show;
    row.querySelector(".meta-bar")?.appendChild(button);
  }

  function bind() {
    if (!state.auth.chat_learning) return;
    try { active = localStorage.getItem(toggleKey()) !== "off"; }
    catch { active = false; }
    open.hidden = false;
    open.onclick = show;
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
    dialog.addEventListener("close", () => { view++; hideCode(); });
    document.addEventListener("visibilitychange", () => { if (document.hidden) hideCode(); });
    window.addEventListener("storage", e => {
      if (e.key === toggleKey()) {
        active = e.newValue !== "off";
        render();
      }
    });
    render();
  }

  return {bind, record, enabled:() => active};
})();
