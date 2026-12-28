"""Check changed methods that previously capped a single numeric argument."""
from __future__ import annotations

import re
from collections import Counter
from typing import NamedTuple

from .integer_literals import go_declarations, integer_expression
from .python_expressions import limit_returns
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
_JAVA_ARG = re.compile(
    rf"\s*(?:final\s+)?int\s+({_NAME})(?:\s*,\s*(?:final\s+)?boolean\s+({_NAME}))?\s*\)\s*\{{"
)
_BONUS = re.compile(
    rf"(?:final\s+)?int\s+({_NAME})\s*=\s*({_NAME})\s*\?\s*({_NUMBER})\s*:\s*({_NUMBER})\s*;"
)
_SELECT = re.compile(rf"({_NAME})\s*===\s*({_NUMBER})\s*\?\s*({_NAME})\s*:\s*({_NAME})")
_JAVA_RETURN = re.compile(
    rf"return\s+Math\.min\(\s*({_NAME})(?:\s*\+\s*({_NUMBER}))?\s*,\s*"
    rf"({_NAME})(?:\s*\+\s*({_NUMBER}))?\s*\)(?:\s*\+\s*({_NUMBER}))?\s*;"
)
_OPERAND = rf"({_NAME})(?:\s*([+-])\s*({_NUMBER}))?"
_MIN = re.compile(rf"Math\.min\(\s*{_OPERAND}\s*,\s*{_OPERAND}\s*\)")
_LOCAL = re.compile(rf"const\s+({_NAME})\s*(?::\s*number\s*)?=\s*(.+)")
_EARLY = re.compile(rf"if\s+({_NAME})\s*==\s*({_NUMBER})\s*\{{\s*return\s+\1\s*;?\s*\}}\s+")
_FLOOR = re.compile(rf"Math\.max\(\s*({_NUMBER})\s*,\s*(Math\.min\(.+\))\s*\)")
_GUARD = re.compile(
    rf"if\s+({_NAME})\s*(>=?)\s*({_BOUND})(?:\s*\+\s*({_NUMBER}))?\s*"
    r"\{\s*return\s+\3\s*;?\s*\}\s*return\s+\1;?"
)


_GROUP_GUARD = re.compile(
    rf"if\s+(?:({_NAME})|\(\s*({_NAME})\s*\+\s*({_NUMBER})\s*\))\s*/\s*({_NUMBER})"
    rf"\s*(>=?)\s*({_BOUND})\s*/\s*\4\s*\{{\s*return\s+\6\s*;?\s*\}}\s*return\s+({_NAME})\s*;?"
)


class _Method(NamedTuple):
    arg: str
    line: int
    body: tuple[str, ...]
    lines: tuple[int, ...]
    flag: str | None = None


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
    lines = []
    start = 0
    depth = 0
    source_lines = code.split("\n")
    if go:
        # The guard accepts an int argument and must also return an int.
        constants.update((d.name, d.line, None) for d in go_declarations(source_lines)
                         if d.constant and d.kind in (None, "int"))
    for number, raw in enumerate(source_lines, 1):
        line = raw.strip()
        if not line:
            continue
        if depth == 0:
            if ts and (declaration := _CONST.match(line)):
                constants.add((declaration[1], number, None))
            if ts or java:
                header = (_JAVA_CLASS if java else _CLASS).fullmatch(line)
                owner = header[1] if header else None
        signature = None
        flag = None
        if java and depth == 1 and owner:
            if declaration := _JAVA_FIELD.match(line):
                constants.add((declaration[1], number, owner))
            if method := _JAVA_METHOD.match(line):
                java_methods[owner, method[1]] += 1
                if arg := _JAVA_ARG.fullmatch(line, method.end()):
                    signature = (owner, method[1], arg[1])
                    flag = arg[2]
        elif ts and depth == 1 and owner and (m := _TS.fullmatch(line)):
            signature = (owner, m[1], m[2])
        elif go and depth == 0 and (m := _GO.fullmatch(line)):
            signature = m.groups()
        if signature:
            active = (*signature, flag)
            body.clear()
            lines.clear()
            start = number
        depth += line.count("{") - line.count("}")
        if active and not signature:
            if depth == method_depth:
                cls, method, arg, boolean = active
                key = cls, method
                methods[key] = (_Method(arg, start, tuple(body), tuple(lines), boolean)
                                if key not in methods and line == "}" else None)
                active = None
            else:
                if not body:
                    start = number
                body.append(line)
                lines.append(number)
        if depth < 0:
            return None
    if depth or active:
        return None
    for key, count in java_methods.items():
        if count > 1:
            methods[key] = None
    shadowed = (ts or java) and bool(re.search(r"\bMath\b(?!\.(?:min|max)\s*\()", code))
    if java and re.search(r"\bimport\s+[^;]+\.\*\s*;", code):
        shadowed = True
    return _Source(methods, constants, Counter(re.findall(r"\b[A-Z][A-Z0-9_]+\b", code)), shadowed)


