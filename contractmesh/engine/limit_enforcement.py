"""Check changed methods that previously capped a single numeric argument."""
from __future__ import annotations

import re
from collections import Counter
from typing import NamedTuple

from .source_mask import mask_source

_NAME = r"[A-Za-z_]\w{0,79}"
_BOUND = r"[A-Z][A-Z0-9_]{2,79}"
_NUMBER = r"(?:0|[1-9][0-9]{0,8})"
_CONST = re.compile(rf"(?:export\s+)?const\s+({_BOUND})\s*(?::\s*number\s*)?=")
_CLASS = re.compile(rf"(?:export\s+)?(?:default\s+)?class\s+({_NAME})\s*\{{")
_TS = re.compile(rf"(?:public\s+)?({_NAME})\s*\(\s*({_NAME})\s*:\s*number\s*\)\s*(?::\s*number\s*)?\{{")
_GO = re.compile(rf"func\s*\(\s*{_NAME}\s+\*?({_NAME})\s*\)\s*({_NAME})\s*\(\s*({_NAME})\s+int\s*\)\s+int\s*\{{")
_MIN = re.compile(rf"Math\.min\(\s*({_NAME})\s*,\s*({_NAME})\s*\)")
_FLOOR = re.compile(rf"Math\.max\(\s*({_NUMBER})\s*,\s*(Math\.min\(.+\))\s*\)")
_GUARD = re.compile(
    rf"if\s+({_NAME})\s*(>=?)\s*({_BOUND})(?:\s*\+\s*({_NUMBER}))?\s*"
    r"\{\s*return\s+\3\s*;?\s*\}\s*return\s+\1;?"
)


class _Method(NamedTuple):
    arg: str
    line: int
    body: tuple[str, ...]


class _Source(NamedTuple):
    methods: dict[tuple[str, str], _Method | None]
    constants: set[tuple[str, int]]
    mentions: Counter
    shadowed_math: bool


def _source(path: str, text: str) -> _Source | None:
    if len(text) > 512_000 or text.count("\n") >= 10_000 or "\ufffd" in text:
        return None

    def mask(token: re.Match) -> str:
        # Comments are whitespace. A string operand must never disappear from a return.
        fill = " " if token[0].startswith(("//", "/*")) else "#"
        return re.sub(r"[^\n]", fill, token[0])

    code = mask_source(path, text, mask)
    ts = path.endswith(".ts")
    method_depth = 1 if ts else 0  # inside the class or at Go package level
    methods, constants = {}, set()
    owner = active = None
    body = []
    start = 0
    depth = 0
    for number, raw in enumerate(code.split("\n"), 1):
        line = raw.strip()
        if not line:
            continue
        if depth == 0:
            if declaration := _CONST.match(line):
                constants.add((declaration[1], number))
            if ts:
                header = _CLASS.fullmatch(line)
                owner = header[1] if header else None
        signature = None
        if ts and depth == 1 and owner and (m := _TS.fullmatch(line)):
            signature = (owner, m[1], m[2])
        elif not ts and depth == 0 and (m := _GO.fullmatch(line)):
            signature = m.groups()
        if signature:
            active = signature
            body.clear()
            start = number
        depth += line.count("{") - line.count("}")
        if active and not signature:
            if depth == method_depth:
                cls, method, arg = active
                key = cls, method
                methods[key] = (_Method(arg, start, tuple(body))
                                if key not in methods and line == "}" else None)
                active = None
            else:
                if not body:
                    start = number
                body.append(line)
        if depth < 0:
            return None
    if depth or active:
        return None
    shadowed = ts and bool(re.search(r"\bMath\b(?!\.(?:min|max)\()", code))
    return _Source(methods, constants, Counter(re.findall(r"\b[A-Z][A-Z0-9_]+\b", code)), shadowed)


def _clamp(method: _Method, ts: bool) -> tuple[str, int] | None:
    """Return the named cap and either a TS lower floor or Go's last passthrough offset."""
    if any(len(line) > 1024 for line in method.body):
        return None
    if ts:
        if len(method.body) != 1:
            return None
        ret = re.fullmatch(r"return\s+(.+)", method.body[0].removesuffix(";").rstrip())
        if not ret:
            return None
        floor = _FLOOR.fullmatch(ret[1])
        pair = _MIN.fullmatch(floor[2] if floor else ret[1])
        if pair and pair.groups().count(method.arg) == 1:
            bound = pair[2] if pair[1] == method.arg else pair[1]
            return bound, int(floor[1]) if floor else 0
    elif len(method.body) <= 4:
        guard = _GUARD.fullmatch(" ".join(method.body))
        if guard and guard[1] == method.arg and guard[3] != method.arg:
            return guard[3], int(guard[4] or 0) - (guard[2] == ">=")
    return None


def enforcement_changes(path: str, before: str, after: str, old: dict, new: dict) -> dict:
    """Match a unique, previously enforced module constant to the same method in the PR."""
    if not path.endswith((".ts", ".go")) or old.keys().isdisjoint(new):
        return {}
    ts = path.endswith(".ts")
    base = _source(path, before)
    if not base or base.shadowed_math:
        return {}
    head = _source(path, after)
    changes = {}
    mentions = 2 if ts else 3  # declaration plus one clamp or a guard and its return
    for (owner, method), left in base.methods.items():
        if not left or not (prior := _clamp(left, ts)):
            continue
        name, adjustment = prior
        if name not in old or name not in new or base.mentions[name] != mentions:
            continue
        limit, declaration = old[name]
        if (name, declaration) not in base.constants or adjustment > (limit if ts else 0):
            continue
        right = head.methods.get((owner, method)) if head else None
        if right and right.arg == left.arg and right.body == left.body and not head.shadowed_math:
            continue
        change = {"owner": owner, "method": method, "baseline_line": left.line,
                  "line": right.line if right else new[name][1]}
        changes[name] = change
        if (not right or right.arg != left.arg or head.shadowed_math
                or (name, new[name][1]) not in head.constants):
            continue
        # For these shapes a violation is witnessed at limit + 1. In Go,
        # x > cap + k passes through cap + k, while >= passes through one less.
        probe = limit + 1
        if (len(right.body) == 1 and re.fullmatch(rf"return\s+{re.escape(right.arg)}\s*;?", right.body[0])
                and head.mentions[name] == 1):
            returned = probe
        elif (cap := _clamp(right, ts)) and cap[0] == name and head.mentions[name] == mentions:
            value = new[name][0]
            if ts:
                returned = max(cap[1], min(probe, value))
            else:
                returned = probe if probe <= value + cap[1] else value
        else:
            continue
        change["potential_conflict"] = returned > limit
        if returned > limit:
            change["counterexample"] = {"input": probe, "returned": returned}
    return changes
