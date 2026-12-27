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
_ACCESS = r"(?:(?:public|private|protected)\s+)?"
_JAVA_CLASS = re.compile(rf"{_ACCESS}(?:final\s+)?class\s+({_NAME})\s*\{{")
# The shared literal reader validates the entire initializer, including continued lines.
_JAVA_FIELD = re.compile(rf"{_ACCESS}static\s+final\s+int\s+({_BOUND})\s*=(?!=)")
_JAVA_METHOD = re.compile(rf"{_ACCESS}(?:static\s+)?(?:final\s+)?int\s+({_NAME})\s*\(")
_JAVA_ARG = re.compile(rf"\s*(?:final\s+)?int\s+({_NAME})\s*\)\s*\{{")
_JAVA_RETURN = re.compile(
    rf"return\s+Math\.min\(\s*({_NAME})(?:\s*\+\s*({_NUMBER}))?\s*,\s*"
    rf"({_NAME})(?:\s*\+\s*({_NUMBER}))?\s*\)(?:\s*\+\s*({_NUMBER}))?\s*;"
)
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
    constants: set[tuple[str, int, str | None]]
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
    java = path.endswith(".java")
    go = path.endswith(".go")
    method_depth = 0 if go else 1
    java_methods = Counter()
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
            if not java and (declaration := _CONST.match(line)):
                constants.add((declaration[1], number, None))
            if ts or java:
                header = (_JAVA_CLASS if java else _CLASS).fullmatch(line)
                owner = header[1] if header else None
        signature = None
        if java and depth == 1 and owner:
            if declaration := _JAVA_FIELD.match(line):
                constants.add((declaration[1], number, owner))
            if method := _JAVA_METHOD.match(line):
                java_methods[owner, method[1]] += 1
                if arg := _JAVA_ARG.fullmatch(line, method.end()):
                    signature = (owner, method[1], arg[1])
        elif ts and depth == 1 and owner and (m := _TS.fullmatch(line)):
            signature = (owner, m[1], m[2])
        elif go and depth == 0 and (m := _GO.fullmatch(line)):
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
    for key, count in java_methods.items():
        if count > 1:
            methods[key] = None
    shadowed = (ts or java) and bool(re.search(r"\bMath\b(?!\.(?:min|max)\()", code))
    if java and re.search(r"\bimport\s+[^;]+\.\*\s*;", code):
        shadowed = True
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


def _java_clamp(method: _Method) -> tuple[str, int, int] | None:
    """Separate a decimal increment on the input from one on the capped result."""
    if len(method.body) != 1 or len(method.body[0]) > 1024:
        return None
    match = _JAVA_RETURN.fullmatch(method.body[0])
    if not match:
        return None
    left, a, right, b, outside = match.groups()
    if left == right:
        return None
    if left == method.arg and not b:
        return right, int(a or 0), int(outside or 0)
    if right == method.arg and not a:
        return left, int(b or 0), int(outside or 0)
    return None


def check_java_return(use: dict, limit: int, ranges: dict) -> dict:
    """Evaluate a recognized return within this decision's inclusive input range."""
    result = use.copy()
    cap, inside, outside = result.pop("java_return")
    probe = limit if cap is not None and cap <= limit else limit + 1
    if ranges:
        if len(ranges) != 1 or None in ranges:
            return result
        (low, high), line = next(iter(ranges.items()))
        result["input_range"] = {"min": low, "max": high, "line": line}
        probe = min(max(probe, low), high)
    # Both offsets are nonnegative. A capped expression reaches its maximum
    # by the cap, or sooner at the last allowed input. The cap and each
    # offset fit in nine digits, keeping both additions within Java int.
    returned = probe if cap is None else min(probe + inside, cap) + outside
    result["potential_conflict"] = returned > limit
    if returned > limit:
        result["counterexample"] = {"input": probe, "returned": returned}
    return result


def enforcement_changes(path: str, before: str, after: str, old: dict, new: dict) -> dict:
    """Match a unique, previously enforced module constant to the same method in the PR."""
    if not path.endswith((".ts", ".go", ".java")) or old.keys().isdisjoint(new):
        return {}
    ts = path.endswith(".ts")
    java = path.endswith(".java")
    base = _source(path, before)
    if not base or base.shadowed_math:
        return {}
    head = _source(path, after)
    changes = {}
    mentions = 2 if ts or java else 3  # declaration plus one clamp or a guard and its return
    for (owner, method), left in base.methods.items():
        if not left:
            continue
        if java:
            original = _java_clamp(left)
            if not original or original[1:] != (0, 0):
                continue
            name, adjustment = original[0], 0
        elif prior := _clamp(left, ts):
            name, adjustment = prior
        else:
            continue
        if name not in old or name not in new or base.mentions[name] != mentions:
            continue
        limit, declaration = old[name]
        field_owner = owner if java else None
        if (name, declaration, field_owner) not in base.constants or adjustment > (limit if ts else 0):
            continue
        right = head.methods.get((owner, method)) if head else None
        binding = (name, new[name][1], field_owner)
        if (right and right.arg == left.arg and right.body == left.body and not head.shadowed_math
                and (not java or (binding in head.constants and head.mentions[name] == mentions))):
            continue
        change = {"owner": owner, "method": method, "baseline_line": left.line,
                  "line": right.line if right else new[name][1]}
        changes[name] = change
        if (not right or right.arg != left.arg or head.shadowed_math
                or binding not in head.constants):
            continue
        direct = (len(right.body) == 1 and head.mentions[name] == 1
                  and re.fullmatch(rf"return\s+{re.escape(right.arg)}\s*;?", right.body[0]))
        if java:
            # The destination contract may restrict valid inputs. Defer the witness
            # until the caller has selected the matching rule and its section.
            if direct and right.body[0].endswith(";"):
                change["java_return"] = (None, 0, 0)
            elif (capped := _java_clamp(right)) and capped[0] == name and head.mentions[name] == mentions:
                change["java_return"] = (new[name][0], capped[1], capped[2])
            continue
        # In Go, x > cap + k passes through cap + k, while >= passes through one less.
        probe = limit + 1
        if direct:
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