class _TsClamp(NamedTuple):
    name: str
    offset: int
    floor: int
    bypass: bool
    exception: int | None = None


def _ts_clamp(method: _Method) -> _TsClamp | None:
    """Accept a direct return or one immutable local followed by its only use."""
    if len(method.body) not in (1, 2) or any(len(line) > 1024 for line in method.body):
        return None
    ret = re.fullmatch(r"return\s+(.+)", method.body[-1].removesuffix(";").rstrip())
    if not ret:
        return None
    expression = ret[1]
    local = None
    exception = None
    if len(method.body) == 2:
        local = _LOCAL.fullmatch(method.body[0].removesuffix(";").rstrip())
        if not local or local[1] in {method.arg, "Math"}:
            return None
        if selected := _SELECT.fullmatch(expression):
            if selected[1] != method.arg or selected[3] != method.arg or selected[4] != local[1]:
                return None
            exception = int(selected[2])
        elif expression not in {local[1], method.arg}:
            return None
        expression = local[2]
    floor = _FLOOR.fullmatch(expression)
    pair = _MIN.fullmatch(floor[2] if floor else expression)
    if not pair:
        return None
    left, op, amount, right, other_op, other_amount = pair.groups()
    if left == method.arg and not op:
        bound, op, amount = right, other_op, other_amount
    elif right == method.arg and not other_op:
        bound = left
    else:
        return None
    if bound == method.arg or (local and bound == local[1]):
        return None
    offset = int(amount or 0) * (-1 if op == "-" else 1)
    return _TsClamp(bound, offset, int(floor[1]) if floor else 0, ret[1] == method.arg, exception)


def typescript_limit_shape(text: str, name: str, line: int):
    """Normalize just the module const and its unique, direct Math.min read."""
    source = _source("module.ts", text)
    if (not source or source.shadowed_math or source.mentions[name] != 2
            or (name, line, None) not in source.constants):
        return None
    raw = text.split("\n")
    declaration = re.fullmatch(
        rf"(\s*(?:export\s+)?const\s+){name}(\s*(?::\s*number\s*)?=\s*)([^;]+?)(;?\s*)", raw[line - 1])
    if not declaration or integer_expression("module.ts", declaration[3].strip()) is None:
        return None
    for (owner, method), body in source.methods.items():
        if not body or body.line <= line or len(body.body) != 1:
            continue
        clamp = _ts_clamp(body)
        if not clamp or clamp.name != name or clamp.offset or clamp.floor:
            continue
        read = raw[body.line - 1]
        if read.count(name) != 1:
            return None
        raw[line - 1] = declaration[1] + "<limit>" + declaration[2] + "<value>" + declaration[4]
        raw[body.line - 1] = read.replace(name, "<limit>")
        return "\n".join(raw), [body.line], owner, method
    return None


class _GoGuard(NamedTuple):
    name: str
    offset: int
    line: int
    early: tuple[tuple[int, int], ...]
    divisor: int = 1
    shift: int = 0

    def threshold(self, cap: int) -> int:
        # The final admitted quotient q covers inputs through (q + 1) * d - 1.
        quotient = cap // self.divisor + self.offset
        return (quotient + 1) * self.divisor - 1 - self.shift


