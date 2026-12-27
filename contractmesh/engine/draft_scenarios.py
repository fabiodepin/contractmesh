"""Bind structured or narrowly worded draft examples to a fully cited implementation."""
from __future__ import annotations

import ast
import json
import re
from typing import NamedTuple

from .draft_examples import NUMBER, OPERAND, PREDICATES, cited_value, guard_outcome, guards, python_function
from .source_mask import mask_source

_NAME = r"[A-Za-z_]\w{0,79}"
_JAVA_FIELD = re.compile(rf"(?:(?:public|protected|private|static|final)\s+)*int\s+({_NAME})\s*=")
_TS_CONST = re.compile(rf"(?:export\s+)?const\s+({_NAME})(?:\s*:\s*number)?\s*=")
_MAX = 999_999_999


class Scenario(NamedTuple):
    method: str | None
    arguments: dict
    expected: int | str
    unit: str | None = None

    def describe(self) -> str:
        args = ", ".join(f"{name}={json.dumps(value, ensure_ascii=False)}"
                         for name, value in sorted(self.arguments.items()))
        return f"{self.method}({args}) → {self.expected}"


def parse_scenario(data: dict) -> Scenario:
    """No expressions, source paths, supplied verdicts or implicit type conversions."""
    if not isinstance(data, dict) or set(data) != {"method", "arguments", "expected"}:
        raise ValueError("A scenario requires method, arguments and expected")

    def name(key):
        return isinstance(key, str) and re.fullmatch(_NAME, key)

    def integer(value):
        return type(value) is int and 0 <= value <= _MAX

    args, expected = data["arguments"], data["expected"]
    if not name(data["method"]) or not isinstance(args, dict) or not 1 <= len(args) <= 2:
        raise ValueError("Use a method name and one or two named arguments")
    for key, value in args.items():
        literal = isinstance(value, str) and len(value) <= 256 and value.isprintable()
        if not name(key) or not (integer(value) or type(value) is bool or literal):
            raise ValueError("Use named integer, boolean or short printable string arguments")
    if not integer(expected) and expected not in ("accepted", "rejected"):
        raise ValueError("Expected outcome must be an integer, accepted or rejected")
    return Scenario(data["method"], args, expected)


# Prose identifies the operation and each input role. Method identifiers keep
# their original case. An agent can supply names directly for other domains.
_GROUP = re.compile(rf"A group of ({NUMBER}) (non-)?({_NAME}) ({_NAME}) (can|cannot) ({_NAME})", re.I)
_RUN = re.compile(rf"A (?:print )?run of ({NUMBER}) ({_NAME}) (succeeds|fails)", re.I)
_BILL = re.compile(rf"A ({NUMBER})-minute {_NAME} is billed as ({NUMBER}) blocks?", re.I)
_ADD = re.compile(rf"With ({NUMBER}) ({_NAME}) ({_NAME}), ({_NAME}) (accepts|rejects) ({NUMBER}) more", re.I)
_RESIDUAL = re.compile(rf"With ({NUMBER}) slots used, ({_NAME}) returns ({NUMBER}) for a request of ({NUMBER})", re.I)
_FARE = re.compile(rf"(?:A tarifa de ({NUMBER}) viagens é ({NUMBER})|The fare for ({NUMBER}) rides is ({NUMBER}))", re.I)


def from_text(path: str, text: str, claim) -> Scenario | None:
    text = text.strip().removesuffix(".")
    if path.endswith(".java"):
        if claim and claim[0] == "string_literal":
            field = claim[1].removesuffix(".length()")
            return Scenario(None, {field: claim[4]}, "accepted" if claim[2] == "pass" else "rejected")
        if m := _GROUP.fullmatch(text):
            return Scenario(m[6], {m[4]: int(m[1]), m[3]: not m[2]}, "accepted" if m[5].lower() == "can" else "rejected")
        if m := _RUN.fullmatch(text):
            return Scenario("run", {m[2]: int(m[1])}, "accepted" if m[3].lower() == "succeeds" else "rejected")
        if m := _BILL.fullmatch(text):
            return Scenario("bill", {"minutes": int(m[1])}, int(m[2]))
    elif path.endswith(".ts"):
        if m := _ADD.fullmatch(text):
            outcome = "accepted" if m[5].lower() == "accepts" else "rejected"
            return Scenario(m[4], {m[2]: int(m[1]), "incoming": int(m[6])}, outcome, m[3])
        if m := _RESIDUAL.fullmatch(text):
            return Scenario(m[2], {"used": int(m[1]), "requested": int(m[4])}, int(m[3]))
    elif path.endswith(".py") and (m := _FARE.fullmatch(text)):
        return Scenario("fare", {"rides": int(m[1] or m[3])}, int(m[2] or m[4]))
    return None


