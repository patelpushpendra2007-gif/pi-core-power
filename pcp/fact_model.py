"""Private neural decoders for short facts and detailed passages.

Short answers use a next-character model. Passages use parallel position-based
byte prediction. Neither decoder receives the reference answer. The caller
checks the entire decoded string against its source before displaying it.
"""
from __future__ import annotations

import base64
from collections.abc import Sequence

import numpy as np

HIDDEN = 40
BLOCK = 8
EOS = ""
PASSAGE = "PCP Fact Net v2"
SHORT = "PCP Fact LM v1"
WINDOW = 4096
WIDTH = 16


def _features(key, position, previous):
    return [*("q:" + term for term in key.split()), "p:" + str(position), "c:" + previous]


def _pack(matrix):
    return base64.b64encode(matrix.astype("<f4").tobytes()).decode("ascii")


def _unpack(data, shape):
    return np.frombuffer(base64.b64decode(data), dtype="<f4").reshape(shape)


def detailed(text):
    """Select a decoder, without limiting how much text can be learned."""
    return len(text) > 128 or "\n" in text


def generate(net, key):
    """Decode from learned embeddings and output weights only."""
    if net.get("model") == PASSAGE:
        return _read_passage(net, key)
    chars, tokens = net["chars"], net["tokens"]
    embedding = _unpack(net["embedding"], (len(tokens), HIDDEN))
    output = _unpack(net["output"], (HIDDEN, len(chars)))
    answer = ""
    for step in range(len(tokens)):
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
    """Fit a neural decoder and reject training if free decoding fails."""
    if not pairs or len(pairs) > BLOCK:
        raise ValueError("Invalid training block")
    # Switch architectures rather than truncate the training example.
    if any(detailed(text) for _, text in pairs):
        return _fit_passages(pairs)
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


def _fit_window(data, rng):
    """Learn position embeddings and eight binary UTF-8 output heads jointly.

    Positions are relative to one topic/window. Parallel prediction avoids an
    autoregressive pass over thousands of characters on the request thread.
    """
    targets = np.unpackbits(np.frombuffer(data, dtype=np.uint8)).reshape(-1, 8).astype(np.float32)
    signs = targets * 2 - 1
    positions = rng.normal(0, .06, (len(data), WIDTH)).astype(np.float32)
    # Well-separated heads handle rare bytes even in highly repetitive passages.
    output = (np.linalg.qr(rng.normal(size=(WIDTH, 8)))[0] * 2.5).astype(np.float32)
    # Gradient descent on binary cross entropy. Normalize the shared head
    # gradient across positions, while each embedding has just one sample.
    for step in range(1, 81):
        hidden = np.tanh(positions)
        logits = np.einsum("nh,hc->nc", hidden, output)
        if np.min(logits * signs) > 1.8:
            break
        error = 1 / (1 + np.exp(-logits)) - targets
        positions -= .45 * np.einsum("nc,hc->nh", error, output) * (1 - hidden**2)
        output -= (.35 / len(data)) * np.einsum("nh,nc->hc", hidden, error)
    scale = float(np.abs(hidden).max()) / 127
    return {"embedding": base64.b64encode(np.rint(hidden / scale).astype(np.int8)).decode("ascii"),
            "scale": scale, "output": _pack(output), "steps": step}


def _read_passage(net, key):
    windows = net["topics"].get(key)
    if not windows:
        return None
    data = bytearray()
    for window in windows:
        weights = np.frombuffer(base64.b64decode(window["embedding"]), dtype=np.int8)
        hidden = weights.reshape(-1, WIDTH).astype(np.float32) * window["scale"]
        output = _unpack(window["output"], (WIDTH, 8))
        logits = np.einsum("nh,hc->nc", hidden, output)
        if not np.isfinite(logits).all() or np.min(np.abs(logits)) < 1.2:
            return None
        data.extend(np.packbits(logits > 0).tobytes())
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _fit_passages(pairs):
    rng = np.random.default_rng(2027)
    net = {"model": PASSAGE, "topics": {}, "parameters": 0, "steps": 0}
    for key, value in pairs:
        data = value.encode("utf-8")
        windows = [_fit_window(data[i:i+WINDOW], rng) for i in range(0, len(data), WINDOW)]
        net["topics"][key] = windows
        net["parameters"] += WIDTH * (len(data) + 8 * len(windows))
        net["steps"] += sum(w["steps"] for w in windows)
        if generate(net, key) != value:
            raise ValueError("Passage did not round-trip after training")
    return net
