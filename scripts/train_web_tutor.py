"""Rebuild the offline topic model from the checked-in bilingual examples."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import random
import re

from pcp.tutor.model import MODEL_NAME, ROOT, classify, features, probabilities, rank

DATA = Path(__file__).resolve().parents[1] / "training/web_tutor"
SEED = 147
EPOCHS = 24


def read_split(name, seen):
    groups = json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
    rows = []
    for label, questions in groups.items():
        if not isinstance(questions, list) or not questions:
            raise ValueError(f"Missing questions for {label}")
        for question in questions:
            key = " ".join(re.findall(r"\w+", question.casefold()))
            if not key or key in seen:
                raise ValueError(f"Empty or duplicate question in {name}: {question}")
            seen.add(key)
            rows.append((label, question))
    return rows


def fit(train):
    """Train multinomial logistic regression from zeros with shuffled SGD."""
    labels = sorted({label for label, _ in train})
    examples = [(labels.index(topic), features(text)) for topic, text in train]
    count = len(labels)
    weights = {key: [0.0] * count for _, vector in examples for key in vector}
    rng = random.Random(SEED)
    for epoch in range(EPOCHS):
        rng.shuffle(examples)
        rate = 1.5 / (1 + epoch * 0.09)
        for target, vector in examples:
            gradient = probabilities(weights, vector, count)
            gradient[target] -= 1
            for key, value in vector.items():
                row = weights[key]
                step = rate * value
                for i in range(count):
                    row[i] -= step * gradient[i]
        if epoch in (0, EPOCHS - 1):
            loss = -sum(math.log(probabilities(weights, x, count)[y]) for y, x in examples) / len(examples)
            print(f"Epoch {epoch + 1:2d}   train cross-entropy {loss:.4f}")
    return {"version": MODEL_NAME, "labels": labels, "weights": {
        key: [round(w, 4) or 0 for w in row] for key, row in sorted(weights.items())
    }}


def calibrate(model, validation):
    """Prefer abstention over an incorrect lesson. Never tune on the test set."""
    rankings = [(actual, *rank(model, text)) for actual, text in validation]

    def utility(score_floor, margin_floor):
        value = 0
        for actual, topic, score, margin in rankings:
            if topic != "other" and score >= score_floor and margin >= margin_floor:
                value += 1 if actual == topic else -5
        return value

    # Resolve ties in favor of the more conservative score cutoff.
    _, model["min_score"], model["min_margin"] = max(
        (utility(s, m), s, m)
        for s in (0.16, 0.20, 0.24, 0.28, 0.32, 0.36, 0.40)
        for m in (0.05, 0.10, 0.15, 0.20)
    )


def evaluate(model, rows, verbose=False):
    relevant = matched = correct = rejected = 0
    for actual, text in rows:
        predicted = classify(model, text)
        relevant += actual != "other"
        matched += predicted != "other"
        correct += predicted == actual and actual != "other"
        rejected += predicted == actual == "other"
        if verbose and predicted != actual:
            print(f"{actual} -> {predicted}   {text}")
    return {
        "total": len(rows), "in_scope": relevant, "correct_topic": correct,
        "lessons_shown": matched, "wrong_lesson": matched - correct,
        "out_of_scope": len(rows) - relevant, "correctly_declined": rejected,
        "overall_accuracy": round((correct + rejected) / len(rows), 4),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Rebuild and compare without overwriting files")
    parser.add_argument("--validation-only", action="store_true", help="Do not inspect test data or save weights")
    parser.add_argument("--verbose", action="store_true", help="Print mistakes by split")
    args = parser.parse_args()
    seen = set()
    train = read_split("train", seen)
    val = read_split("validation", seen)
    model = fit(train)
    if set(model["labels"]) != {label for label, _ in val}:
        raise ValueError("Validation topics must match training topics")
    calibrate(model, val)
    report = {
        "model": MODEL_NAME, "seed": SEED, "epochs": EPOCHS, "training_questions": len(train),
        "topics": len(model["labels"]) - 1, "features": len(model["weights"]),
        "min_score": model["min_score"], "min_margin": model["min_margin"],
        "validation": evaluate(model, val, args.verbose),
    }
    if args.validation_only:
        print(json.dumps(report, indent=2))
        return
    lessons = json.loads((ROOT / "lessons.json").read_text(encoding="utf-8"))
    if set(lessons) | {"other"} != set(model["labels"]) or "other" in lessons:
        raise ValueError("Every taught topic needs a corresponding lesson")
    test = read_split("test", seen)
    if {label for label, _ in test} != set(model["labels"]):
        raise ValueError("Test topics must match training topics")
    report["test"] = evaluate(model, test, args.verbose)
    print(json.dumps(report, indent=2))
    for path, data in ((ROOT / "weights.json", model), (DATA / "report.json", report)):
        if args.check:
            if json.loads(path.read_text(encoding="utf-8")) != data:
                raise SystemExit(f"Rebuild differs from {path.name}")
        else:
            path.write_text(json.dumps(data, indent=2 if data is report else None,
                                       separators=None if data is report else (",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