def _go_guard(method: _Method) -> _GoGuard | None:
    """Collect exact input exceptions before the final guard, in source order."""
    if not method.body or len(method.body) > 16 or any(len(line) > 1024 for line in method.body):
        return None
    body = "\n".join(method.body)
    early = {}
    pos = 0
    while match := _EARLY.match(body, pos):
        if match[1] != method.arg or len(early) >= 4:
            return None
        # Keep the first reachable branch and its line, even after blank lines.
        early.setdefault(int(match[2]), method.lines[body.count("\n", 0, pos)])
        pos = match.end()
    line = method.lines[body.count("\n", 0, pos)]
    if groups := _GROUP_GUARD.fullmatch(body, pos):
        arg, shifted, adjustment, divisor, op, name, returned = groups.groups()
        if (not int(divisor) or (arg or shifted) != method.arg or returned != method.arg
                or name == method.arg):
            return None
        return _GoGuard(name, -int(op == ">="), line, tuple(early.items()), int(divisor), int(adjustment or 0))
    guard = _GUARD.fullmatch(body, pos)
    if not guard or guard[1] != method.arg or guard[3] == method.arg:
        return None
    # x > cap + k passes through cap + k, while >= passes through one less.
    offset = int(guard[4] or 0) - (guard[2] == ">=")
    return _GoGuard(guard[3], offset, line, tuple(early.items()))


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


class _Return(NamedTuple):
    cap: int | None
    inside: int = 0
    outside: int = 0
    floor: int = 0
    passthrough: int | None = None
    early: tuple[tuple[int, int], ...] = ()
    round_input: int = 1
    round_result: int = 1

    def at(self, value: int) -> int:
        if self.cap is None:
            return value
        if self.passthrough is not None:
            return value if value <= self.passthrough else self.cap
        rounded = (value + self.round_input - 1) // self.round_input * self.round_input
        result = max(self.floor, min(rounded + self.inside, self.cap) + self.outside)
        return (result + self.round_result - 1) // self.round_result * self.round_result


def _domain(result: dict, ranges: dict) -> tuple[int, int | None] | None:
    """Record the input evidence for both named and inlined clamps."""
    if not ranges:
        return 0, None
    if len(ranges) != 1 or None in ranges:
        result["input_range_lines"] = sorted(set(ranges.values()))
        return None
    (low, high), line = next(iter(ranges.items()))
    result["input_range"] = {"min": low, "max": high, "line": line}
    return low, high


def check_inline(inline: dict, limit: int, ranges: dict) -> dict:
    """Test the extremum reachable through a Java literal clamp."""
    if inline["rule"] == "upper_bound":
        return check_return({**inline, "return_check": _Return(inline["value"])}, limit, ranges)
    result = inline.copy()
    domain = _domain(result, ranges)
    if domain is not None:
        result["potential_conflict"] = max(domain[0], inline["value"]) < limit
    return result


def check_return(use: dict, limit: int, ranges: dict) -> dict:
    """Choose a witness only within the range of the linked decision section."""
    result = use.copy()
    formula = result.pop("return_check")
    # Java can add to a capped result. In that case the limit itself
    # can already witness the increase, even for an unchanged constant.
    probe = limit if formula.outside and formula.cap is not None and formula.cap <= limit else limit + 1
    domain = _domain(result, ranges)
    if domain is None:
        return result
    low, high = domain
    if high is not None:
        probe = min(max(probe, low), high)
    # The regular path is capped or passes the input through up to a
    # threshold. Equality branches can bypass that threshold at isolated inputs.
    result["potential_conflict"] = False
    exceptions = dict(formula.early)
    for value in (probe, *exceptions):
        if value < low or (high is not None and value > high):
            continue
        returned = value if value in exceptions else formula.at(value)
        if returned > limit:
            result["potential_conflict"] = True
            result["line"] = exceptions.get(value, result["line"])
            result["counterexample"] = {"input": value, "returned": returned}
            if "condition" in result:
                result["counterexample"]["condition"] = result["condition"]
            break
    return result


