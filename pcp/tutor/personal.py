"""Private Web Tutor classifier, trained from word IDs and topic labels only."""

from __future__ import annotations

import math
from collections import defaultdict

FORMAT = "word-logit-v1"


def fit(rows):
    """Fit one-vs-rest logistic weights per word by batch gradient descent.

    Aggregating the labels for each feature first avoids a dense vocabulary x
    classes matrix. Absent labels have no support. Their scores stay at zero.
    Refit deterministically so removing or correcting a row retracts its influence.
    """
    counts = defaultdict(lambda: defaultdict(int))
    for row in rows:
        for word in row["ids"]:
            counts[str(word)][row["topic"]] += 3 if row["confirmed"] else 1
    weights = {}
    for word, labels in counts.items():
        total = sum(labels.values())
        column = {}
        for topic, positives in labels.items():
            # Logistic cross-entropy with an L2 penalty. A fixed step of 2
            # is below 1 / (max logistic curvature + regularization).
            w = 0.0
            target = positives / total
            for _ in range(12):
                w += 2 * (target - 1 / (1 + math.exp(-w)) - 0.04 * w / total)
            column[topic] = round(w, 6)
        weights[word] = column
    return {
        "format": FORMAT,
        "weights": weights,
        "examples": len(rows),
        "parameters": sum(map(len, weights.values())),
        "new_topics": len({row["topic"] for row in rows if row.get("lesson")}),
    }


def predict(rows, model, ids):
    """Prefer the exact label. Otherwise require two supporting words and a margin."""
    if not ids or not rows:
        return None
    for row in reversed(rows):
        if row["ids"] == ids:
            return hint(row, row["confirmed"], "exact")
    scores = defaultdict(float)
    hits = defaultdict(int)
    for word in ids:
        for topic, weight in model["weights"].get(str(word), {}).items():
            scores[topic] += weight / len(ids)
            if weight > 0:
                hits[topic] += 1
    if not scores:
        return None
    best = max(scores, key=scores.get)
    runner = max((v for k, v in scores.items() if k != best), default=0)
    if (hits[best] < 2 or hits[best] * 3 < len(ids) * 2 or scores[best] < 1.1
            or scores[best] - runner < 0.35 or best == "other"):
        return None
    for row in reversed(rows):
        if row["topic"] == best:
            return hint(row, False, "weights")
    return None


def hint(row, confirmed, source):
    result = {"topic": row["topic"], "confirmed": confirmed, "source": source}
    if row.get("lesson"):
        result["lesson"] = row["lesson"]
    return result
