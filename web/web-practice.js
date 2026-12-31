async function loadPracticeQuestions() {
  const response = await fetch("/static/web-practice.json");
  if (!response.ok) throw new Error("Question set unavailable");
  const questions = await response.json();
  if (!Array.isArray(questions) || questions.length !== 10) throw new Error("Unexpected practice set");
  return questions;
}

async function practiceBrowserChoices(questions) {
  const bank = questions || await loadPracticeQuestions();
  const results = webPracticeChecks(bank.map(item => item.sample));
  return results.map(([value], i) => {
    const choice = bank[i].options.indexOf(value);
    if (choice < 0 || choice > 2) throw new Error("Browser check failed. Reload Web Practice and try again.");
    return "ABC"[choice];
  }).join("");
}

(function initWebPractice() {
  const dialog = document.getElementById("practice");
  const part = (key) => document.getElementById("practice" + key);
  const lang = part("Lang");
  let bank = [];
  let round = [];
  let missed = [];
  let index = 0;
  let choice = null;
  let hinted = false;

  function start(questions) {
    round = questions;
    index = 0;
    missed = [];
    showQuestion();
  }

  function showQuestion() {
    choice = null;
    hinted = false;
    render();
    part("Question").focus();
  }

  function render() {
    const item = round[index];
    const english = lang.value === "en";
    const answered = choice !== null;
    const done = index + Number(answered);
    part("Progress").max = round.length;
    part("Progress").value = done;
    part("Count").textContent = `${done} / ${round.length}`;
    part("Options").replaceChildren();
    part("Hint").hidden = !item || answered || hinted;
    part("Solver").hidden = !item;
    part("Ask").hidden = !item || !answered;
    part("Next").hidden = !!item && !answered;
    part("Sample").hidden = !item;
    part("Feedback").textContent = "";
    if (!item) {
      const score = round.length - missed.length;
      part("Topic").textContent = english ? "Round complete" : "Round poora hua";
      part("Question").textContent = `${score} / ${round.length} correct`;
      part("Feedback").textContent = missed.length
        ? `Review · ${missed.map((q) => q.topic).join(", ")}`
        : (english ? "All correct. Nice work!" : "Saare jawaab sahi hain!");
      part("Next").textContent = missed.length ? "Retry missed" : "Start over";
      return;
    }
    const copy = item[lang.value];
    part("Topic").textContent = `${String(index + 1).padStart(2, "0")}  /  ${item.topic}`;
    part("Sample").textContent = item.sample;
    part("Question").textContent = copy.question;
    part("Next").textContent = index + 1 === round.length ? "See score" : "Next";
    item.options.forEach((option, i) => {
      const button = document.createElement("button");
      button.type = "button";
      const letter = document.createElement("span");
      letter.textContent = "ABC"[i];
      button.append(letter, document.createTextNode(option));
      button.disabled = answered;
      if (answered && i === item.correct) button.className = "correct";
      if (i === choice && i !== item.correct) button.className = "miss";
      button.addEventListener("click", () => {
        if (choice !== null) return;
        choice = i;
        if (i !== item.correct) missed.push(item);
        render();
        part("Next").focus();
      });
      part("Options").append(button);
    });
    if (answered) {
      const verdict = choice === item.correct
        ? (english ? "Correct!" : "Sahi jawaab!")
        : (english ? `Correct answer is ${"ABC"[item.correct]}.` : `Sahi jawaab ${"ABC"[item.correct]} hai.`);
      part("Feedback").textContent = `${verdict} ${copy.why}`;
    } else if (hinted) {
      part("Feedback").textContent = copy.hint;
    }
  }

  document.getElementById("openPractice").addEventListener("click", async () => {
    window.tutorLearning?.refresh();
    window.tutorLearning?.sync();
    dialog.showModal();
    if (bank.length) {
      render();
      return;
    }
    if (lang.disabled) return;
    lang.disabled = true;
    part("Hint").hidden = true;
    part("Sample").hidden = true;
    part("Question").textContent = "Loading practice…";
    try {
      bank = await loadPracticeQuestions();
      start(bank);
    } catch {
      bank = [];
      part("Question").textContent = "Practice couldn't load. Close and reopen to retry.";
    } finally {
      lang.disabled = false;
    }
  });
  part("Close").onclick = () => dialog.close();
  const conceptExample = ["Tutor · Layout", "Flexbox aur Grid mein farak kya hai?", "When should I choose Grid instead of Flexbox?"];
  const examples = [
    ["CSS Grid", "900px grid mein 3 equal columns aur 12px gap hai. Ek column kitna wide hai?",
      "A 900px grid has 3 equal columns and a 12px gap. How wide is each column?"],
    ["CSS box", "CSS width: 260px; padding: 14px; border: 2px. Total width kitni hai?",
      "CSS width: 260px; padding: 14px; border: 2px. What is the total width?"],
    ["CSS units", "Root font 16px hai. 1.75rem kitne pixels hain?", "Convert 1.75rem to pixels with a 16px root font."],
    ["Image", "1200x800 image ko 450px width pe resize kiya. Height?", "Resize a 1200x800 image to 450px wide. Height?"],
    ["Colors", "RGB(51, 102, 153) ka hex kya hai?", "What is RGB(51, 102, 153) in hex?"],
    ["HTTP", "HTTP status 404 ka matlab aur Response.ok?", "What does HTTP 404 mean and is Response.ok true?"],
    ["UTF-8", '"Hello 🌍" mein kitne UTF-8 bytes hain?', 'How many UTF-8 bytes are in "Hello 🌍"?'],
    ["JavaScript", '"A😊B" ki JS length kya hai?', 'What is the JavaScript length of "A😊B"?'],
    ["GET form", 'GET form mein q ki value "Tea + toast" hai. Query kya banegi?',
      'A GET form has q set to "Tea + toast". What is the query string?'],
    ["JSON", 'JSON [1, 2, [3, 4]] mein kitne top-level items hain?', 'Count the top-level JSON items in [1, 2, [3, 4]].'],
    ["Cache", 'GET mein If-None-Match "v5" aur ETag "v5" hain. Status kya hoga?',
      'What status does a GET with If-None-Match "v5" and ETag "v5" return?'],
    conceptExample,
    ["Tutor · HTML", "Image ka alt text kyun zaroori hai?", "Why should an image have alt text?"],
    ["Tutor · JS", "JavaScript mein let aur const ka farak samjhao.", "How are let and const different?"],
  ];
  function updateCustomLanguage() {
    const en = lang.value === "en";
    part("Own").textContent = en ? "My question" : "Apna question";
    part("Label").textContent = en ? "Ask a web question" : "Apna sawaal likho";
    part("Help").textContent = en ? "Ask Web Tutor about a concept or give values for a calculation. Leave out links, passwords and code." :
      "Web Tutor se concept samjho ya calculation ke liye values do. Links, passwords aur code mat daalo.";
    part("Input").placeholder = conceptExample[en ? 2 : 1];
    part("Methods").textContent = en ? "Lesson or calculation" : "Concept ya hisaab";
    part("Examples").replaceChildren(new Option(en ? "Try an example" : "Example chuno", ""),
      ...examples.map(([title], i) => new Option(title, String(i))));
  }
  function showCustom(custom) {
    part("Round").hidden = custom;
    part("Custom").hidden = !custom;
    part("Own").setAttribute("aria-pressed", String(custom));
    part("Set").setAttribute("aria-pressed", String(!custom));
    if (custom) part("Input").focus();
  }
  if (window.tutorLearning) window.tutorLearning.bind();
  else dialog.querySelector(".learning-controls").hidden = true;
  updateCustomLanguage();
  part("Own").onclick = () => showCustom(true);
  part("Set").onclick = () => showCustom(false);
  part("Examples").onchange = (event) => {
    const example = examples[event.target.value];
    if (!example) return;
    part("Input").value = example[lang.value === "en" ? 2 : 1];
    event.target.value = "";
    part("Input").focus();
  };
  part("Custom").onsubmit = (event) => {
    event.preventDefault();
    const question = part("Input").value.trim();
    if (!question) {
      part("FormStatus").textContent = lang.value === "en" ? "Enter a question first." : "Pehle sawaal likho.";
      return;
    }
    part("FormStatus").textContent = "";
    demonstrate(null, question);
  };
  async function demonstrate(selection, question = "") {
    if (state.streaming) {
      part(question ? "FormStatus" : "Feedback").textContent = "Wait for the current chat reply, then try again.";
      return;
    }
    const session = state.sessionId;
    const message = question ? `/web-basics ask ${question}` : `/web-basics solve ${selection}`;
    dialog.close();
    appendUserBubble(question || message);
    const pending = appendAssistantPending("balanced");
    pending.bubble.textContent = question
      ? (lang.value === "en" ? "Reading your question…" : "Sawaal padh raha hoon…")
      : (lang.value === "en" ? "Checking with Python and your browser…" : "Python aur tumhare browser mein check kar raha hoon…");
    state.streaming = true;
    updateCoreState();
    try {
      // Keep the existing draft, project and pending attachments out of this request.
      const response = await postJson("/api/chat", {
        message, session_id: session, preferred_language: lang.value,
        ...(question && window.tutorLearning ? await window.tutorLearning.prepare(message) : {}),
        practice_choices: question || state.auth.local_practice ? undefined : await practiceBrowserChoices(bank),
        mode: "balanced", multi_agent: false, verify: false,
      });
      if (response.status === 429) {
        pending.bubble.textContent = lang.value === "en" ? "Chat limit reached. Try again later."
          : "Chat limit poori ho gayi. Kuch der baad phir try karo.";
        return;
      }
      if (!response.ok) throw new Error("Practice unavailable");
      const result = await response.json();
      if (session !== state.sessionId) return;
      pending.row.remove();
      appendAssistantResponse(result, message);
      el("chatFeed").lastElementChild.scrollIntoView({ block: "start" });
    } catch {
      pending.bubble.textContent = "Web Practice couldn't finish. Please try again.";
    } finally {
      state.streaming = false;
      updateCoreState();
    }
  }
  part("Solve").onclick = () => demonstrate(bank.indexOf(round[index]) + 1);
  part("All").onclick = () => demonstrate("all");
  lang.onchange = () => {
    window.tutorLearning?.refresh();
    updateCustomLanguage();
    if (bank.length) render();
  };
  part("Hint").onclick = () => {
    hinted = true;
    render();
    part("Options").firstElementChild.focus();
  };
  part("Next").onclick = () => {
    if (index === round.length) {
      start(missed.length ? missed : bank);
    } else {
      index += 1;
      showQuestion();
    }
  };
  part("Ask").onclick = () => {
    const input = document.getElementById("promptInput");
    if (input.value.trim()) {
      part("Feedback").textContent = "Your draft is still in chat. Clear or send it before adding a practice question.";
      return;
    }
    const item = round[index];
    const intro = lang.value === "en" ? "Explain in English" : "Hinglish mein samjhao";
    input.value = `/web-basics ${intro}. ${item[lang.value].question}\n${item.sample}\n` +
      `My answer was ${item.options[choice]}. The expected answer is ${item.options[item.correct]}.`;
    dialog.close();
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.focus();
  };
})();