def changed_return_reads(path: str, before: str, after: str, names: set[str]) -> dict:
    """Cite changed reads of a limit when the return cannot be evaluated.

    This is only a coverage signal. A textual read cannot establish the
    binding of a name, a method's semantics or a contract violation.
    """
    if not names or not path.endswith((".java", ".py")):
        return {}

    def reads(text):
        if len(text) > 512_000 or text.count("\n") >= 10_000 or "\ufffd" in text:
            return {}
        code = mask_source(path, text)
        owners = re.findall(rf"\bclass\s+({_NAME})\b", code)
        if len(owners) != 1:
            return {}
        result = {}
        for number, line in enumerate(code.split("\n"), 1):
            if len(line) > 1024 or not re.match(r"\s*return\b", line):
                continue
            tokens = tuple(re.findall(r"\w+|\S", line))
            for name in names.intersection(tokens):
                result[name] = (owners[0], number, tokens) if name not in result else None
        return result

    previous = reads(before)
    current = reads(after) if previous else {}
    changes = {}
    for name, left in previous.items():
        right = current.get(name)
        if left and right and left[0] == right[0] and left[2] != right[2]:
            changes[name] = {"owner": left[0], "baseline_line": left[1], "line": right[1]}
    return changes


def _local_cap(left: _Method, right: _Method, name: str) -> int | None:
    """Prove that one immutable local now supplies the same return's bound."""
    if (left.arg != right.arg or len(left.body) != 1 or len(right.body) != 2
            or left.body[0] != right.body[1] or len(right.body[0]) > 1024):
        return None
    local = _LOCAL.fullmatch(right.body[0].removesuffix(";").rstrip())
    if not local or local[1] != name:
        return None
    return integer_expression("method.ts", local[2].strip())


def _conditional_bonus(method: _Method, name: str, cap: int) -> dict | None:
    """A nonnegative addition is monotone on either side of the clamp."""
    if not method.flag or len(method.body) != 2 or any(len(line) > 1024 for line in method.body):
        return None
    assignment = _BONUS.fullmatch(method.body[0])
    if not assignment:
        return None
    local, flag, yes, no = assignment.groups()
    if flag != method.flag or len({name, local, flag, method.arg, "Math"}) != 5:
        return None
    # The larger branch attains the maximum for every input. Require one
    # standalone read after '+', so the local cannot act as another bound.
    chosen = int(yes) >= int(no)
    amount = yes if chosen else no
    expression, count = re.subn(rf"\+\s*{local}\b", "+ " + amount, method.body[1])
    if count != 1:
        return None
    clamp = _java_clamp(method._replace(body=(expression,)))
    if not clamp or clamp[0] != name:
        return None
    return {"condition": {flag: chosen}, "binding_line": method.line, "line": method.lines[1],
            "return_check": _Return(cap, clamp[1], clamp[2])}


def _python_changes(before: str, after: str, old: dict, new: dict) -> dict:
    # Match by method because removing the cap also removes the read of the constant.
    baseline = {key: site for key, site in limit_returns(before, old).items()
                if not site.rounding and site.name in new}
    current = limit_returns(after, new, baseline) if baseline else {}
    changes = {}
    for key, original in baseline.items():
        owner, method = key
        name = original.name
        site = current.get(key)
        if site and site.kind == "clamp" and not site.rounding:
            continue
        change = {"owner": owner, "method": method, "baseline_line": original.line,
                  "line": site.line if site else new[name][1]}
        changes[name] = change
        if site and site.kind == "direct":
            change["return_check"] = _Return(None)
        elif site and site.rounding:
            position, step = site.rounding
            change["rounding"] = {"position": position, "multiple": step}
            change["return_check"] = _Return(new[name][0], round_input=step if position == "input" else 1,
                                             round_result=step if position == "result" else 1)
    return changes


