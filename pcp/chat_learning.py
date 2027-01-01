"""Online, per-profile chat preferences. Model inputs and outputs are closed vocabularies."""

from __future__ import annotations

import asyncio
import math
import re
from copy import deepcopy

from pcp import base_lm, factual, local_reasoning
from pcp.core.language import SUPPORTED_LANGUAGES
from pcp.tutor.storage import Collision, encode

# Each head learns a distribution over presentation choices. Only these constants
# can reach synthesis. A message, answer, tool result or filename is never a feature.
HEADS = {
    "length": ("short", "balanced", "detailed"),
    "format": ("bullets", "steps", "table", "prose"),
    "level": ("simple", "technical"),
    "example": ("example", "no_example"),
    "tone": ("formal", "friendly"),
    "language": tuple(SUPPORTED_LANGUAGES),
}
COPY = {
    "short": ("Concise", "Keep the answer brief and lead with the result."),
    "balanced": ("Balanced", ""),
    "detailed": ("Detailed", "Give a fuller explanation when it helps."),
    "bullets": ("Bullets", "Use a compact list of bullet points when appropriate."),
    "steps": ("Steps", "Organize explanations as numbered steps when useful."),
    "table": ("Tables", "Prefer a table for comparable information."),
    "prose": ("Paragraphs", "Prefer short paragraphs to lists."),
    "simple": ("Simple language", "Use accessible language and define unfamiliar terms."),
    "technical": ("Technical language", "Use precise terminology and assume familiarity with the basics."),
    "example": ("Examples", "Include a small concrete example when relevant."),
    "no_example": ("Fewer examples", "Skip optional examples."),
    "formal": ("Formal", "Use professional, formal language."),
    "friendly": ("Conversational", "Use a friendly conversational tone."),
}
# A stronger explicit selection or correction can replace a prior preference.
CUES = {
    "length": [
        ("detailed", r"\b(in detail|detailed|more detail|long answer|elaborate|detail (se|me|mein)|vistaar se)\b|विस्तार से"),
        ("short", r"\b(short(er)?|brief(ly)?|concise|summari[sz]e|tl;?dr|one line|just the answer|kam shabdo\w*|chh?ota)\b|संक्षेप"),
    ],
    "format": [
        ("prose", r"\b(no (bullets|lists)|in paragraphs?|paragraph form)\b"),
        ("table", r"\b(in a table|as a table|table (format|me|mein)|tabular)\b|तालिका"),
        ("steps", r"\b(step[- ]by[- ]step|numbered steps|steps (me|mein)|ek ek karke)\b"),
        ("bullets", r"\b(bullet(s| points?)?|points (me|mein))\b|बिंदुओं"),
    ],
    "level": [
        ("simple", r"\b(simple (language|terms|words|bhasha|shabdo\w*)|beginner\w*|eli5|aasaan|asan bhasha)\b|सरल भाषा"),
        ("technical", r"\b(advanced level|technical terms|expert level|assume i know)\b"),
    ],
    "example": [
        ("no_example", r"\b(no examples?|without (an? )?examples?|example mat)\b"),
        ("example", r"\b(examples?|misaal|udaharan)\b|उदाहरण"),
    ],
    "tone": [
        ("formal", r"\b(formal(ly)?|professional tone)\b"),
        ("friendly", r"\b(friendly|casual(ly)?|conversational)\b"),
    ],
}
TASKS = {
    "compare": r"\b(compare|versus|vs|difference|farak|antar)\b",
    "write": r"\b(write|draft|compose|likh\w*|rewrite)\b",
    "study": r"\b(teach|explain|learn|samjha\w*|seekh\w*|describe)\b",
    "plan": r"\b(plan|schedule|roadmap|itinerary)\b",
    "translate": r"\b(translate|translation|anuvad)\b",
}
STYLES = {"concise": "short", "explanatory": "detailed", "formal": "formal", "hinglish_peer": "friendly"}
FOLLOWUP = re.compile(r"(?:continue|go on|more|next|ok(?:ay)?|yes|try|again|and then|proceed)[.?! ]*", re.I)


def blank(generation=0):
    return {"generation": generation, "turns": 0, "feedback": 0, "weights": {}, "last": []}


def signals(text, intent, language, style):
    sample = text.casefold()[:4000]
    task = next((name for name, pattern in TASKS.items() if re.search(pattern, sample)), "general")
    # No words, hashed words, or arbitrary language strings in the training profile.
    lang = language if language in {"en", "hi", "hinglish"} else "other"
    inputs = ["all", "intent/" + intent.value, "lang/" + lang, "task/" + task]
    targets = {}
    for axis, options in CUES.items():
        for label, pattern in options:
            if re.search(pattern, sample):
                targets[axis] = label
                break
    if language in SUPPORTED_LANGUAGES and not FOLLOWUP.fullmatch(sample) and re.search(r"[^\W\d_]", sample):
        targets["language"] = language
    if style in STYLES:
        targets["length" if style in ("concise", "explanatory") else "tone"] = STYLES[style]
    return inputs, targets


