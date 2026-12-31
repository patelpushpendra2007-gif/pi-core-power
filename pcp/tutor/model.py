"""Inference for the Web Practice topic classifier. All weights are plain JSON."""

from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from pathlib import Path

MODEL_NAME = "PCP Web Tutor v1"
ROOT = Path(__file__).parent
SKIP = frozenset("""
a an the what how why do does is are of and be at when to for in on can with by i should it
my or this that me you explain example between difference use which about html css javascript js
kya hai hain ke ko ka ki kab karu kaise kyu kyun kare mein aur ya samjhao batao se
ek bhi karke kar kis mujhe liye par kaam hota hoti hote nahi ye
""".split())


def features(text: str) -> dict[str, float]:
    """Unit-length vector of words, short phrases and character n-grams."""
    words = [t for t in re.findall("[a-z]+", text.lower()) if t not in SKIP]
    vector = {}
    for word in words:
        vector[word] = 1.6
        if len(word) >= 4:
            padded = "^" + word + "$"
            for i in range(len(padded) - 2):
                vector["~" + padded[i:i+3]] = 0.55
    for left, right in zip(words, words[1:]):
        vector[left + " " + right] = 0.8
    norm = math.sqrt(sum(x * x for x in vector.values())) or 1.0
    return {key: value / norm for key, value in vector.items()}


def probabilities(weights, vector, count):
    scores = [0.0] * count
    for key, x in vector.items():
        row = weights.get(key)
        if row is not None:
            for i, weight in enumerate(row):
                scores[i] += weight * x
    peak = max(scores)
    exp = [math.exp(value - peak) for value in scores]
    total = sum(exp)
    return [value / total for value in exp]


def rank(model, text):
    labels = model["labels"]
    scores = probabilities(model["weights"], features(text), len(labels))
    best, runner_up = sorted(range(len(scores)), key=scores.__getitem__, reverse=True)[:2]
    return labels[best], scores[best], scores[best] - scores[runner_up]


def _decision(model, text):
    topic, score, margin = rank(model, text)
    if score < model["min_score"] or margin < model["min_margin"]:
        topic = "other"
    return topic, score


def classify(model, text):
    return _decision(model, text)[0]


@lru_cache(maxsize=1)
def load_tutor():
    model = json.loads((ROOT / "weights.json").read_text(encoding="utf-8"))
    lessons = json.loads((ROOT / "lessons.json").read_text(encoding="utf-8"))
    if (model["version"] != MODEL_NAME or set(model["labels"]) != set(lessons) | {"other"}
            or any(len(row) != len(model["labels"]) for row in model["weights"].values())):
        raise ValueError("Incompatible topic model and lesson set")
    return model, lessons


@lru_cache(maxsize=1)
def _lesson_terms():
    """Index only the published explanations, independently of the classifier."""
    _, lessons = load_tutor()
    index = {}
    for key, lesson in lessons.items():
        text = " ".join([lesson["title"], *lesson["en"], *lesson["hinglish"]])
        index[key] = set(re.findall("[a-z]+", text.lower())) - SKIP
    return index


def _corroborated(question, topic):
    # Only learn a prediction when two or more meaningful words also point
    # to a unique lesson in the separate, hand-written reference material.
    words = set(re.findall("[a-z]+", question.lower())) - SKIP
    if not 2 <= len(words) <= 24:
        return False
    index = _lesson_terms()
    hits = {key: len(words & terms) for key, terms in index.items()}
    return hits[topic] >= 2 and all(n < hits[topic] for key, n in hits.items() if key != topic)


def match_lesson(question, lang, hint=None):
    """Return the lesson and learning signals. A hint can only choose a published lesson."""
    if not 1 <= len(question) <= 500 or re.search(r"""[\d<>{}\[\]"“”%#=/\\]|'[^'\n]*'|www\.|://""", question):
        return None, None
    try:
        model, lessons = load_tutor()
    except (OSError, ValueError, TypeError, KeyError):
        return None, None
    topic, score = _decision(model, question)
    # Each hint applies only to this request. No client data enters shared weights.
    personal = False
    if hint and hint.topic in model["labels"]:
        if hint.confirmed or (hint.topic in lessons and topic in ("other", hint.topic)):
            topic = hint.topic
            personal = True
    feedback = {
        "topic": topic, "personal": personal,
        "titles": {key: entry["title"] for key, entry in lessons.items()},
        "can_learn": not personal and topic != "other" and score >= 0.90 and _corroborated(question, topic),
    }
    if topic == "other":
        return None, feedback
    lesson = lessons[topic]
    explanation, example = lesson["en" if lang == "en" else "hinglish"]
    label = "Example" if lang == "en" else "Misaal"
    return f"### {lesson['title']}\n\n{explanation}\n\n**{label}**\n\n{example}", feedback


def lesson_for(question: str, lang: str) -> str | None:
    """Match a concept question to a written lesson, without tools or generation."""
    return match_lesson(question, lang)[0]
