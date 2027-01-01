"""A conditional neural character model trained on one private block of facts.

Each example predicts the next character from question terms, position and the
previous character. Decoding has no access to the reference answers. The caller
checks the entire decoded string against its source before displaying it.
"""
from __future__ import annotations

import base64
from collections.abc import Sequence

import numpy as np

HIDDEN = 40
VALUE_LENGTH = 96
BLOCK = 8
EOS = ""


def _features(key, position, previous):
    return [*("q:" + term for term in key.split()), "p:" + str(position), "c:" + previous]


def _pack(matrix):
    return base64.b64encode(matrix.astype("<f4").tobytes()).decode("ascii")


def _unpack(data, shape):
    return np.frombuffer(base64.b64decode(data), dtype="<f4").reshape(shape)


def generate(net, key):
    """Autoregressive inference from learned embeddings and output weights."""
    chars, tokens = net["chars"], net["tokens"]
    embedding = _unpack(net["embedding"], (len(tokens), HIDDEN))
    output = _unpack(net["output"], (HIDDEN, len(chars)))
    answer = ""
    for step in range(VALUE_LENGTH + 1):
        names = _features(key, step, answer[-1:])
        if any(name not in tokens for name in names):
            return None
        context = embedding[[tokens[name] for name in names]].sum(axis=0)
        logits = np.tanh(context) @ output
        winner = int(logits.argmax())
        if np.exp(logits - logits[winner]).sum() > 1.45:
            return None
        char = chars[winner]
        if char == EOS:
            return answer
        answer += char
    return None


def fit(pairs: Sequence[tuple[str, str]]):
    """Teacher-forced cross entropy and Adam. Reject a fit that fails free decoding."""
    if not pairs or len(pairs) > BLOCK:
        raise ValueError("Invalid training block")
    chars = [EOS] + sorted(set("".join(value for _, value in pairs)))
    vocab = {char: i for i, char in enumerate(chars)}
    tokens, contexts, targets = {}, [], []
    for key, value in pairs:
        for i, char in enumerate([*value, EOS]):
            features = _features(key, i, value[i-1] if i else EOS)
            contexts.append([tokens.setdefault(f, len(tokens)) for f in features])
            targets.append(vocab[char])
    # Row indices of the active context embeddings. Sparse addition also
    # avoids a dense samples x vocabulary matrix for longer Unicode answers.
    positions = np.repeat(np.arange(len(contexts)), [len(ids) for ids in contexts])
    columns = np.array([i for ids in contexts for i in ids])
    labels = np.array(targets)
    rows = np.arange(len(targets))
    rng = np.random.default_rng(2027)
    params = [rng.normal(0, .09, shape).astype(np.float32)
              for shape in [(len(tokens), HIDDEN), (HIDDEN, len(chars))]]
    m, v = [[np.zeros_like(p) for p in params] for _ in range(2)]
    for step in range(1, 121):
        hidden = np.zeros((len(targets), HIDDEN), dtype=np.float32)
        np.add.at(hidden, positions, params[0][columns])
        np.tanh(hidden, out=hidden)
        logits = np.einsum("nh,hc->nc", hidden, params[1])
        probs = np.exp(logits - logits.max(axis=1, keepdims=True))
        probs /= probs.sum(axis=1, keepdims=True)
        if probs[rows, labels].min() > .80:
            break
        probs[rows, labels] -= 1
        probs /= len(targets)
        d_out = np.einsum("nh,nc->hc", hidden, probs)
        d_hidden = np.einsum("nc,hc->nh", probs, params[1]) * (1 - hidden**2)
        d_in = np.zeros_like(params[0])
        np.add.at(d_in, columns, d_hidden[positions])
        for i, grad in enumerate((d_in, d_out)):
            m[i] = .9 * m[i] + .1 * grad
            v[i] = .999 * v[i] + .001 * grad**2
            params[i] -= .05 * (m[i] / (1 - .9**step)) / (np.sqrt(v[i] / (1 - .999**step)) + 1e-8)
    net = {"tokens": tokens, "chars": chars, "embedding": _pack(params[0]), "output": _pack(params[1]),
           "parameters": sum(p.size for p in params), "steps": step}
    if any(generate(net, key) != text for key, text in pairs):
        raise ValueError("Fact model did not reconstruct every training answer")
    return net
