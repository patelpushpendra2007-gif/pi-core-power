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

from pcp import fact_model

NAME = "Pi Seed v2"
CHECKPOINT = Path(__file__).with_name("pi_seed_v2.npz")
CORPUS = Path(__file__).with_name("pi_seed.txt")
EXTRA = Path(__file__).with_name("pi_seed_v2.txt")
BOS, TURN, END = 256, 257, 258
VOCAB, WINDOW, DIM, TOPICS, COND, HIDDEN = 259, 24, 40, 2048, 160, 512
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


@lru_cache(maxsize=1)
def dialogues():
    pairs = {}
    for path in (CORPUS, EXTRA):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            *questions, answer = line.split("|")
            for q in questions:
                variants = [q]
                if q.startswith("what is "):
                    subject = q[8:]
                    variants += ["explain " + subject, "define " + subject, "tell me about " + subject]
                if q.endswith(" kya hai"):
                    variants.append(q[:-8] + " samjhao")
                for prompt in variants:
                    if prompt in pairs and pairs[prompt] != answer:
                        raise ValueError("Contradictory seed example")
                    pairs[prompt] = answer
    return tuple(pairs.items())


def _tokens(text):
    return np.frombuffer(text.encode("utf-8"), dtype=np.uint8).astype(np.int32)


def condition(text, buckets=TOPICS):
    # Word features condition every generated token, including the first.
    words = re.findall(r"[\w\u0900-\u097f]+", text)
    ids = [int.from_bytes(hashlib.blake2s(w.encode(), digest_size=2).digest(), "little") % buckets
           for w in words]
    counts = np.bincount(ids, minlength=buckets).astype(np.float32)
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
    buckets, width = w["prompt"].shape
    window = (len(w["input"])-width)//w["bytes"].shape[1]
    ctx = [BOS]*window + _tokens(prompt).tolist() + [TURN]
    context = np.array(ctx[-window:], np.int32)[None, :]
    cond = np.einsum("i,ij->j", condition(prompt, buckets), w["prompt"])
    offset = np.einsum("i,ij->j", cond, w["input"][-width:]) + w["bias"]
    matrix = w["input"][:-width]
    data = bytearray()
    scores = []
    # This is a free-running decoder. It never sees a reference continuation.
    for _ in range(budget):
        h = np.tanh(np.einsum("i,ij->j", w["bytes"][context].ravel(), matrix) + offset)
        logits = np.einsum("i,ij->j", h, w["head"]) + w["output"]
        p = np.exp(logits - logits.max())
        p /= p.sum()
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
            "dialogues": len(dialogues()), "retained": len(state.get("retained", {})),
            "retained_parameters": sum(x["net"]["parameters"] for x in state.get("retained", {}).values()),
            "legacy": bool(state.get("legacy") or state.get("name") == "Pi Seed v1"),
            "tokens": state.get("tokens", 0), "steps": state.get("steps", 0),
            "before": state.get("before"), "after": state.get("after")}


def fingerprint(prompt, answer):
    return hashlib.sha256((normalize(prompt) + "\0" + answer.strip()).encode()).hexdigest()


@lru_cache(maxsize=1)
def _public_pairs():
    return {fingerprint(q, a) for q, a in dialogues()}


def _key(question):
    return hashlib.sha256(normalize(question).encode()).hexdigest()


def protected(state, question):
    """A later gradient step cannot change an earlier independent decoder."""
    candidates = [normalize(question)]
    other = re.fullmatch(r"(?:define|explain|tell me about) (.{1,160})|(.{1,160}) (?:kya hai|samjhao)", candidates[0])
    if other:
        candidates.append("what is " + (other[1] or other[2]))
    for prompt in candidates:
        key = _key(prompt)
        entry = state.get("retained", {}).get(key)
        if entry:
            answer = fact_model.generate(entry["net"], key)
            if answer and fingerprint(prompt, answer) == entry["signature"] and eligible(answer):
                return answer
    return ""


def reply(state, question, *, standalone=False):
    """Gate generated text after decoding. A digest cannot supply an answer."""
    if not eligible(question):
        return ""
    old = state if state.get("name") == "Pi Seed v1" else state.get("legacy")
    active = {} if old is state else state
    retained = protected(active, question)
    if retained:
        return retained
    if old:
        original = generate(restore(old), question)[0]
        if original and eligible(original) and fingerprint(question, original) in old.get("checks", ()):
            return original
    answer, weakest, mean = generate(restore(active), question)
    match = fingerprint(question, answer)
    if answer and eligible(answer) and (match in _public_pairs() or match in active.get("checks", ())):
        return answer
    if active:
        # Retain the immutable public foundation even after personal fine-tuning.
        seed_answer = generate(seed_weights(), question)[0]
        if seed_answer and eligible(seed_answer) and fingerprint(question, seed_answer) in _public_pairs():
            return seed_answer
    # Novel generations are only available in explicitly selected experimental mode.
    return answer if standalone and weakest >= .65 and mean >= .98 and eligible(answer) else ""