def probabilities(model, features, axis):
    weights = model["weights"].get(axis, {})
    scores = {label: sum(weights.get(x, {}).get(label, 0) for x in features) for label in HEADS[axis]}
    peak = max(scores.values())
    masses = {label: math.exp(v-peak) for label, v in scores.items()}
    total = sum(masses.values())
    return {label: v/total for label, v in masses.items()}


def train(model, features, targets, *, feedback=False):
    """One online softmax cross-entropy step. Ignore assistant output as a label."""
    explicit = dict(targets)
    if not feedback and "length" not in targets:
        # Ordinary turns provide only weak evidence for a neutral default.
        targets = {**targets, "length": "balanced"}
    for axis, target in targets.items():
        # The detected language is a label, never its own predictor.
        predictors = ["all"] if axis == "language" else features
        probs = probabilities(model, predictors, axis)
        rate = 1.6 if feedback else (0.95 if axis in explicit else 0.025)
        if axis == "language":
            rate = 2.5
        matrix = model["weights"].setdefault(axis, {})
        for feature in predictors:
            column = matrix.setdefault(feature, {})
            for label, probability in probs.items():
                delta = rate * ((label == target) - probability)
                column[label] = round(0.997 * column.get(label, 0) + delta, 7)
    model["feedback" if feedback else "turns"] += 1
    model["last"] = features


def choices(model, features):
    selected = {}
    if features:
        for axis in model["weights"]:
            if axis == "language":
                continue
            p = probabilities(model, features, axis)
            top = max(p, key=p.get)
            if p[top] >= 0.68 and COPY[top][1]:
                selected[axis] = top
    return selected


def familiar_language(model):
    if "language" not in model["weights"]:
        return None
    p = probabilities(model, ["all"], "language")
    top = max(p, key=p.get)
    return top if p[top] >= 0.68 else None


def stats(model, revision):
    language = familiar_language(model)
    return {
        "revision": revision, "turns": model["turns"], "feedback": model["feedback"],
        "parameters": sum(len(column) for matrix in model["weights"].values() for column in matrix.values()),
        "preferences": [COPY[label][0] for label in choices(model, model["last"]).values()],
        "followup_language": SUPPORTED_LANGUAGES[language].name if language else None,
        "knowledge": factual.summary(model.get("knowledge", {})),
        "base": base_lm.status(model.get("base", {})),
    }


