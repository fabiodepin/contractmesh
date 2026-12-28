"""Extract reviewable observations. Never evaluate source code or copy message literals."""
from __future__ import annotations

import re
from typing import NamedTuple

from .bootstrap_python import CallEvidence, tested_calls
from .python_expressions import limit_returns
from .build_structural_graph import FIELD_SERVICE
from .integer_literals import Assignment
from .java_ranges import clamps
from .limit_values import resolved_assignments
from .referenced_anchors import masked_lines


class Evidence(NamedTuple):
    kind: str
    symbol: str
    line: int


class Candidate(NamedTuple):
    kind: str
    title: str
    evidence: tuple[Evidence | CallEvidence, ...]


# Restrict rendered expressions to identifiers, simple accessors and literal bounds.
_NAME = r"[A-Za-z_]\w{0,79}"
_ACCESS = rf"{_NAME}(?:\(\))?(?:\.{_NAME}(?:\(\))?){{0,4}}"
_NUMBER = r"(?:0|[1-9][0-9]{0,8})"
_VALUE = rf"(?:-?{_NUMBER}|true|false|True|False|null|None)"
_BOUND = r"(?:MIN|MAX)_[A-Z][A-Z0-9_]{0,79}"
_TEST_BOUND = re.compile(rf"(?<![\w.])[A-Z]\w{{0,79}}\.{_BOUND}\b")
_CLAMP = re.compile(
    rf"\bMath\.(?P<op>min|max)\(\s*(?P<inner>Math\.(?:min|max)\(\s*)?(?P<operand>{_ACCESS})"
    rf"(?(inner)\s*,\s*-?\d+\s*\))\s*,\s*(?P<bound>{_BOUND})\s*\)"
)
_GUARD = re.compile(
    rf"^\s*if\s*\(\s*(?P<condition>!?(?P<operand>{_ACCESS})(?:\s*(?:==|!=|<=|>=|<|>)\s*"
    rf"(?P<value>{_VALUE}|{_BOUND}))?)\s*\)\s*\{{?\s*(?P<inline>throw\b.*)?$"
)
_THROW = re.compile(r"^\s*throw\s+new\s+(\w+(?:Exception|Error))\s*\(")
_ANNOTATION = re.compile(r"^\s*@(Min|Max|Size|Positive|PositiveOrZero|NotBlank|NotEmpty)\b(?:\(([^()]*)\))?")
_FIELD = re.compile(rf"^\s*(?:private|public|protected)\s+(?:final\s+)?[\w.<>?\[\]]+\s+({_NAME})\s*[;=]")
_JAVA_TEST = re.compile(rf"\bvoid\s+({_NAME})\s*\(")
_GO_TEST = re.compile(r"^func\s+(Test[A-Z_]\w*)\s*\(\s*\w+\s+\*testing\.T\b")
_PY_TEST = re.compile(r"^\s*(?:async\s+)?def\s+(test_\w+)\s*\(")
_JS_TEST = re.compile(r"^\s*(it|test)\s*\(\s*,\s*(?:async\s*)?\(\s*\)\s*=>\s*\{")
_EQUALS = re.compile(rf"\bassertEquals\(\s*({_VALUE})[Ll]?\s*,\s*({_ACCESS})\s*\)")
_BOOL = re.compile(rf"\bassert(True|False)\(\s*({_ACCESS})\s*\)")
_RAISES = re.compile(r"\b(?:assertThrows|assertRaises|pytest\.raises)\(\s*(\w+)(?:\.class)?\s*[,)]")
_PY_EQUALS = re.compile(rf"\bassertEqual\(\s*({_ACCESS})\s*,\s*({_VALUE})\s*\)")
_PY_ASSERT = re.compile(rf"^\s*assert\s+({_ACCESS})\s*==\s*({_VALUE})\s*$")
_EXPECT = re.compile(rf"\bexpect\(\s*({_ACCESS})\s*\)\.toBe\(\s*({_VALUE})\s*\)")
_GO_FAIL = re.compile(rf"^\s*if\s+({_ACCESS})\s*(!=|==)\s*(nil|-?{_NUMBER}|true|false)\s*\{{\s*$")


def _assertion(line: str) -> str | None:
    if m := _RAISES.search(line):
        return f"exception {m[1]}"
    if m := _EQUALS.search(line):
        return f"{m[2]} == {m[1]}"
    if m := _BOOL.search(line):
        return f"{m[2]} == {m[1].lower()}"
    if m := _PY_EQUALS.search(line) or _PY_ASSERT.match(line) or _EXPECT.search(line):
        return f"{m[1]} == {m[2]}"
    return None


