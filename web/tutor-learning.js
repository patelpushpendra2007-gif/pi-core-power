// Personal Web Tutor training with optional server persistence.
window.tutorLearning = (() => {
  const stop = new Set(("a an the what how why do does is are of and be at when to for in on can with by i should it " +
    "my or this that me you explain example between difference use which about html css javascript js " +
    "kya hai hain ke ko ka ki kab karu kaise kyu kyun kare mein me aur ya samjhao batao se " +
    "ek bhi karke kar kis mujhe liye par kaam hota hoti hote nahi ye farak farq").split(" "));
  const key = () => "pcp-web-tutor-learning-v1-" + (state.auth.owner ? "owner" : "guest");
  const control = name => document.getElementById("learning" + name);
  const en = () => document.getElementById("practiceLang").value === "en";
  const defaults = () => ({enabled: true, rows: [], previous: null});
  const validRows = rows => Array.isArray(rows) &&
    rows.every(r => r && typeof r.topic === "string" && (/^[a-z_]{1,32}$/.test(r.topic) ||
      (/^learned_[a-f0-9]{20}$/.test(r.topic) && typeof r.lesson?.title === "string" &&
       typeof r.lesson.en === "string" && typeof r.lesson.hinglish === "string")) &&
      typeof r.confirmed === "boolean" && Array.isArray(r.ids) && r.ids.length && r.ids.length <= 32 &&
      r.ids.every((v, i) => Number.isInteger(v) && v >= 0 && v <= 0xffffffff && (!i || v > r.ids[i-1])));

  function read() {
    try {
      const saved = localStorage.getItem(key());
      if (!saved) return defaults();
      const data = JSON.parse(saved);
      if (typeof data.enabled === "boolean" && validRows(data.rows) && (!data.cloud ||
          (typeof data.cloud.profile === "string" && Array.isArray(data.cloud.pending))) &&
          (data.previous === null || validRows(data.previous))) return data;
    } catch { /* Browser policy may disable storage. */ }
    return {enabled:false, rows:[], previous:null, unavailable:true};
  }

  function write(data, changes = []) {
    if (changes.length && data.cloud) data.cloud.pending.push(...changes);
    try {
      localStorage.setItem(key(), JSON.stringify(data));
      refresh();
      if (changes.length && data.cloud) void sync(true);
      return true;
    } catch {
      control("Summary").textContent = en() ? "Couldn't save in this browser." : "Browser mein save nahi hua.";
      return false;
    }
  }

  // Numeric feature IDs minimize stored text. They are not a privacy boundary.
  function vector(message) {
    const command = message?.trim().match(/^\/web-basics\s+(?:ask|solve)\s+([\s\S]+)$/);
    if (!command || command[1].length > 500 || /\b\d|[<>{}\[\]"“”%#=/\\]|'[^'\n]*'|www\.|:\/\//i.test(command[1])) return [];
    const ids = new Set();
    for (const word of command[1].toLowerCase().match(/[a-z][a-z0-9]*/g) || []) {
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
    const corrections = matches.filter(m => m.row.confirmed);
    const candidates = (corrections.length ? corrections : matches).sort((a,b) => b.similarity - a.similarity);
    const best = candidates[0];
    if (!best) return undefined;
    if (best.similarity < 1 && candidates.some(m => m.row.topic !== best.row.topic && best.similarity - m.similarity < 0.06)) return undefined;
    const {topic, confirmed, lesson} = best.row;
    return lesson ? {topic,confirmed,lesson} : {topic,confirmed};
  }

  // Same one-vs-rest logistic fit as pcp/tutor/personal.py for unpaired browsers.
  // Only the examples need persistence. The local weights are rebuilt on reload.
  let fitted = null;
  function localModel(rows) {
    const signature = key() + JSON.stringify(rows.map(r => [r.ids, r.topic, r.confirmed]));
    if (fitted?.signature === signature) return fitted;
    const weights = new Map();
    for (const row of rows) for (const word of row.ids) {
      if (!weights.has(word)) weights.set(word, new Map());
      const labels = weights.get(word);
      labels.set(row.topic, (labels.get(row.topic) || 0) + (row.confirmed ? 3 : 1));
    }
    let parameters = 0;
    for (const labels of weights.values()) {
      const total = Array.from(labels.values()).reduce((x,y) => x+y, 0);
      for (const [topic, positives] of labels) {
        let w = 0;
        for (let epoch=0; epoch<12; epoch++) {
          w += 2 * (positives/total - 1/(1+Math.exp(-w)) - 0.04*w/total);
        }
        labels.set(topic, Number(w.toFixed(6)));
        parameters++;
      }
    }
    fitted = {weights, signature, parameters};
    return fitted;
  }

  function localPrediction(message, ids, data) {
    const nearest = predict(message);
    if (nearest?.confirmed || data.rows.some(r => r.ids.join() === ids.join())) return nearest;
    const {weights} = localModel(data.rows);
    const scores = new Map();
    for (const word of ids) for (const [topic,w] of weights.get(word) || []) {
      const score = scores.get(topic) || {topic, sum:0, hits:0};
      score.sum += w / ids.length;
      if (w > 0) score.hits++;
      scores.set(topic,score);
    }
    const [best,runner] = Array.from(scores.values()).sort((a,b) => b.sum-a.sum);
    if (!best || best.hits < 2 || best.hits*3 < ids.length*2 || best.sum < 1.1 ||
        best.sum - (runner?.sum || 0) < 0.35 || best.topic === "other") return nearest;
    const row = data.rows.findLast(r => r.topic === best.topic);
    return {topic:row.topic, confirmed:false, lesson:row.lesson, source:"weights"};
  }

  function train(ids, topic, confirmed, lesson) {
    const data = read();
    if (!data.enabled || !ids.length) return "off";
    const prior = data.rows.find(r => r.ids.join() === ids.join());
    if (prior && (!confirmed || (prior.confirmed && prior.topic === topic))) return "known";
    const rows = data.rows.filter(r => r !== prior);
    const row = {ids, topic, confirmed};
    if (lesson) row.lesson = lesson;
    rows.push(row);
    return write({...data, previous:data.rows, rows, edit:{row,before:prior}}, [{op:"put",row}]) ? "saved" : "error";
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
    const topics = new Map(data.rows.filter(r => r.lesson).map(r => [r.topic, r.lesson.title]));
    control("Topics").replaceChildren(...Array.from(topics.values(), title => {
      const li = document.createElement("li");
      li.textContent = title;
      return li;
    }));
    const cloud = data.cloud;
    const training = cloud?.training;
    const examples = training?.examples ?? data.rows.length;
    const topicCount = training?.new_topics ?? topics.size;
    const parameters = cloud ? training?.parameters : localModel(data.rows).parameters;
    control("Model").textContent = data.unavailable ? "" : cloud?.pending.length
      ? (english ? "Training pending sync" : "Sync ke baad training hogi")
      : parameters ? (cloud ? "Server model · v" + cloud.revision : "Browser model") + " · " + parameters + " weights"
      : (english ? "Personal model learns after the first example" : "Pehle example se personal model seekhega");
    control("Pages").hidden = !(cloud?.pages > 1);
    if (cloud?.pages > 1) {
      control("Page").textContent = (cloud.page+1) + " / " + cloud.pages;
      control("Newer").disabled = !!running || !cloud.page || !!cloud.pending.length;
      control("Older").disabled = !!running || cloud.page+1 >= cloud.pages || !!cloud.pending.length;
    }
    control("Summary").textContent = data.unavailable
      ? (english ? "Browser storage unavailable." : "Browser storage nahi mila.")
      : (data.enabled ? "" : "Paused · ") + examples + (examples === 1 ? " example · " : " examples · ") +
        topicCount + (english ? (topicCount === 1 ? " new topic" : " new topics") : (topicCount === 1 ? " naya topic" : " naye topics"));
    control("Info").textContent = english
      ? "Your topic model retrains after edits. New questions can go to the AI provider for a lesson and review. AI can make mistakes. Pause stops learning and matching here."
      : "Har badlaav par tumhara topic model retrain hota hai. Naye sawaal lesson aur review ke liye AI provider ko ja sakte hain. AI se galti ho sakti hai. Pause se yahan learning aur matching rukti hai.";
    refreshSync(data);
  }

  function bind() {
    control("Toggle").onchange = event => {
      const data = read();
      if (!write({...data, enabled:event.target.checked})) event.target.checked = data.enabled;
    };
    control("Undo").onclick = () => {
      const data = read();
      if (!data.previous) return;
      if (data.edit) {
        const {row,before} = data.edit;
        const undo = [{op:"remove",row}];
        if (before) undo.push({op:"put",row:before});
        write({...data, rows:data.previous, edit:null, previous:null},undo);
        return;
      }
      // Old browser profiles stored the previous example set without a diff.
      const old = new Map(data.previous.map(r => [r.ids.join(),r]));
      const changes = [];
      for (const row of data.rows) {
        const before = old.get(row.ids.join());
        if (before?.topic === row.topic && before.confirmed === row.confirmed) continue;
        changes.push({op:"remove",row});
        if (before) changes.push({op:"put",row:before});
      }
      write({...data, rows:data.previous, previous:null},changes);
    };
    control("Clear").onclick = () => {
      const data = read();
      if (!confirm(data.cloud ? (en() ? "Clear learning on all paired devices?" : "Saare linked devices ki learning clear karein?") :
        (en() ? "Clear Web Tutor learning in this browser?" : "Is browser ki learning clear karein?"))) return;
      write({enabled:data.enabled, rows:[], previous:null, cloud:data.cloud}, [{op:"clear"}]);
    };
    window.addEventListener("storage", event => {
      if (!event.key || event.key === key()) refresh();
    });
    bindSync();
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
    const lessons = new Map(read().rows.filter(r => r.lesson).map(r => [r.topic,r.lesson]));
    if (meta.lesson) lessons.set(meta.topic, meta.lesson);
    const titles = {...meta.titles};
    for (const [id,lesson] of lessons) titles[id] = lesson.title;
    for (const [topic,title] of Object.entries(titles).sort((a,b) => a[1].localeCompare(b[1]))) {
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
      const outcome = train(ids, pick.value, true, lessons.get(pick.value));
      if (outcome === "off") {
        status.textContent = "Auto-learning paused";
      } else if (outcome === "error") {
        status.textContent = english ? "Couldn't save." : "Save nahi hua.";
      } else {
        status.textContent = (english ? "Learned for next time · " : "Agli baar ke liye seekha · ") + pick.selectedOptions[0].text;
        save.disabled = true;
      }
    };
    status.textContent = meta.personal ? (english ? "Used saved learning" : "Saved learning use ki")
      : (english ? "Teach a topic" : "Topic sikhao");
    if (meta.can_learn && !meta.personal && Object.hasOwn(meta.titles, meta.topic) && (ids.length >= 2 || meta.lesson)) {
      const outcome = train(ids, meta.topic, false, meta.lesson);
      if (outcome === "saved") status.textContent = meta.lesson
        ? (english ? "New AI topic learned" : "Naya AI topic seekha")
        : (english ? "Learned in this browser" : "Is browser mein seekha");
      if (outcome === "error") status.textContent = english ? "Couldn't save." : "Save nahi hua.";
    }
    box.append(status, pick, save);
    row.querySelector(".meta-bar").before(box);
  }


  const panel = name => document.getElementById("sync" + name);
  let running = null;
  let lastPull = 0;
  let notice = "";

  function refreshSync(data) {
    const paired = !!data.cloud;
    const english = en();
    panel("Start").hidden = paired;
    panel("Linked").hidden = !paired;
    panel("State").textContent = running ? "Syncing…" : !paired ? "Off" : notice ? "Check sync"
      : data.cloud.pending.length ? "Pending" : "Synced";
    panel("Help").textContent = paired
      ? (english ? "On another device choose Connect and enter your code. Keep it private. Anyone with it can read and change your learning."
        : "Doosre device par code daal kar Connect karo. Code private rakho. Isse tumhari learning dekhi aur badli ja sakti hai.")
      : (english ? "Save examples and AI lessons to a private server profile. Start here or enter an existing code to merge this browser's learning."
        : "Examples aur AI lessons private server profile mein save honge. Yahan shuru karo ya purana code daal kar is browser ki learning jodo.");
    const unavailable = state.auth.tutor_sync === false;
    panel("Notice").textContent = notice || (unavailable ? (english ? "Server storage is not connected." : "Server storage connect nahi hai.") : "");
    for (const name of ["Create","Join","Now","Show","Leave"]) {
      panel(name).disabled = !!running || ((data.unavailable || unavailable) && name !== "Leave");
    }
  }

  function hideCode() {
    panel("Output").hidden = true;
    panel("Output").value = "";
    panel("Input").value = "";
    panel("Show").textContent = "Show code";
  }

  async function requestSync(body) {
    const res = await fetch("/api/tutor/sync", {
      method:"POST", credentials:"same-origin", cache:"no-store",
      headers:{"Content-Type":"application/json", "X-PCP-Tutor":"sync"},
      body: JSON.stringify(body), signal:AbortSignal.timeout(30000)
    });
    const data = await res.json();
    if (!res.ok) {
      const error = new Error(typeof data.detail === "string" ? data.detail : "Try sync again.");
      error.status = res.status;
      throw error;
    }
    return data;
  }

  async function exchange(action, query = [], page) {
    const originalKey = key();
    const initial = read();
    const code = action === "join" ? panel("Input").value.trim() : "";
    if (action === "join" && !/^[A-Za-z0-9_-]{32}$/.test(code)) {
      notice = en() ? "Enter the full 32-character code." : "Poora 32 character ka code daalo.";
      return;
    }
    const pairing = action === "create" || action === "join";
    if (!pairing && !initial.cloud) return;
    if (action === "leave" && !confirm(en() ? "Remove this device's copy? Keep your code to reconnect." :
        "Is device ki copy hataayein? Dobara connect karne ke liye code save kar lo.")) return;
    if (action === "leave" && initial.cloud.pending.length) {
      notice = "Sync pending changes before unlinking.";
      return;
    }
    const queue = pairing ? initial.rows.map(row => ({op:"put",row})) :
      action === "sync" ? initial.cloud.pending : [];
    // Split imports and offline backlogs across requests. A row has bounded fields.
    const changes = queue.slice(0, 400);
    const profile = initial.cloud?.profile || "";
    const result = await requestSync({action, code, profile, revision:initial.cloud?.revision || 0,
      changes, query, page:page ?? initial.cloud?.page ?? 0});
    if (key() !== originalKey) return;
    if (action === "code") {
      if (document.hidden || !panel("Panel").open || !document.getElementById("practice").open) return;
      panel("Output").value = result.code;
      panel("Output").hidden = false;
      panel("Show").textContent = "Hide code";
      panel("Output").select();
      return;
    }
    hideCode();
    if (action === "leave") {
      localStorage.removeItem(key());
      lastPull = 0;
      return;
    }
    const now = read();
    if (!validRows(result.rows) || !result.profile) throw new Error("Invalid sync response");
    if ((now.cloud?.profile || "") !== profile) return;
    // An answer may have arrived while the server was saving. Retain those later edits.
    if (!pairing && now.cloud.revision > result.revision) return;
    const pending = pairing ? queue.slice(changes.length) : now.cloud.pending.slice();
    if (pairing) {
      const before = new Map(initial.rows.map(r => [r.ids.join(),r]));
      for (const row of now.rows) {
        if (JSON.stringify(before.get(row.ids.join())) !== JSON.stringify(row)) pending.push({op:"put",row});
        before.delete(row.ids.join());
      }
      for (const row of before.values()) pending.push({op:"remove",row});
    } else if (JSON.stringify(pending.slice(0,changes.length)) === JSON.stringify(changes)) {
      pending.splice(0,changes.length);
    }
    const rows = result.rows;
    const same = rows.length === now.rows.length && rows.every((r,i) => {
      const other = now.rows[i];
      return r.ids.join() === other.ids.join() && r.topic === other.topic && r.confirmed === other.confirmed;
    });
    // Keep undo across a page boundary even if a correction displaced an older row.
    let edit = now.edit;
    const applied = !pairing && edit && changes.length === 1 && changes[0].op === "put" &&
      changes[0].row.ids.join() === edit.row.ids.join() && Object.hasOwn(result,"replaced");
    if (applied) edit.before = result.replaced;
    const undo = applied || (same && (!now.cloud || now.cloud.revision === result.revision)) || pending.length;
    if (!write({enabled:now.enabled, rows, previous:undo ? now.previous : null, edit:undo ? edit : null,
        cloud:{profile:result.profile, revision:result.revision, pending,
               page:result.page, pages:result.pages, training:result.training}})) {
      throw new Error("Not enough browser storage for this profile.");
    }
    lastPull = Date.now();
    if (pending.length) return exchange("sync",query);
    return result;
  }

  function startExchange(action, query, page) {
    if (running) return running;
    notice = "";
    running = exchange(action,query,page).catch(error => {
      if (error.status === 401 && read().cloud) {
        const now = read();
        delete now.cloud;
        write(now);
        notice = error.message;
      } else if (error.status === 409 && read().cloud?.pending.some(c => c.op === "clear")) {
        const now = read();
        const clear = now.cloud.pending.map(c => c.op).lastIndexOf("clear");
        now.cloud.pending.splice(0,clear+1);
        write(now);
        notice = "Another device updated this profile. Sync now, then confirm Clear again.";
      } else {
        notice = error.status || error.message.startsWith("Not enough") ? error.message :
          (en() ? "Sync failed. Check your connection and retry." : "Sync nahi hua. Connection check karke retry karo.");
      }
    }).finally(() => {
      running = null;
      refresh();
    });
    refresh();
    return running;
  }

  function sync(force = false) {
    if (running) return running;
    const data = read();
    if (!data.cloud || state.auth.tutor_sync === false || (!force && !data.cloud.pending.length && Date.now()-lastPull < 5000)) return;
    return startExchange("sync");
  }

  async function prepare(message) {
    const ids = vector(message);
    if (!ids.length || !read().enabled) return {};
    if (running) await running;
    const result = read().cloud && state.auth.tutor_sync !== false ? await startExchange("sync",ids) : null;
    const data = read();
    if (!data.enabled) return {};
    // The server scores the entire profile, even when only one page is cached.
    const hint = result ? result.prediction || (result.pages === 1 ? predict(message) : undefined)
      : localPrediction(message,ids,data);
    return {learn_topics:true, tutor_hint:hint};
  }

  function bindSync() {
    control("Newer").onclick = () => startExchange("sync",[],read().cloud.page - 1);
    control("Older").onclick = () => startExchange("sync",[],read().cloud.page + 1);
    panel("Create").onclick = () => startExchange("create");
    panel("Join").onclick = () => startExchange("join");
    panel("Input").onkeydown = event => {
      if (event.key === "Enter") { event.preventDefault(); panel("Join").click(); }
    };
    panel("Output").onkeydown = event => { if (event.key === "Enter") event.preventDefault(); };
    panel("Show").onclick = () => panel("Output").hidden ? startExchange("code") : hideCode();
    panel("Now").onclick = () => sync(true);
    panel("Leave").onclick = () => startExchange("leave");
    panel("Panel").ontoggle = () => { if (!panel("Panel").open) hideCode(); };
    document.getElementById("practice").addEventListener("close", hideCode);
    window.addEventListener("online", () => sync(true));
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) hideCode();
      else if (document.getElementById("practice").open) void sync();
    });
  }
  return {predict, attach, bind, refresh, sync, prepare};
})();