class ChatLearner:
    """Request-local inference. Only completed, eligible turns may commit a step."""

    def __init__(self, store, profile):
        self.store = store
        self.profile = profile
        self.model = None
        self.revision = 0
        self.applied = []
        self.language = None
        self.features = []
        self.targets = {}
        self.learn_facts = False
        self.learn_base = False
        self.base_only = False
        self.example = None
        self.local_kind = ""
        self.lesson = None
        self.additions = []

    async def load(self):
        async with asyncio.timeout(6):
            self.revision, data = await self.store.read(self.profile)
        self.model = data if self.revision else blank()
        return stats(self.model, self.revision)

    async def lookup(self, text):
        if not self.learn_facts or not factual.eligible(text) or not factual.is_question(text):
            return None
        try:
            await self.load()
            card = await asyncio.to_thread(factual.recall, self.model.get("knowledge", {}), text)
            if card:
                return card, {**stats(self.model, self.revision), "fact_used": card["source"], "applied": []}
        except Exception:
            return None

    async def compose(self, text):
        if not self.learn_base:
            return ""
        safe = base_lm.eligible(text)
        solved = local_reasoning.solve(text)
        if solved:
            self.local_kind = "solver"
            if safe and base_lm.eligible(solved):
                self.lesson = (text, solved)
            return solved
        if not safe:
            return ""
        try:
            if self.model is None:
                await self.load()
            if self.base_only:
                comparison = await asyncio.to_thread(local_reasoning.compare, text, self.model.get("base", {}))
                if comparison:
                    self.local_kind = "comparison"
                    return comparison
                lesson = local_reasoning.lesson(text)
                if lesson and all(base_lm.eligible(field) for field in lesson):
                    existing = base_lm.protected(self.model.get("base", {}), lesson[0])
                    if existing and existing != lesson[1]:
                        self.local_kind = "conflict"
                        return "A different answer is already protected. I kept the earlier lesson."
                    self.lesson = lesson
                    self.local_kind = "lesson"
                    return "Learning this answer for **" + lesson[0] + "**."
            if base_lm.protected(self.model.get("base", {}), text):
                self.local_kind = "retained"
            return await asyncio.to_thread(base_lm.reply, self.model.get("base", {}), text,
                                           standalone=self.base_only)
        except Exception:
            return ""

    async def prompt_step(self, text):
        """Use independent local solutions or user lessons. Never self-distil guesses."""
        if not self.learn_base or not base_lm.eligible(text) or self.local_kind == "conflict":
            return {}
        self.example = self.lesson or (text, "")
        try:
            async with asyncio.timeout(15):
                result = await self.commit("base")
                if self.lesson:
                    result["protected"] = base_lm.protected(self.model.get("base", {}), self.lesson[0]) == self.lesson[1]
                return {**result, "updated": True}
        except Exception:
            return {"updated": False}

    async def guide(self, text, intent, language, style, *, allow_language=False):
        try:
            if self.model is None:
                await self.load()
        except Exception:
            return ""
        if allow_language and FOLLOWUP.fullmatch(text) and style == "normal":
            learned = familiar_language(self.model)
            if learned and learned != language:
                self.language = learned
        self.features, self.targets = signals(text, intent, self.language or language, style)
        prior = choices(self.model, self.features)
        self.applied = [value for axis, value in prior.items() if axis not in self.targets]
        if not self.applied or style != "normal":
            self.applied = []
            return ""
        return ("Optional presentation preferences for the final reply only. The current request, language, "
                "safety and accuracy always take priority. " + " ".join(COPY[label][1] for label in self.applied))

    async def commit(self, action="turn", label=None, expected=None, *, fact_id=None, value=None):
        """Merge concurrent turns against the latest weights. A reset fences out stale turns."""
        if self.model is None:
            await self.load()
        generation = self.model["generation"]
        for _ in range(4):
            if self.model["generation"] != generation or (expected is not None and self.revision != expected):
                raise Collision
            new = deepcopy(self.model)
            trained = False
            if action == "reset":
                new = blank(generation + 1)
            elif action == "reset_base":
                new.pop("base", None)
                new["generation"] += 1
            elif action in {"forget", "correct"}:
                change = {"remove": fact_id} if action == "forget" else {"edit": (fact_id, value)}
                new["knowledge"] = await asyncio.to_thread(factual.update, new.get("knowledge", {}), **change)
                # Reset shared training. Decoders unrelated to this fact survive.
                new["base"] = base_lm.without_fact(new.get("base", {}), fact_id)
                new["generation"] += 1
            elif action == "feedback":
                if not new["last"]:
                    raise ValueError("No chat to rate yet.")
                axis = next(key for key, options in HEADS.items() if label in options)
                train(new, new["last"], {axis: label}, feedback=True)
            elif action == "turn":
                train(new, self.features, self.targets)
                if self.additions:
                    new["knowledge"] = await asyncio.to_thread(
                        factual.update, new.get("knowledge", {}), self.additions)
            if self.example and action in {"turn", "base"}:
                old = new.get("base", {})
                try:
                    linked = [row["id"] for row in self.additions]
                    next_base = await asyncio.to_thread(base_lm.learn, old, *self.example, fact_ids=linked)
                    trained = next_base is not old
                    if trained:
                        new["base"] = next_base
                except Exception:
                    # A failed optimizer must not drop an otherwise valid chat/fact.
                    trained = False
                if action == "base" and not trained:
                    return {**stats(self.model, self.revision), "base_trained": False}
            try:
                await self.store.write(self.profile, self.revision, await asyncio.to_thread(encode, new))
            except Collision:
                await self.load()
                continue
            self.model = new
            self.revision += 1
            result = stats(new, self.revision)
            if self.learn_base and action in {"turn", "base"}:
                result["base_trained"] = trained
            return result
        raise Collision

    async def finish(self, *, text="", answer="", sources=(), brain=None, allow_base=True):
        result = {"updated": False, "applied": [COPY[v][0] for v in self.applied]}
        if self.language:
            result["applied"].append(SUPPORTED_LANGUAGES[self.language].name)
        if self.model is None or not self.features:
            return result
        try:
            if self.learn_base and allow_base and base_lm.eligible(text) and base_lm.eligible(answer):
                self.example = (text, answer)
            if self.learn_facts and text and brain:
                self.additions = await factual.extract(text, answer, sources, brain)
            before = factual.summary(self.model.get("knowledge", {}))
            async with asyncio.timeout(15):
                result.update(await self.commit())
                result["updated"] = True
                result["fact_trained"] = bool(self.additions and result["knowledge"]["version"] > before["version"])
        except Exception:
            # Training outages must never fail or replace a successful answer.
            pass
        return result