def _test_bodies(path: str, lines: list[str]):
    """Find bounded test bodies in masked source. Skip incomplete blocks."""
    annotated = False
    end = 0
    for first, line in enumerate(lines):
        if first < end:
            continue
        start = None
        if path.endswith(".java"):
            annotated |= bool(re.search(r"@(?:Test|ParameterizedTest|RepeatedTest)\b", line))
            if annotated:
                start = _JAVA_TEST.search(line)
                if start or any(token in line for token in (";", "{", "}")):
                    annotated = False
        elif path.endswith(".go"):
            start = _GO_TEST.match(line)
        elif path.endswith(".py"):
            start = _PY_TEST.match(line)
        elif path.endswith((".ts", ".tsx", ".js")):
            start = _JS_TEST.match(line)
        if not start:
            continue
        if path.endswith(".py"):
            indent = len(line) - len(line.lstrip())
            end = first + 1
            while end < len(lines):
                other = lines[end]
                if other.strip() and len(other) - len(other.lstrip()) <= indent:
                    break
                end += 1
        else:
            depth = 0
            for end in range(first + 1, len(lines) + 1):
                current = lines[end - 1]
                depth += current.count("{") - current.count("}")
                if depth <= 0 and ("{" in current or "}" in current or ";" in current):
                    break
            else:
                break
            if depth or "}" not in current:
                continue
        yield start[1], first, end


def _tests(path: str, lines: list[str], raw: str):
    """Pair each test with concrete expectations in its own body."""
    calls = tested_calls(raw) if path.endswith(".py") else {}
    for name, first, end in _test_bodies(path, lines):
        checks: dict[str, int] = {}
        locations = set()
        for i in range(first, end):
            if path.endswith(".go"):
                guard = _GO_FAIL.match(lines[i])
                if guard and i + 1 < end and re.match(r"\s*\w+\.(?:Fatal|Error)f?\(", lines[i + 1]):
                    # An ordinary failure on err != nil usually checks setup only.
                    if (guard[2], guard[3]) != ("!=", "nil"):
                        op = "!=" if guard[2] == "==" else "=="
                        checks.setdefault(f"{guard[1]} {op} {guard[3]}", i + 1)
            elif expected := _assertion(lines[i]):
                checks.setdefault(expected, i + 1)
                if path.endswith(".py"):
                    locations.add(i + 1)
        observations = calls.get(first + 1, ())
        locations.update(checks.values())
        for call in observations:
            label = f"{call.symbol}({call.argument}) == {call.expected}"
            checks.setdefault(label, call.line)
            locations.add(call.line)
        if checks:
            refs = [Evidence("test", name, first + 1)]
            refs.extend(Evidence("assertion", name, n) for n in sorted(locations))
            refs.extend(observations)
            if path.endswith(".java"):
                refs.extend(Evidence("test_reference", m[0], i + 1)
                            for i in range(first, end) for m in _TEST_BOUND.finditer(lines[i]))
            yield Candidate("test", f"{name} checks " + ", ".join(checks), tuple(refs))


def _constant_refs(limit: Assignment):
    direct = tuple(Evidence("constant", limit.name, n) for n in limit.lines)
    return direct + tuple(Evidence("dependency", name, line) for name, line in limit.dependencies)


def _annotations(lines: list[str], limits: dict):
    """Only bind adjacent annotations to the following Java field."""
    pending = []
    constants = {}
    for i, line in enumerate(lines, 1):
        while m := _ANNOTATION.match(line):
            name, args = m.groups()
            args = args or ""
            if name in ("Min", "Max"):
                if v := re.match(rf"\s*(?:value\s*=\s*)?({_NUMBER})[Ll]?\s*(?:,|$)", args):
                    pending.append((f"@{name}({v[1]})", i))
            elif name == "Size":
                values = []
                for key, val in re.findall(rf"(?:^|,)\s*(min|max)\s*=\s*({_NUMBER}|{_BOUND})\s*(?=,|$)", args):
                    if val.isdigit():
                        values.append((key, val))
                    elif limit := limits.get(val):
                        values.append((key, limit.value))
                        constants[val] = limit
                if values:
                    pending.append(("@Size(" + ", ".join(f"{k}={v}" for k, v in values) + ")", i))
            else:
                pending.append(("@" + name, i))
            line = line[m.end():]
        if not line.strip():
            continue
        if pending and (field := _FIELD.match(line)):
            rules = ", ".join(label for label, _ in pending)
            refs = [Evidence("validation", field[1], n) for _, n in pending]
            refs.append(Evidence("field", field[1], i))
            for limit in constants.values():
                refs.extend(_constant_refs(limit))
            yield Candidate("validation", f"{field[1]} declares {rules}", tuple(refs))
        pending.clear()
        constants.clear()