_JAVA = re.compile(
    rf"\s*(?:(?:public|protected|private|static|final)\s+)*(void|int)\s+({_NAME})\s*\(\s*"
    rf"(?:final\s+)?(int|(?:java\.lang\.)?String)\s+({_NAME})"
    rf"(?:\s*,\s*(?:final\s+)?boolean\s+({_NAME}))?\s*\)\s*\{{\s*"
)
_DIVIDE = re.compile(rf"return\s+\(\s*({_NAME})\s*\+\s*({OPERAND})\s*\)\s*/\s*({OPERAND})\s*;")
_STRING_IF = re.compile(r"if\s*\((.{1,256})\)\s*(\{)?\s*(throw\b.*)?")
_MEASURE = re.compile(
    rf"({_NAME})\.(length\(\)|codePointCount\(\s*0\s*,\s*\1\.length\(\)\s*\))"
    rf"\s*(>=|<=|>|<|==|!=)\s*({OPERAND})"
)
_SHADOW_STRING = re.compile(r"\b(?:class|record|interface|enum)\s+String\b|\bimport\s+(?!java\.lang\.)[\w.]+\.String\s*;")
_TS = re.compile(
    rf"\s*(?:(?:public|protected|private|static)\s+)*({_NAME})\s*\(\s*({_NAME})\s*:\s*number\s*,"
    rf"\s*({_NAME})\s*:\s*number\s*\)\s*(?::\s*(void|number)\s*)?\{{\s*"
)
_SUM = re.compile(rf"({_NAME})\s*\+\s*({_NAME})\s*(>=|<=|>|<|==|!=)\s*({OPERAND})")
_TS_THROW = re.compile(rf"throw\s+new\s+{_NAME}\s*\(\s*\)\s*;?")
_MIN = re.compile(rf"return\s+Math\.min\(\s*({_NAME})\s*,\s*({OPERAND})\s*-\s*({_NAME})\s*\)\s*;?")


def _single_return(lines, start, pattern, cited, used):
    body = [(i, lines[i - 1].strip()) for i in range(start + 1, min(len(lines), start + 64) + 1)
            if lines[i - 1].strip()]
    if len(body) < 2 or body[1][1] != "}" or body[0][0] not in cited:
        return None
    used.add(body[0][0])
    return pattern.fullmatch(body[0][1])


def _string(case, lines, start, signature, cited, read, used):
    field, literal = next(iter(case.arguments.items()))
    if type(literal) is not str or signature[5] or signature[1] != "void":
        return None
    if signature[3] == "String" and any(_SHADOW_STRING.search(line) for line in lines):
        return None
    checks = guards(lines, start, cited, condition_pattern=_STRING_IF)
    if not checks or len(checks) != 1:
        return None
    condition, first, last = checks[0]
    measure = _MEASURE.fullmatch(condition)
    if not measure or measure[1] != field:
        return None
    points = measure[2].startswith("codePointCount")
    if not points and case.method is None:
        # Keep the existing rejection-only policy for ordinary length prose.
        return None
    limit = read(measure[4])
    if limit is None:
        return None
    used.update((first, last))
    units = len(literal.encode("utf-16-le")) // 2
    actual = len(literal) if points else units
    rejected = PREDICATES[measure[3]](actual, limit)
    result = {"outcome": "rejected" if rejected else "accepted", "utf16_units": units}
    if points:
        result["code_points"] = actual
    if rejected:
        result["rejected_at"] = f"S1:{first}"
    return result


def _java(case, lines, cited, read, used, structured):
    args = case.arguments
    methods = [(n, m) for n, line in enumerate(lines, 1) if (m := _JAVA.fullmatch(line))
               and (m[2] == case.method if case.method else m[4] in args and m[3].endswith("String"))]
    if len(methods) != 1:
        return None
    start, signature = methods[0]
    returns, name, kind, param, flag = signature.groups()
    if set(args) != ({param, flag} if flag else {param}) or flag == param:
        return None
    if start in cited:
        used.add(start)
    elif structured or returns == "int":
        return None
    if kind.endswith("String"):
        result = _string(case, lines, start, signature, cited, read, used)
    elif type(args[param]) is not int or (flag and type(args[flag]) is not bool):
        return None
    elif returns == "void":
        result = guard_outcome(args[param], param, args.get(flag), flag, guards(lines, start, cited), read, used)
    else:
        expr = _single_return(lines, start, _DIVIDE, cited, used)
        if flag or not expr or expr[1] != param:
            return None
        offset, divisor = read(expr[2]), read(expr[3])
        if offset is None or not divisor:
            return None
        # Each addend is bounded to nine digits, so Java int cannot overflow.
        result = {"returned": (args[param] + offset) // divisor, "offset": offset, "divisor": divisor}
    return (start, {"method": name, **result}) if result else None


def _typescript(case, lines, cited, read, used):
    methods = [(n, m) for n, line in enumerate(lines, 1) if (m := _TS.fullmatch(line)) and m[1] == case.method]
    if len(methods) != 1:
        return None
    start, signature = methods[0]
    name, first, second, returns = signature.groups()
    args = case.arguments
    if (start not in cited or first == second or set(args) != {first, second}
            or any(type(a) is not int for a in args.values())):
        return None
    used.add(start)
    if type(case.expected) is int:
        expr = _single_return(lines, start, _MIN, cited, used)
        if (not expr or returns == "void" or {expr[1], expr[3]} != set(args)
                or any(re.search(r"\bMath\b(?!\.min\()", line) for line in lines)):
            return None
        cap = read(expr[2])
        if cap is None or cap < args[expr[3]]:
            return None
        remaining = cap - args[expr[3]]
        return start, {"method": name, "remaining": remaining, "returned": min(args[expr[1]], remaining)}
    checks = guards(lines, start, cited, throw_pattern=_TS_THROW)
    if returns == "number" or not checks or len(checks) != 1:
        return None
    condition, guard, thrown = checks[0]
    match = _SUM.fullmatch(condition)
    if not match or {match[1], match[2]} != set(args):
        return None
    if case.unit and match[4] != "MAX_" + case.unit.upper():
        return None
    limit = read(match[4])
    if limit is None:
        return None
    used.update((guard, thrown))
    total = args[first] + args[second]
    result = {"method": name, "total": total, "outcome": "accepted"}
    if PREDICATES[match[3]](total, limit):
        result.update(outcome="rejected", rejected_at=f"S1:{guard}")
    return start, result


def _call(node, name):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name
            and not node.keywords and len(node.args) == 2)