def enforcement_changes(path: str, before: str, after: str, old: dict, new: dict) -> dict:
    """Match a unique, previously enforced module constant to the same method in the PR."""
    if path.endswith(".py") and old and new:
        return _python_changes(before, after, old, new)
    ts = path.endswith(".ts")
    if not old or not path.endswith((".ts", ".go", ".java")):
        return {}
    java = path.endswith(".java")
    base = _source(path, before)
    if not base or base.shadowed_math:
        return {}
    head = _source(path, after)
    # Only a duplicate hiding an unchanged module declaration can be a local shadow.
    unchanged = set()
    if ts and head and old.keys() - new.keys():
        pairs = zip(before.split("\n"), after.split("\n"))
        unchanged = {n for n, (a, b) in enumerate(pairs, 1) if a == b}
    changes = {}
    mentions = 2 if ts or java else 3  # declaration plus one clamp or a guard and its return
    for (owner, method), left in base.methods.items():
        if not left:
            continue
        floor = 0
        if java:
            original = _java_clamp(left)
            if not original or original[1:] != (0, 0):
                continue
            name = original[0]
        elif ts:
            prior = _ts_clamp(left)
            if not prior or prior.bypass or prior.offset or prior.exception is not None:
                continue
            name, floor = prior.name, prior.floor
        else:
            guard = _go_guard(left)
            if not guard or guard.offset > 0 or guard.early or guard.divisor != 1 or guard.shift:
                continue
            name = guard.name
        if name not in old or base.mentions[name] != mentions:
            continue
        limit, declaration = old[name]
        field_owner = owner if java else None
        if (name, declaration, field_owner) not in base.constants or floor > limit:
            continue
        right = head.methods.get((owner, method)) if head else None
        if name not in new:
            # The file-wide reader deliberately declines duplicate names. Resolve
            # only a new method-local binding above an otherwise unchanged read.
            if (ts and right and not head.shadowed_math and head.mentions[name] == 3
                    and declaration in unchanged and (name, declaration, None) in head.constants):
                value = _local_cap(left, right, name)
                if value is not None:
                    changes[name] = {"owner": owner, "method": method, "baseline_line": left.line,
                                     "line": right.lines[-1], "declaration_line": declaration,
                                     "binding_scope": "local", "binding_line": right.line,
                                     "binding_value": value, "return_check": _Return(value, floor=floor)}
            continue
        binding = (name, new[name][1], field_owner)
        if (right and right.arg == left.arg and right.flag == left.flag and not head.shadowed_math
                and (not java or (binding in head.constants and head.mentions[name] == mentions))
                and (right.body == left.body or left.flag and
                     re.findall(r"\w+|\S", " ".join(left.body)) == re.findall(r"\w+|\S", " ".join(right.body)))):
            continue
        change = {"owner": owner, "method": method, "baseline_line": left.line,
                  "line": right.line if right else new[name][1]}
        changes[name] = change
        if (not right or right.arg != left.arg or right.flag != left.flag or head.shadowed_math
                or binding not in head.constants):
            continue
        if java and right.flag:
            if head.mentions[name] == mentions and (bonus := _conditional_bonus(right, name, new[name][0])):
                change.update(bonus)
            continue
        direct = (len(right.body) == 1 and head.mentions[name] == 1
                  and re.fullmatch(rf"return\s+{re.escape(right.arg)}\s*;?", right.body[0]))
        if direct and (not java or right.body[0].endswith(";")):
            change["return_check"] = _Return(None)
        elif head.mentions[name] != mentions:
            continue
        elif java:
            if (capped := _java_clamp(right)) and capped[0] == name:
                change["return_check"] = _Return(new[name][0], capped[1], capped[2])
        elif ts:
            cap = _ts_clamp(right)
            if not cap or cap.name != name:
                continue
            if len(right.body) == 2:
                change.update(binding_line=right.line, line=right.lines[-1])
            effective = new[name][0] + cap.offset
            if effective >= 0:
                early = ((cap.exception, change["line"]),) if cap.exception is not None else ()
                change["return_check"] = _Return(None if cap.bypass else effective, floor=cap.floor, early=early)
        elif (guard := _go_guard(right)) and guard.name == name:
            value = new[name][0]
            change["line"] = guard.line
            if guard.divisor != 1 or guard.shift:
                change["division"] = {"divisor": guard.divisor, "shift": guard.shift}
            change["return_check"] = _Return(value, passthrough=guard.threshold(value), early=guard.early)
    return changes
