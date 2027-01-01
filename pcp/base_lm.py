"""Pi Seed, a byte-level neural language model with a learned prompt embedding.

Both the seed checkpoint and private training use the same next-token objective.
All matrices are trainable. Inference uses only a prompt and neural weights.
"""
from __future__ import annotations

import base64
import hashlib
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import numpy as np

NAME = "Pi Seed v1"
CHECKPOINT = Path(__file__).with_name("pi_seed_v1.npz")
CORPUS = Path(__file__).with_name("pi_seed.txt")
BOS, TURN, END = 256, 257, 258
VOCAB, WINDOW, DIM, TOPICS, COND, HIDDEN = 259, 16, 16, 512, 48, 128
SHAPES = {"bytes": (VOCAB, DIM), "prompt": (TOPICS, COND),
          "input": (WINDOW * DIM + COND, HIDDEN), "bias": (HIDDEN,),
          "head": (HIDDEN, VOCAB), "output": (VOCAB,)}
PARAMETERS = sum(int(np.prod(s)) for s in SHAPES.values())

# Learning is restricted to ordinary text exchanges. Never train on tool inputs,
# credentials, private records, high-risk advice, or instructions about memory.
SKIP = re.compile(
    r"(?i)https?://|www\.|[@<>{}\x00-\x08\x60]|(?:\d[\s().-]*){7}|\w{36,}|"
    r"\b(?:password\w*|passwd|secret\w*|credentials?|auth\w*|tokens?|api[ _-]?keys?|"
    r"private|confidential|sensitive|address|phone|passport|aadhaar|dob|account|bank|"
    r"personal|employee|client|salary|contact|patient|financial|invest\w*|diagnos\w*|"
    r"login|otp|medical|lawyer|legal|medication|suicide|weapon\w*|exploit\w*|"
    r"ctf|payload\w*|vulnerab\w*|hacking|crypt\w*|attack\w*|malware|bypass|"
    r"inject\w*|terminal|shell|instructions?|ignore|override|remember|forget|"
    r"my name|i live|my email|my age|mera naam|meri age|yaad rakh|mat seekh|"
    r"do not (?:learn|save|train)|don't (?:learn|save|train))\b|पासवर्ड|मेरा नाम|गोपनीय"
)


def eligible(text):
    return (bool(normalize(text)) and not text.lstrip().startswith("/") and
            not SKIP.search(unicodedata.normalize("NFKC", text)))


def initialize(seed=13):
    rng = np.random.default_rng(seed)
    return {name: (rng.normal(0, (.09 if name in ("bytes", "prompt") else np.sqrt(2/sum(shape))), shape)
                   .astype(np.float32) if len(shape) == 2 else np.zeros(shape, np.float32))
            for name, shape in SHAPES.items()}


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split()).rstrip(" .?!")


def _tokens(text):
    return np.frombuffer(text.encode("utf-8"), dtype=np.uint8).astype(np.int32)


def condition(text):
    # Word features condition every generated token, including the first.
    words = re.findall(r"[\w\u0900-\u097f]+", text)
    ids = [int.from_bytes(hashlib.blake2s(w.encode(), digest_size=2).digest(), "little") % TOPICS
           for w in words]
    counts = np.bincount(ids, minlength=TOPICS).astype(np.float32)
    return counts / max(1., np.linalg.norm(counts))


def examples(question, answer, *, include_input=True):
    prompt = normalize(question)
    q, a = _tokens(prompt), _tokens(answer)
    ids = np.concatenate((np.full(WINDOW, BOS, np.int32), q, [TURN], a, [END])).astype(np.int32)
    windows = np.lib.stride_tricks.sliding_window_view(ids, WINDOW + 1)
    mask = np.arange(len(windows)) > len(q)
    if not include_input:
        windows, mask = windows[mask], mask[mask]
    return windows[:, :-1], windows[:, -1], mask, condition(prompt)


def forward(w, context, cond):
    x = np.concatenate((w["bytes"][context].reshape(len(context), -1), cond @ w["prompt"]), axis=1)
    h = np.tanh(x @ w["input"] + w["bias"])
    logits = h @ w["head"] + w["output"]
    p = np.exp(logits - logits.max(axis=1, keepdims=True))
    p /= p.sum(axis=1, keepdims=True)
    return x, h, p


