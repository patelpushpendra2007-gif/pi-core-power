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
  async function demonstrate(selection) {
    if (state.streaming) {
      part("Feedback").textContent = "Wait for the current chat reply, then try again.";
      return;
    }
    const session = state.sessionId;
    const message = `/web-basics solve ${selection}`;
    dialog.close();
    appendUserBubble(message);
    const pending = appendAssistantPending("balanced");
    pending.bubble.textContent = "Checking the examples in the browser and Python…";
    state.streaming = true;
    updateCoreState();
    try {
      // Keep the existing draft, project and pending attachments out of this request.
      const response = await postJson("/api/chat", {
        message, session_id: session, preferred_language: lang.value,
        practice_choices: state.auth.local_practice ? undefined : await practiceBrowserChoices(bank),
        mode: "balanced", multi_agent: false, verify: false,
      });
      if (!response.ok) throw new Error("Practice unavailable");
      const result = await response.json();
      if (session !== state.sessionId) return;
      pending.row.remove();
      appendAssistantResponse(result);
      el("chatFeed").lastElementChild.scrollIntoView({ block: "start" });
    } catch {
      pending.bubble.textContent = "Could not finish both checks. Reload Web Practice and try again.";
    } finally {
      state.streaming = false;
      updateCoreState();
    }
  }
  part("Solve").onclick = () => demonstrate(bank.indexOf(round[index]) + 1);
  part("All").onclick = () => demonstrate("all");
  lang.onchange = () => {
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