def _implementation(path: str, lines: list[str], symbol: str | None, services: set[str], raw: str):
    limits = {}
    for entry in resolved_assignments(path, lines, source=raw):
        if re.fullmatch(_BOUND, entry.name):
            usable = entry.constant and entry.value is not None and entry.name not in limits
            limits[entry.name] = entry if usable else None
    used = set()
    if path.endswith(".py") and limits:
        caps = {name: (entry.value, entry.lines[0]) for name, entry in limits.items()
                if entry and name.startswith("MAX_")}
        for (owner, method), site in limit_returns(raw, caps).items():
            if site.rounding:
                continue
            entry = limits[site.name]
            used.add(site.name)
            yield Candidate("limit", f"{site.name} ({entry.value}) caps {owner}.{method}",
                            (*_constant_refs(entry), Evidence("clamp", f"{owner}.{method}", site.line)))
    if path.endswith(".java"):
        for candidate in _annotations(lines, limits):
            used.update(e.symbol for e in candidate.evidence if e.kind == "constant")
            yield candidate
    if symbol is None:
        return
    intervals = dict(clamps(lines, range(1, len(lines) + 1))) if path.endswith(".java") else {}
    for i, line in enumerate(lines, 1):
        if interval := intervals.get(i):
            ends = (interval.lower, interval.upper)
            names = dict.fromkeys(token for token in ends if not token.isdecimal())
            if any(not limits.get(name) for name in names):
                continue
            low, high = (int(t) if t.isdecimal() else limits[t].value for t in ends)
            if low > high:
                continue
            refs = [ref for name in names for ref in _constant_refs(limits[name])]
            refs.append(Evidence("clamp", interval.parameter, i))
            used.update(names)
            yield Candidate("limit", f"The result for {interval.parameter} ranges from {low} to {high}", tuple(refs))
            continue
        if m := _CLAMP.search(line):
            name = m["bound"]
            limit = limits.get(name)
            if limit and (m["op"], name[:3]) in (("min", "MAX"), ("max", "MIN")):
                bound = "upper" if m["op"] == "min" else "lower"
                title = f"{name} ({limit.value}) is the {bound} bound for {m['operand']}"
                yield Candidate("limit", title,
                                (*_constant_refs(limit), Evidence("clamp", name, i)))
                used.add(name)
        if not (guard := _GUARD.match(line)):
            continue
        throw_line = i if guard["inline"] else i + 1
        if throw_line > len(lines):
            continue
        exc = _THROW.match(guard["inline"] or lines[i])
        if not exc or exc[1] in ("RuntimeException", "IOException", "AssertionError"):
            continue
        operand = guard["operand"].rsplit(".", 1)[-1].removesuffix("()")
        refs = [Evidence("guard", operand, i), Evidence("exception", exc[1], throw_line)]
        condition = guard["condition"]
        name = guard["value"]
        if limit := limits.get(name):
            condition += f" ({name} = {limit.value})"
            refs.extend(_constant_refs(limit))
            used.add(name)
        yield Candidate("guard", f"{condition} triggers {exc[1]}", tuple(refs))

    for name, limit in limits.items():
        if limit and name not in used:
            yield Candidate("declaration", f"{name} declares {limit.value} (usage unverified)",
                            _constant_refs(limit))
    if services and path.endswith(".java"):
        marker = next((i for i, line in enumerate(lines, 1)
                       if re.search(r"@(?:Rest)?Controller\b", line)), None)
        if marker:
            fields = []
            source = "\n".join(lines)
            for m in FIELD_SERVICE.finditer(source):
                group = 1 if m[1] else 3
                if m[group] in services:
                    fields.append(Evidence("service", m[group], 1 + source.count("\n", 0, m.start(group))))
            if fields:
                yield Candidate("http_surface", f"{symbol} declares service dependencies",
                                (Evidence("controller", symbol, marker), *fields))


def extract(path: str, raw: str, symbol: str | None, is_test: bool, services: set[str]):
    """Keep source positions and strip literals before recognizing any rule."""
    if not is_test:
        annotations = ("@Size", "@Min", "@Max", "@Positive", "@NotBlank", "@NotEmpty")
        markers = annotations + ("MIN_", "MAX_", "throw", "@Controller", "@RestController")
        if path.endswith(".java"):
            markers += ("Math.min(",)
        if not any(marker in raw for marker in (annotations if symbol is None else markers)):
            return
    lines = masked_lines(path, raw)
    if is_test:
        yield from _tests(path, lines, raw)
    else:
        yield from _implementation(path, lines, symbol, services, raw)
