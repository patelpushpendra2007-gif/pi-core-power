"""Independent, bounded solvers for Pi Seed. No provider, network, eval or tools."""
from __future__ import annotations

import ast
import heapq
import math
import re
from fractions import Fraction as F


def _checked(p):
    if len(p) > 128 or any(len(k) > 16 or v.numerator.bit_length() > 512 or
                           v.denominator.bit_length() > 512 for k, v in p.items()):
        raise ValueError
    return {k: v for k, v in p.items() if v}


def _add(a, b, factor=1):
    result = a.copy()
    for k, v in b.items():
        result[k] = result.get(k, 0) + factor * v
    return _checked(result)


def _multiply(a, b):
    if len(a)*len(b) > 1024:
        raise ValueError
    result = {}
    for x, u in a.items():
        for y, v in b.items():
            key = "".join(sorted(x+y))
            result[key] = result.get(key, 0) + u*v
    return _checked(result)


def _poly(text):
    """Map sorted monomials to rational coefficients. Only single-letter variables."""
    if len(text) > 260 or not re.fullmatch(r"[a-z0-9. +*/^()-]+", text):
        raise ValueError
    text = re.sub(r"(?<=[0-9)])(?=[a-z(])|(?<=[a-z])(?=\()", "*", text.strip().replace("^", "**"))
    if re.search(r"\d{15}|[a-z]{2}", text):
        raise ValueError
    tree = ast.parse(text, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > 100:
        raise ValueError

    def walk(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return _checked({"": F(str(node.value))})
        if isinstance(node, ast.Name) and re.fullmatch("[a-z]", node.id):
            return {node.id: F(1)}
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return _add({}, walk(node.operand), -1 if isinstance(node.op, ast.USub) else 1)
        if not isinstance(node, ast.BinOp):
            raise ValueError
        a, b = walk(node.left), walk(node.right)
        if isinstance(node.op, (ast.Add, ast.Sub)):
            return _add(a, b, -1 if isinstance(node.op, ast.Sub) else 1)
        if isinstance(node.op, ast.Mult):
            return _multiply(a, b)
        if b.keys() - {""}:
            raise ValueError
        n = b.get("", F(0))
        if isinstance(node.op, ast.Div) and n:
            return _multiply(a, {"": 1/n})
        if isinstance(node.op, ast.Pow) and n.denominator == 1 and 0 <= n <= 16 and (a or n):
            result = {"": F(1)}
            for _ in range(int(n)):
                result = _multiply(result, a)
            return result
        raise ValueError
    return walk(tree.body)


def _fmt(p):
    parts = []
    for key in sorted(p, key=lambda x: (-len(x), x)):
        val = p[key]
        if not val:
            continue
        sign = (" - " if val < 0 else " + ") if parts else ("-" if val < 0 else "")
        suffix = "".join(v + ("^"+str(key.count(v)) if key.count(v)>1 else "")
                         for v in sorted(set(key)))
        parts.append(sign + ("" if key and abs(val) == 1 else str(abs(val))) + suffix)
    return "".join(parts) or "0"


def _linear(polys, names):
    rows = [[p.get(k, F(0)) for k in names] + [-p.get("", F(0))] for p in polys]
    rank, logs, pivots = 0, [], []
    for col, name in enumerate(names):
        pivot = next((i for i in range(rank, len(rows)) if rows[i][col]), None)
        if pivot is None:
            continue
        rows[rank], rows[pivot] = rows[pivot], rows[rank]
        a = rows[rank][col]
        rows[rank] = [v/a for v in rows[rank]]
        for i, row in enumerate(rows):
            if i != rank and row[col]:
                rows[i] = [v-row[col]*u for v, u in zip(row, rows[rank])]
        logs.append("Eliminate " + name + " using " + _fmt(dict(zip(names, rows[rank]))) +
                    " = " + str(rows[rank][-1]) + ".")
        pivots.append(col)
        rank += 1
    if any(not any(row[:-1]) and row[-1] for row in rows):
        return "**No solution.** Elimination leaves a nonzero constant equal to zero."
    if rank < len(names):
        free = ", ".join(n for i, n in enumerate(names) if i not in pivots)
        return "**Infinitely many solutions.** Free variables are " + free + ".\n\n" + "\n".join(
            _fmt(dict(zip(names, row))) + " = " + str(row[-1]) for row in rows[:rank])
    values = {k: rows[i][-1] for i, k in enumerate(names)}
    if any(sum(v*values.get(k, 1) for k, v in p.items()) for p in polys):
        raise ValueError
    result = ", ".join(f"{k} = {val}" for k, val in values.items())
    return "**" + result + "**\n\n" + "\n\n".join(logs) + "\n\nSubstitution satisfies every equation."


def _equations(text):
    parts = re.split(r"\s*(?:[,;\n]|\band\b|\baur\b)\s*", text)
    if not 1 <= len(parts) <= 8:
        raise ValueError
    polys = []
    for part in parts:
        left, right = part.split("=")
        polys.append(_add(_poly(left), _poly(right), -1))
    names = sorted(set(re.findall(r"[a-z]", " ".join(parts))))
    if len(names) > 8:
        raise ValueError
    if not names:
        return "The equations are identities." if not any(polys) else "The equations are inconsistent."
    if all(len(k) <= 1 for p in polys for k in p):
        return _linear(polys, names)
    if len(polys) != 1 or len(names) != 1:
        raise ValueError
    x, p = names[0], polys[0]
    if max(map(len, p)) != 2:
        raise ValueError
    a, b, c = p[x+x], p.get(x, F(0)), p.get("", F(0))
    d = b*b - 4*a*c
    log = f"Collect terms to obtain {_fmt(p)} = 0.\n\nThe discriminant b² − 4ac is {d}."
    root = F(math.isqrt(abs(d.numerator)), math.isqrt(d.denominator))
    if d >= 0 and root*root == d:
        roots = sorted({(-b+root)/(2*a), (-b-root)/(2*a)})
        if any(a*r*r+b*r+c for r in roots):
            raise ValueError
        return "**" + x + " = " + " or ".join(map(str, roots)) + "**\n\n" + log + "\n\nBoth sides agree by substitution."
    radical = ("i " if d < 0 else "") + (str(root) if root*root == abs(d) else f"√({abs(d)})")
    return f"**{x} = ({-b} ± {radical}) / ({2*a})**\n\n" + log


def _calculus(text):
    m = re.fullmatch(r"(differentiate|derivative of|d/dx|integrate|integral of)\s*(.+?)"
                     r"(?:\s+(?:dx|with respect to x))?(?:\s+from\s+(-?\d+(?:\.\d+)?)\s+to\s+(-?\d+(?:\.\d+)?))?", text)
    if not m:
        return None
    p = _poly(m[2])
    if any(set(k) - {"x"} for k in p):
        raise ValueError
    if m[1].startswith("d"):
        if m[3]:
            raise ValueError
        d = {k[1:]: v*len(k) for k, v in p.items() if k}
        return f"**f′(x) = {_fmt(d)}**\n\nExpand to {_fmt(p)}. Multiply each coefficient by its power and reduce the power by one."
    primitive = {k+"x": v/(len(k)+1) for k, v in p.items()}
    if not m[3]:
        return f"**{_fmt(primitive)} + C**\n\nIncrease each power by one and divide by the new power."
    if len(m[3])+len(m[4]) > 24:
        raise ValueError
    low, high = [sum(v*F(n)**len(k) for k, v in primitive.items()) for n in m.group(3, 4)]
    return f"**{high-low}**\n\nAn antiderivative is F(x) = {_fmt(primitive)}.\n\nF({m[4]}) − F({m[3]}) = {high} − ({low}) = {high-low}."


def _route(text):
    m = re.fullmatch(r"(?:find (?:the )?)?shortest (?:path|route) (?:from )?(\w+) to (\w+)\s*[:;,]\s*(.+)", text)
    if not m:
        return None
    start, dest = m[1], m[2]
    edges = {}
    for edge in re.split(r"[,;]\s*", m[3]):
        link = re.fullmatch(r"(\w+)\s*(->|→|-)\s*(\w+)\s*(?:=|:)\s*(\d{1,8})", edge.strip())
        if not link:
            raise ValueError
        a, b, cost = link[1], link[3], int(link[4])
        edges.setdefault(a, []).append((b, cost))
        edges.setdefault(b, [])
        if link[2] == "-":
            edges[b].append((a, cost))
    if start not in edges or dest not in edges:
        raise ValueError
    queue = [(0, start, (start,), ())]
    visited = set()
    while queue:
        distance, node, path, costs = heapq.heappop(queue)
        if node in visited:
            continue
        visited.add(node)
        if node == dest:
            add = " + ".join(map(str, costs)) or "0"
            return ("**" + " → ".join(path).upper() + f"**\n\nTotal cost = {add} = **{distance}**."
                    "\n\nThe lowest remaining distance is finalized at each step. A dash joins both directions and an arrow is one-way.")
        for nxt, cost in edges[node]:
            if nxt not in visited:
                heapq.heappush(queue, (distance+cost, nxt, path+(nxt,), costs+(cost,)))
    return "No path connects the requested endpoints in this graph."


def _logic(text):
    # Positive class membership with open-world semantics. No guessing from missing links.
    parts = [p.strip() for p in re.split(r"[.;\n]", text) if p.strip()]
    if len(parts) < 2:
        return None
    ask = re.fullmatch(r"is (\w+) (?:an? )?(\w+)", parts[-1])
    if not ask:
        return None

    def singular(noun):
        if noun.endswith("ies"):
            return noun[:-3]+"y"
        return noun[:-1] if noun.endswith("s") and not noun.endswith(("us", "ss", "is")) else noun

    facts, rules = {}, {}
    for clause in parts[:-1]:
        relation = re.fullmatch(r"all (\w+) are (\w+)", clause)
        fact = re.fullmatch(r"(\w+) is (?:an? )?(\w+)", clause)
        if relation:
            rules.setdefault(singular(relation[1]), set()).add(singular(relation[2]))
        elif fact:
            facts.setdefault(fact[1], set()).add(fact[2])
        else:
            return None
    queue = [(x, (ask[1], x)) for x in sorted(facts.get(ask[1], ()))]
    seen = set()
    for node, chain in queue:
        if node in seen:
            continue
        seen.add(node)
        if node == ask[2]:
            return "**Yes.** The stated rules give this chain.\n\n" + " → ".join(chain) + "."
        for target in sorted(rules.get(node, ())):
            queue.append((target, chain+(target,)))
    return "**Undetermined.** The supplied rules do not establish the requested membership."


def _changes(text):
    m = re.fullmatch(r"(?:start (?:with|at) )?(\d{1,10}(?:\.\d+)?)\s*[,; ]\s*((?:increase|decrease|raise|reduce|discount).+)", text)
    if not m:
        return None
    value = F(m[1])
    logs = []
    for change in re.split(r"\s*[,;]\s*(?:then )?|\s+then\s+", m[2]):
        item = re.fullmatch(r"(increase|decrease|raise|reduce|discount)(?: by)? (\d{1,4}(?:\.\d{1,5})?)%", change)
        if not item:
            raise ValueError
        rate = F(item[2])/100 * (1 if item[1] in {"increase", "raise"} else -1)
        new = value*(1+rate)
        logs.append(f"{item[1].capitalize()} by {item[2]}% gives {value} × ({1+rate}) = {new}.")
        value = new
    return "**" + str(value) + "**\n\n" + "\n\n".join(logs)


def solve(question):
    """Return a worked answer only for a fully understood problem."""
    if not 2 <= len(question) <= 1200:
        return ""
    text = question.strip().lower().rstrip("?. ").replace("×", "*").replace("÷", "/").replace("−", "-")
    text = re.sub(r"^(?:please )?(?:solve karo|solve|evaluate|calculate|simplify|expand|compute|find the value of|hal karo)\b[: ]*", "", text)
    text = re.sub(r"(?:\s+step by step|\s+solve karo|\s+hal karo|\s+kya hai)$", "", text)
    try:
        for method in (_route, _logic, _changes, _calculus):
            solved = method(text)
            if solved:
                return solved
        if "=" in text:
            return _equations(text)
        if re.search(r"[+*/^()-]", text) and re.search(r"\d", text):
            poly = _poly(text)
            value = _fmt(poly)
            if not poly or set(poly) == {""}:
                return "**" + value + "**\n\n" + text + " = " + value
            if value.replace(" ", "") != text.replace(" ", ""):
                return "**" + value + "**\n\nExpand products and combine terms with the same powers."
    except (ValueError, SyntaxError, ArithmeticError, RecursionError):
        pass
    return ""


def compare(text, state):
    """Compose two verified definitions, including privately taught concepts."""
    from pcp import base_lm

    query = base_lm.normalize(text)
    term = r"([\w][\w -]{0,59})"
    pair = (re.fullmatch(r"(?:compare |(?:what is the )?difference between )" + term +
                         r" (?:and|with|vs) " + term, query) or
            re.fullmatch(term + r" aur " + term + r" (?:me|mein) (?:farak|fark|antar)(?: kya hai)?", query))
    if not pair or pair[1] == pair[2]:
        return ""
    rows = []
    for subject in pair.groups():
        answer = base_lm.reply(state, "What is " + subject + "?")
        if not answer:
            return ""
        rows.append(f"**{subject.capitalize()}**\n\n{answer}")
    return "\n\n".join(rows)


def lesson(text):
    """Accept explicit Q/A teaching or a plain, non-personal assertion offline."""
    from pcp import factual

    text = text.strip()
    pair = re.fullmatch(r"(?:teach|sikhao)\s*:\s*([^|\n]{3,240})\s*\|\s*(.+)", text, re.I | re.S)
    if pair:
        prompt, value = pair[1].strip(), factual.passage(pair[2])
        if factual.valid(prompt) and factual.valid(value) and factual.is_question(prompt):
            return prompt, value
        return None
    if not factual.eligible(text) or re.match(r"(?i)^(?:solve|calculate|find|integrate|differentiate|start)\b", text):
        return None
    item = factual._direct(factual.passage(text).rstrip("."))
    if item:
        return "What is " + item["topic"] + "?", item["value"]
    return None
