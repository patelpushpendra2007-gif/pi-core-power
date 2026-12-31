// An online nearest-neighbour classifier. Its training set stays in this browser.
window.tutorLearning = (() => {
  const capacity = 64;
  const stop = new Set(("a an the what how why do does is are of and be at when to for in on can with by i should it " +
    "my or this that me you explain example between difference use which about html css javascript js " +
    "kya hai hain ke ko ka ki kab karu kaise kyu kyun kare mein me aur ya samjhao batao se " +
    "ek bhi karke kar kis mujhe liye par kaam hota hoti hote nahi ye farak farq").split(" "));
  const key = () => "pcp-web-tutor-learning-v1-" + (state.auth.owner ? "owner" : "guest");
  const control = name => document.getElementById("learning" + name);
  const en = () => document.getElementById("practiceLang").value === "en";
  const defaults = () => ({enabled: true, rows: [], previous: null});
  const validRows = rows => Array.isArray(rows) && rows.length <= capacity &&
    rows.every(r => r && typeof r.topic === "string" && /^[a-z_]{1,32}$/.test(r.topic) &&
      typeof r.confirmed === "boolean" && Array.isArray(r.ids) && r.ids.length && r.ids.length <= 32 &&
      r.ids.every((v, i) => Number.isInteger(v) && v >= 0 && v <= 0xffffffff && (!i || v > r.ids[i-1])));

  function read() {
    try {
      const saved = localStorage.getItem(key());
      if (!saved) return defaults();
      const data = JSON.parse(saved);
      if (typeof data.enabled === "boolean" && validRows(data.rows) &&
          (data.previous === null || validRows(data.previous))) return data;
    } catch { /* Browser policy may disable storage. */ }
    return {enabled:false, rows:[], previous:null, unavailable:true};
  }

  function write(data) {
    try {
      localStorage.setItem(key(), JSON.stringify(data));
      refresh();
      return true;
    } catch {
      control("Summary").textContent = en() ? "Couldn't save in this browser." : "Browser mein save nahi hua.";
      return false;
    }
  }

  // Numeric feature IDs minimize stored text. They are not a privacy boundary.
  function vector(message) {
    const command = message?.trim().match(/^\/web-basics\s+(?:ask|solve)\s+([\s\S]+)$/);
    if (!command || command[1].length > 500 || /[\d<>{}\[\]"“”%#=/\\]|'[^'\n]*'|www\.|:\/\//i.test(command[1])) return [];
    const ids = new Set();
    for (const word of command[1].toLowerCase().match(/[a-z]+/g) || []) {
      if (word.length < 2 || stop.has(word)) continue;
      let id = 2166136261;
      for (const char of word) id = Math.imul(id ^ char.charCodeAt(0), 16777619);
      ids.add(id >>> 0);
    }
    return ids.size > 32 ? [] : [...ids].sort((a,b) => a-b);
  }

  function predict(message) {
    const ids = vector(message);
    if (!ids.length) return undefined;
    const data = read();
    if (!data.enabled) return undefined;
    const matches = [];
    for (const row of data.rows) {
      const common = row.ids.filter(id => ids.includes(id)).length;
      const similarity = common / Math.sqrt(row.ids.length * ids.length);
      if (similarity < 0.70 || (common < 2 && similarity !== 1)) continue;
      matches.push({row, similarity});
    }
    // Confirmed labels take priority. Abstain on close calls across topics.
    const confirmed = matches.filter(m => m.row.confirmed);
    const candidates = (confirmed.length ? confirmed : matches).sort((a,b) => b.similarity - a.similarity);
    const best = candidates[0];
    if (!best) return undefined;
    if (best.similarity < 1 && candidates.some(m => m.row.topic !== best.row.topic && best.similarity - m.similarity < 0.06)) return undefined;
    return {topic:best.row.topic, confirmed:best.row.confirmed};
  }

  function train(ids, topic, confirmed) {
    const data = read();
    if (!data.enabled || !ids.length) return "off";
    const prior = data.rows.find(r => r.ids.join() === ids.join());
    if (prior && (!confirmed || (prior.confirmed && prior.topic === topic))) return "known";
    const rows = data.rows.filter(r => r !== prior);
    if (rows.length === capacity) {
      const index = rows.findIndex(r => !r.confirmed);
      if (index < 0 && !confirmed) return "full";
      rows.splice(Math.max(0, index), 1);
    }
    rows.push({ids, topic, confirmed});
    return write({enabled:true, previous:data.rows, rows}) ? "saved" : "error";
  }

  function refresh() {
    const data = read();
    const english = en();
    control("Toggle").checked = data.enabled;
    control("Toggle").disabled = !!data.unavailable;
    control("Undo").disabled = !data.previous;
    control("Clear").disabled = !data.rows.length && !data.unavailable;
    control("Title").textContent = "Auto-learning";
    control("Undo").textContent = english ? "Undo last" : "Undo";
    control("Clear").textContent = "Clear";
    control("Summary").textContent = data.unavailable
      ? (english ? "Browser storage unavailable." : "Browser storage nahi mila.")
      : (data.enabled ? "" : "Paused · ") + data.rows.length + (english ? " saved in this browser" : " is browser mein saved");
    control("Info").textContent = english
      ? "Learns from strong topic matches and your corrections. Shared browser profiles share learning. Pause to stop saving and using it."
      : "Strong topic matches aur tumhari corrections se seekhta hai. Ek browser profile mein learning shared hai. Pause se seekhna aur use karna rukta hai.";
  }

  function bind() {
    control("Toggle").onchange = event => {
      const data = read();
      if (!write({...data, enabled:event.target.checked})) event.target.checked = data.enabled;
    };
    control("Undo").onclick = () => {
      const data = read();
      if (data.previous) write({enabled:data.enabled, rows:data.previous, previous:null});
    };
    control("Clear").onclick = () => {
      if (!confirm(en() ? "Clear all Web Tutor learning in this browser profile?" :
        "Is browser profile ki Web Tutor learning clear kar dein?")) return;
      const data = read();
      write({enabled:data.enabled, rows:[], previous:null});
    };
    window.addEventListener("storage", event => {
      if (!event.key || event.key === key()) refresh();
    });
    refresh();
  }

  function attach(row, message, result) {
    const meta = result.tutor_feedback;
    if (!meta || !read().enabled) return;
    const ids = vector(message);
    if (!ids.length) return;
    const english = result.language?.code === "en";
    const box = document.createElement("div");
    box.className = "tutor-learning";
    const status = document.createElement("span");
    status.setAttribute("role","status");
    const pick = document.createElement("select");
    pick.setAttribute("aria-label", english ? "Teach the correct topic" : "Sahi topic sikhao");
    pick.add(new Option(english ? "Choose topic" : "Topic chuno", ""));
    for (const [topic,title] of Object.entries(meta.titles).sort((a,b) => a[1].localeCompare(b[1]))) {
      pick.add(new Option(title, topic));
    }
    pick.add(new Option(english ? "None of these" : "Inmein se koi nahi", "other"));
    const save = document.createElement("button");
    save.className = "chip";
    save.type = "button";
    save.textContent = english ? "Teach" : "Sikhao";
    save.disabled = true;
    pick.onchange = () => { save.disabled = !pick.value; };
    save.onclick = () => {
      if (!pick.value) return;
      const outcome = train(ids, pick.value, true);
      if (outcome === "off") {
        status.textContent = "Auto-learning paused";
      } else if (outcome === "error") {
        status.textContent = english ? "Couldn't save." : "Save nahi hua.";
      } else {
        status.textContent = (english ? "Learned for next time · " : "Agli baar ke liye seekha · ") + pick.selectedOptions[0].text;
        save.disabled = true;
      }
    };
    status.textContent = meta.personal ? (english ? "Used browser learning" : "Browser ki learning use ki")
      : (english ? "Teach a topic" : "Topic sikhao");
    if (meta.can_learn && !meta.personal && Object.hasOwn(meta.titles, meta.topic) && ids.length >= 2) {
      const outcome = train(ids, meta.topic, false);
      if (outcome === "saved") status.textContent = english ? "Learned in this browser" : "Is browser mein seekha";
      if (outcome === "error") status.textContent = english ? "Couldn't save." : "Save nahi hua.";
    }
    box.append(status, pick, save);
    row.querySelector(".meta-bar").before(box);
  }

  return {predict, attach, bind, refresh};
})();