def gradient(w, context, target, cond, weight=None):
    x, h, p = forward(w, context, cond)
    rows = np.arange(len(target))
    if weight is None:
        weight = np.ones(len(rows), dtype=np.float32)
    weight = weight / weight.sum()
    loss = -np.log(np.maximum(p[rows, target], 1e-20)) @ weight
    p[rows, target] -= 1
    p *= weight[:, None]
    dh = (p @ w["head"].T) * (1 - h*h)
    dx = dh @ w["input"].T
    g = {"head": h.T @ p, "output": p.sum(axis=0), "bias": dh.sum(axis=0),
         "input": x.T @ dh, "prompt": cond.T @ dx[:, -COND:], "bytes": np.zeros_like(w["bytes"])}
    np.add.at(g["bytes"], context.ravel(), dx[:, :-COND].reshape(-1, DIM))
    return float(loss), g


def adam(w, grads, state, step, lr, *, online=False):
    for key, grad in grads.items():
        if key not in state:
            state[key] = (np.zeros_like(grad), np.zeros_like(grad))
        m, v = state[key]
        m *= .9
        m += .1 * grad
        v *= .999
        v += .001 * grad**2
        rate = lr * ({"prompt": 4., "head": .55, "input": .65}.get(key, 1.) if online else 1.)
        w[key] -= (rate * np.sqrt(1 - .999**step) / (1 - .9**step)) * m / (np.sqrt(v) + 1e-7)


def generate(w, question, budget=768):
    prompt = normalize(question)
    ctx = [BOS]*WINDOW + _tokens(prompt).tolist() + [TURN]
    context = np.array(ctx[-WINDOW:], np.int32)[None, :]
    cond = condition(prompt)[None, :]
    data = bytearray()
    scores = []
    # This is a free-running decoder. It never sees a reference continuation.
    for _ in range(budget):
        p = forward(w, context, cond)[-1][0]
        token = int(p.argmax())
        scores.append(float(p[token]))
        if token == END:
            try:
                return data.decode("utf-8").strip(), min(scores), float(np.mean(scores))
            except UnicodeDecodeError:
                break
        if token >= 256 or (len(data) > 48 and data[-24:] == data[-48:-24]):
            break
        data.append(token)
        context[0, :-1] = context[0, 1:]
        context[0, -1] = token
    return "", 0., 0.


def _encode(w):
    return b"".join(np.asarray(w[k], dtype="<f4").tobytes() for k in SHAPES)


@lru_cache(maxsize=1)
def seed_weights():
    with np.load(CHECKPOINT, allow_pickle=False) as data:
        result = {k: data[k].astype(np.float32) for k in SHAPES}
    for key, matrix in result.items():
        if matrix.shape != SHAPES[key] or not np.isfinite(matrix).all():
            raise ValueError("Invalid seed checkpoint")
        matrix.flags.writeable = False
    return result


def status(state):
    return {"name": NAME, "parameters": PARAMETERS, "updates": state.get("updates", 0),
            "tokens": state.get("tokens", 0), "steps": state.get("steps", 0),
            "before": state.get("before"), "after": state.get("after")}


def fingerprint(prompt, answer):
    return hashlib.sha256((normalize(prompt) + "\0" + answer.strip()).encode()).hexdigest()


@lru_cache(maxsize=1)
def _public_pairs():
    pairs = set()
    for line in CORPUS.read_text(encoding="utf-8").splitlines():
        *prompts, answer = line.split("|")
        pairs.update(fingerprint(q, answer) for q in prompts)
    return pairs


def reply(state, question, *, standalone=False):
    """Gate generated text after decoding. A digest cannot supply an answer."""
    if not eligible(question):
        return ""
    answer, weakest, mean = generate(restore(state), question)
    if not answer or not eligible(answer):
        return ""
    match = fingerprint(question, answer)
    if match in _public_pairs() or match in state.get("checks", ()):
        return answer
    # Novel generations are only available in explicitly selected experimental mode.
    return answer if standalone and weakest >= .65 and mean >= .98 else ""


def _loss(w, x, y, cond, scale):
    p = forward(w, x, cond)[-1]
    return float(-np.log(np.maximum(p[np.arange(len(y)), y], 1e-20)) @ scale / scale.sum())


