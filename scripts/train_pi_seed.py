"""Rebuild Pi Seed v2 from original educational material without chat data."""
import os
import sys
from pathlib import Path

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from pcp import base_lm as lm

# Hand-written training material. No provider output, external dataset or user transcript.
def dataset():
    yield from lm.dialogues()


def train():
    rng = np.random.default_rng(72)
    pairs = list(dataset())
    data = [lm.examples(q, a) for q, a in pairs]
    x, y, mask = [np.concatenate([row[i] for row in data]) for i in range(3)]
    conditions = np.stack([d[3] for d in data])
    prompts = np.repeat(np.arange(len(data)), [len(d[0]) for d in data])
    weights = np.where(mask, 1., .1).astype(np.float32)
    print(len(pairs), "dialogues", len(y), "tokens", lm.PARAMETERS, "parameters")
    w = lm.initialize()
    state = {}
    for step in range(1, 6001):
        ids = rng.integers(len(y), size=192)
        cond = conditions[prompts[ids]] * mask[ids, None]
        loss, grads = lm.gradient(w, x[ids], y[ids], cond, weights[ids])
        lm.adam(w, grads, state, step, .0025 if step < 4100 else .0008)
        if step % 600 == 0:
            print(step, "loss", round(loss, 4), lm.generate(w, "hello"))
    scores = [(a, lm.generate(w, q)) for q, a in pairs]
    success = sum(answer == result[0] for answer, result in scores)
    print(success, "of", len(scores), "training prompts reproduced")
    if success < .97 * len(scores):
        raise RuntimeError("Seed checkpoint did not converge")
    np.savez_compressed(lm.CHECKPOINT, **w)


if __name__ == "__main__":
    train()