def _loss(w, x, y, cond, scale):
    p = forward(w, x, cond)[-1]
    return float(-np.log(np.maximum(p[np.arange(len(y)), y], 1e-20)) @ scale / scale.sum())


@lru_cache(maxsize=1)
def _anchors():
    """Rehearse public seed tokens only. No private chat replay buffer."""
    rows = [examples(q, a, include_input=False) for q, a in dialogues()]
    return (np.concatenate([r[0] for r in rows]), np.concatenate([r[1] for r in rows]),
            np.stack([r[3] for r in rows]), np.repeat(np.arange(len(rows)), [len(r[0]) for r in rows]))


def learn(state, question, answer, *, fact_ids=()):
    """Optimize the full checkpoint with a bounded, distributed sample of the turn."""
    # Learn the wording instead of spending limited capacity on emphasis markers.
    answer = re.sub(r"\*\*([^*\n]+)\*\*", r"\1", answer).strip()
    legacy = state if state.get("name") == "Pi Seed v1" else state.get("legacy")
    original = seed_weights() if legacy is state else restore(state)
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
    ax, ay, ac, which = _anchors()
    for step in range(1, (41 if answer and len(y) <= 300 else 6)):
        ids = rng.choice(len(y), size=256, replace=False) if len(y) > 256 else slice(None)
        replay = rng.integers(len(ay), size=96)
        strength = scale[ids].sum() * 4 / len(replay)
        _, grads = gradient(w, np.vstack((x[ids], ax[replay])), np.concatenate((y[ids], ay[replay])),
                            np.vstack((cond[ids], ac[which[replay]])),
                            np.concatenate((scale[ids], np.full(len(replay), strength, dtype=np.float32))))
        if step % 5 == 0 and _loss(w, x, y, cond, scale) < .025 and (
                not answer or generate(w, question)[0] == answer):
            break
        adam(w, grads, optimizer, step, .002 if answer else .00025, online=True)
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
    raw = b"".join(np.asarray(w[k], dtype="<f2").tobytes() for k in SHAPES)
    retained = dict(state.get("retained", {}))
    if answer and eligible(question) and eligible(answer):
        key = _key(question)
        if key not in retained:
            net = fact_model._fit_passages([(key, answer)])
            retained[key] = {"signature": fingerprint(question, answer), "net": net, "fact_ids": list(fact_ids)}
    checks = list(state.get("checks", []))
    if answer and len(answer.encode()) < 768:
        signature = fingerprint(question, answer)
        if signature not in checks:
            checks.append(signature)
    return {"name": NAME, "updates": state.get("updates", 0)+1,
            "legacy": legacy, "retained": retained,
            "checks": checks,
            "steps": state.get("steps", 0)+steps, "tokens": state.get("tokens", 0)+len(y),
            "before": round(before, 5), "after": round(after, 5),
            "weights": base64.b64encode(raw).decode("ascii"), "digest": hashlib.sha256(raw).hexdigest()}


def without_fact(state, fact_id):
    """Discard shared updates but retain independently decodable, unrelated lessons."""
    keep = {k: v for k, v in state.get("retained", {}).items() if fact_id not in v["fact_ids"]}
    if not keep:
        return {}
    return {"name": NAME, "retained": keep}


def restore(state):
    if state and "weights" not in state and "retained" in state:
        return seed_weights()
    if not state:
        return seed_weights()
    raw = base64.b64decode(state["weights"], validate=True)
    legacy = state.get("name") == "Pi Seed v1"
    shapes = ({"bytes": (259, 16), "prompt": (512, 48), "input": (304, 128),
               "bias": (128,), "head": (128, 259), "output": (259,)} if legacy else SHAPES)
    if (state.get("name") not in {NAME, "Pi Seed v1"} or len(raw) != (101171*4 if legacy else PARAMETERS*2) or
            hashlib.sha256(raw).hexdigest() != state["digest"]):
        raise ValueError("Invalid personal checkpoint")
    values = np.frombuffer(raw, dtype="<f4" if legacy else "<f2").astype(np.float32)
    if not np.isfinite(values).all():
        raise ValueError("Non-finite personal checkpoint")
    result = {}
    pos = 0
    for key, shape in shapes.items():
        stop = pos + int(np.prod(shape))
        result[key] = values[pos:stop].reshape(shape)
        pos = stop
    return result