def _python(case, source, cited, read, used):
    match = python_function(source, {case.method}, {"min", "max"}, read)
    if not match or len(case.arguments) != 1:
        return None
    fn, bound = match
    param, count = next(iter(case.arguments.items()))
    if (type(count) is not int or fn.args.args[-1].arg != param or len(fn.body) != 1
            or not isinstance(fn.body[0], ast.Return) or fn.lineno == fn.body[0].lineno
            or fn.end_lineno != fn.body[0].lineno or not {fn.lineno, fn.end_lineno} <= cited):
        return None
    call = fn.body[0].value
    if not _call(call, "min"):
        return None
    product, cap = call.args
    if not isinstance(product, ast.BinOp) or not isinstance(product.op, ast.Mult) or not _call(product.left, "max"):
        return None
    zero, diff = product.left.args
    if (bound(zero) != 0 or not isinstance(diff, ast.BinOp) or not isinstance(diff.op, ast.Sub)
            or not isinstance(diff.left, ast.Name) or diff.left.id != param):
        return None
    free, rate, ceiling = bound(diff.right), bound(product.right), bound(cap)
    if free is None or rate is None or ceiling is None:
        return None
    used.update((fn.lineno, fn.end_lineno))
    charged = max(0, count - free)
    return {"method": fn.name, "charged": charged, "rate": rate, "maximum": ceiling,
            "returned": min(charged * rate, ceiling)}


def _bindings_match(lines, java, start, name, constants):
    """Count overloads too. A same-named field in a sibling class is not evidence."""
    declaration = re.compile(rf"(?:{_NAME}\s+){{0,6}}{re.escape(name)}\s*\(")
    stack, owners = [], {}
    for n, raw in enumerate(lines, 1):
        line = raw.strip()
        if n != start and declaration.match(line):
            return False
        if n == start or n in constants:
            owners[n] = tuple(stack)
        for brace in re.finditer(r"[{}]", line):
            if brace[0] == "{":
                stack.append(n)
            elif not stack:
                return False
            else:
                stack.pop()
    # Nested classes and closures may capture a parameter instead of the cited field.
    if stack or len(owners[start]) != 1:
        return False
    for n, token in constants.items():
        line = lines[n - 1].strip()
        match = (_JAVA_FIELD if java else _TS_CONST).match(line)
        if not match or match[1] != token or owners[n] != (owners[start] if java else ()):
            return False
    return True


def check_scenario(case, path, lines, cited, definitions, source, *, structured):
    """Return a verdict only on the proposed call. No method is invoked."""
    used = set()
    constants = {}

    def read(token):
        if token in case.arguments:
            return None
        value, error = cited_value(token, definitions, cited, used)
        if error:
            return None
        if not token.isdecimal():
            constants[definitions[token][0].lines[0]] = token
        return int(value)

    if len(lines) > 10_000 or (source is not None and len(source) > 512_000):
        return None
    if path.endswith(".py"):
        details = _python(case, source if source is not None else "\n".join(lines), cited, read, used)
    elif path.endswith((".java", ".ts")):
        if source is not None:
            # Hide comments, but keep literal operands from disappearing.
            def mask(m):
                fill = " " if m[0].startswith(("//", "/*")) else "#"
                return re.sub(r"[^\n]", fill, m[0])

            lines = mask_source(path, source.replace("\r\n", "\n").replace("\r", "\n"), mask).split("\n")
        java = path.endswith(".java")
        matched = (_java(case, lines, cited, read, used, structured) if java
                   else _typescript(case, lines, cited, read, used))
        if not matched:
            return None
        start, details = matched
        if not _bindings_match(lines, java, start, details["method"], constants):
            return None
    else:
        return None
    if not details or (type(case.expected) is int) != ("returned" in details):
        return None
    actual = details.get("returned", details.get("outcome"))
    refs = [f"S1:{n}" for n in sorted(used)]
    if actual == case.expected:
        return "supported", "example_match", refs, details
    return "contradicted", "example_mismatch", refs, details