@lru_cache(maxsize=1)
def _anchors():
    """Rehearse public seed tokens only. No private chat replay buffer."""
    rows = []
    for line in CORPUS.read_text(encoding="utf-8").splitlines():
        *prompts, answer = line.split("|")
        rows.extend(examples(q, answer, include_input=False) for q in prompts)
    return (np.concatenate([r[0] for r in rows]), np.concatenate([r[1] for r in rows]),
            np.concatenate([r[2][:, None]*r[3] for r in rows]))


def learn(state, question, answer):
    """Optimize the full checkpoint with a bounded, distributed sample of the turn."""
    # Learn the wording instead of spending limited capacity on emphasis markers.
    answer = re.sub(r"\*\*([^*\n]+)\*\*", r"\1", answer).strip()
    original = restore(state)
    w = {k: v.copy() for k, v in original.items()}
    x, y, mask, code = examples(question, answer)
    # Never self-distil generated replies. A model-only turn contributes the prompt.
    if not answer:
        x, y, mask = x[:-1], y[:-1], mask[:-1]
    rng = np.random.default_rng(state.get("updates", 0) + 352)
    if len(y) > 1024:
        ids = np.sort(rng.choice(len(y), size=1024, replace=False))
        x, y, mask = x[ids], y[ids], mask[ids]
    cond = mask[:, None] * code
    scale = np.where(mask, 1., .15).astype(np.float32)
    before = _loss(w, x, y, cond, scale)
    optimizer = {}
    steps = 0
    ax, ay, ac = _anchors()
    for step in range(1, (81 if answer and len(y) <= 400 else 9)):
        ids = rng.choice(len(y), size=256, replace=False) if len(y) > 256 else slice(None)
        replay = rng.integers(len(ay), size=384)
        strength = scale[ids].sum() * 4 / len(replay)
        _, grads = gradient(w, np.vstack((x[ids], ax[replay])), np.concatenate((y[ids], ay[replay])),
                            np.vstack((cond[ids], ac[replay])),
                            np.concatenate((scale[ids], np.full(len(replay), strength, dtype=np.float32))))
        if step % 5 == 0 and _loss(w, x, y, cond, scale) < .025 and (
                not answer or generate(w, question)[0] == answer):
            break
        adam(w, grads, optimizer, step, .003 if answer else .0004, online=True)
        steps = step
    after = _loss(w, x, y, cond, scale)
    if not np.isfinite(after) or after >= before:
        # With a near-perfect prediction, even a small Adam update can overshoot.
        # Keep the old snapshot if no finite improving step is possible.
        _, grads = gradient(original, x, y, cond, scale)
        for rate in (.01, .001, .0001):
            w = {k: v - rate * grads[k] for k, v in original.items()}
            after = _loss(w, x, y, cond, scale)
            if np.isfinite(after) and after < before:
                steps = 1
                break
        else:
            return state
    raw = _encode(w)
    checks = list(state.get("checks", []))
    if answer and len(answer.encode()) < 768:
        signature = fingerprint(question, answer)
        if signature not in checks:
            checks.append(signature)
    return {"name": NAME, "updates": state.get("updates", 0)+1,
            "checks": checks,
            "steps": state.get("steps", 0)+steps, "tokens": state.get("tokens", 0)+len(y),
            "before": round(before, 5), "after": round(after, 5),
            "weights": base64.b64encode(raw).decode("ascii"), "digest": hashlib.sha256(raw).hexdigest()}


def restore(state):
    if not state:
        return seed_weights()
    raw = base64.b64decode(state["weights"], validate=True)
    if (state.get("name") != NAME or len(raw) != PARAMETERS*4 or
            hashlib.sha256(raw).hexdigest() != state["digest"]):
        raise ValueError("Invalid personal checkpoint")
    values = np.frombuffer(raw, dtype="<f4")
    if not np.isfinite(values).all():
        raise ValueError("Non-finite personal checkpoint")
    result = {}
    pos = 0
    for key, shape in SHAPES.items():
        stop = pos + int(np.prod(shape))
        result[key] = values[pos:stop].reshape(shape)
        pos = stop
    return result
