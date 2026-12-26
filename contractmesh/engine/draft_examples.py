"""Check concrete outcomes against small, fully cited methods without executing them."""
from __future__ import annotations

import ast
import operator
import re
from typing import NamedTuple

from .limit_renames import python_binding

PREDICATES = {">": operator.gt, ">=": operator.ge, "<": operator.lt,
              "<=": operator.le, "==": operator.eq, "!=": operator.ne}
_NUMBER = r"(?:0|[1-9][0-9]{0,8})"
_BOUND = rf"(?:{_NUMBER}|(?:MIN|MAX)_[A-Z][A-Z0-9_]{{0,79}})"
_AGES = ("zero one two three four five six seven eight nine ten eleven twelve "
         "thirteen fourteen fifteen sixteen seventeen eighteen nineteen").split()
_AGE = rf"({_NUMBER}|{'|'.join(_AGES)})"
_VISIT = re.compile(rf"(?:a|an) (unaccompanied|accompanied) {_AGE}-year-old is (admitted|rejected)")
_VISIT_PT = re.compile(rf"(?:uma )?criança de ({_NUMBER}) anos (desacompanhada|acompanhada) é (admitida|rejeitada)")
_SHIPMENT = re.compile(rf"(?:a shipment of ({_NUMBER}) units (succeeds|fails)|"
                       rf"um envio de ({_NUMBER}) unidades (funciona|falha))")
_PURCHASE = re.compile(rf"(?:a purchase of ({_NUMBER}) cents earns ({_NUMBER}) cents of credit|"
                       rf"uma compra de ({_NUMBER}) centavos gera ({_NUMBER}) centavos de crédito)")
_METHOD = r"\s*(?:(?:public|private|protected|static|final)\s+)*void\s+"
_ADMIT = re.compile(_METHOD + r"(?:admit|admitir)\s*\(\s*int\s+(age|idade)\s*,\s*"
                    r"boolean\s+(accompanied|acompanhado|acompanhada)\s*\)\s*\{\s*")
_SHIP = re.compile(_METHOD + r"(?:ship|enviar)\s*\(\s*int\s+(units|unidades)\s*\)\s*\{\s*")
_IF = re.compile(r"if\s*\(([^()]{1,200})\)\s*(\{)?\s*(.*)")
_THROW = re.compile(r"throw\s+new\s+[A-Za-z_]\w*\s*\(\s*\)\s*;")
_TEST = re.compile(rf"(\w+)\s*(?:%\s*({_BOUND})\s*)?(>=|<=|>|<|==|!=)\s*({_BOUND})")


def cited_value(token, definitions, cited, used):
    if token is None or token.isdecimal():
        return token, None
    candidates = definitions.get(token, [])
    if len(candidates) > 1:
        return None, "ambiguous_definition"
    if not candidates or not cited.issuperset(candidates[0].evidence_lines):
        return None, "missing_definition"
    definition = candidates[0]
    if not definition.constant or definition.value is None:
        return None, "unsupported_definition"
    used.update(definition.evidence_lines)
    return definition.value, None


class Point(NamedTuple):
    value: int
    accepted: bool
    accompanied: bool | None = None


def _point(text: str) -> Point | None:
    if m := _VISIT.fullmatch(text):
        age = int(m[2]) if m[2].isdecimal() else _AGES.index(m[2])
        return Point(age, m[3] == "admitted", m[1] == "accompanied")
    if m := _VISIT_PT.fullmatch(text):
        return Point(int(m[1]), m[3] == "admitida", m[2] == "acompanhada")
    if m := _SHIPMENT.fullmatch(text):
        return Point(int(m[1] or m[3]), (m[2] or m[4]) in ("succeeds", "funciona"))
    return None


def _guards(lines, start, cited):
    """Consume the entire body, including each throw and the final closing brace."""
    guards = []
    n = start + 1
    while n <= len(lines) and n - start <= 64:
        line = lines[n - 1].strip()
        if line == "}":
            return guards
        if not line:
            n += 1
            continue
        match = _IF.fullmatch(line)
        if not match or n not in cited:
            return None
        condition, block, thrown = match.groups()
        first = n
        if not thrown:
            n += 1
            if n > len(lines) or n not in cited:
                return None
            thrown = lines[n - 1].strip()
        if not _THROW.fullmatch(thrown):
            return None
        guards.append((condition, first, n))
        if block:
            n += 1
            if n > len(lines) or lines[n - 1].strip() != "}":
                return None
        n += 1
    return None


def _java(point, lines, cited, read, used):
    pattern = _SHIP if point.accompanied is None else _ADMIT
    methods = [(n, m) for n, line in enumerate(lines, 1) if (m := pattern.fullmatch(line))]
    if len(methods) != 1:
        return None
    start, method = methods[0]
    guards = _guards(lines, start, cited)
    if not guards:
        return None
    details = {"input": point.value}
    if point.accompanied is not None:
        details["accompanied"] = point.accompanied
    seen_modulo = False
    for condition, first, last in guards:
        parts = [p.strip() for p in condition.split("&&")]
        applies = True
        if len(parts) == 2 and point.accompanied is not None:
            flag = next((p for p in parts if p in (method[2], "!" + method[2])), None)
            if not flag:
                return None
            parts.remove(flag)
            applies = point.accompanied == (flag == method[2])
        if len(parts) != 1 or not (test := _TEST.fullmatch(parts[0])) or test[1] != method[1]:
            return None
        operand = point.value
        if test[2]:
            divisor = read(test[2])
            if not divisor or test[3] not in ("==", "!=") or test[4] != "0" or seen_modulo:
                return None
            operand %= divisor
            seen_modulo = True
            if "rejected_at" not in details:
                details.update(divisor=divisor, remainder=operand)
        limit = read(test[4])
        if limit is None:
            return None
        used.update((first, last))
        if applies and PREDICATES[test[3]](operand, limit):
            details.setdefault("rejected_at", f"S1:{first}")
    accepted = "rejected_at" not in details
    details["outcome"] = "accepted" if accepted else "rejected"
    return accepted == point.accepted, details


def _credit(text, amount, cited, read, used):
    """Require a threshold, a zero return and a capped integer quotient in a plain function."""
    if len(text) > 512_000 or text.count("\n") >= 10_000:
        return None
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, OverflowError, RecursionError):
        return None
    names = {"credit", "credito", "crédito"}
    bindings = [python_binding(node) for node in ast.walk(tree)]
    if "min" in bindings or "*" in bindings or "__builtins__" in bindings:
        return None
    functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name in names]
    if len(functions) != 1:
        return None
    fn = functions[0]
    # A nested function could close over a different set of constants.
    member = any(isinstance(obj, ast.ClassDef) and fn in obj.body and not obj.decorator_list
                 and not obj.bases and not obj.keywords for obj in tree.body)
    args = fn.args
    if (not member and fn not in tree.body or fn.decorator_list or len(fn.body) != 2
            or args.vararg or args.kwarg or args.kwonlyargs or args.posonlyargs or args.defaults
            or [a.arg for a in args.args[:-1]] != (["self"] if member else [])
            or not args.args or args.args[-1].arg not in ("cents", "centavos")):
        return None
    param = args.args[-1].arg
    guard, result = fn.body
    if (not isinstance(guard, ast.If) or guard.orelse or len(guard.body) != 1
            or not isinstance(guard.body[0], ast.Return) or not isinstance(result, ast.Return)):
        return None
    zero = guard.body[0]
    if (not isinstance(zero.value, ast.Constant) or type(zero.value.value) is not int or zero.value.value != 0
            or guard.test.end_lineno != guard.lineno or zero.end_lineno != zero.lineno
            or guard.lineno == zero.lineno or fn.end_lineno != result.lineno
            or result.end_lineno != result.lineno):
        return None
    check, call = guard.test, result.value
    if (not isinstance(check, ast.Compare) or len(check.ops) != 1 or not isinstance(check.ops[0], ast.Lt)
            or not isinstance(check.left, ast.Name) or check.left.id != param
            or not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name)
            or call.func.id != "min" or call.keywords or len(call.args) != 2):
        return None
    quotient, ceiling = call.args
    if (not isinstance(quotient, ast.BinOp) or not isinstance(quotient.op, ast.FloorDiv)
            or not isinstance(quotient.left, ast.Name) or quotient.left.id != param):
        return None

    def bound(node):
        if isinstance(node, ast.Constant) and type(node.value) is int and 0 <= node.value <= 999_999_999:
            return node.value
        if isinstance(node, ast.Name) and bindings.count(node.id) == 1:
            # A local or class-level assignment does not establish a module constant.
            if any(isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
                   and isinstance(stmt.targets[0], ast.Name) and stmt.targets[0].id == node.id
                   and stmt.lineno < fn.lineno for stmt in tree.body):
                return read(node.id)
        return None

    floor, divisor, cap = bound(check.comparators[0]), bound(quotient.right), bound(ceiling)
    needed = {guard.lineno, zero.lineno, result.lineno}
    if floor is None or not divisor or cap is None or not needed <= cited:
        return None
    used.update(needed)
    credit = 0 if amount < floor else min(amount // divisor, cap)
    return {"input": amount, "minimum": floor, "divisor": divisor, "maximum": cap, "credit": credit}


def check_example(path, text, lines, cited, definitions, source):
    text = text.strip().removesuffix(".").lower()
    used = set()

    def read(token):
        value, error = cited_value(token, definitions, cited, used)
        return None if error else int(value)

    if path.endswith(".java") and (point := _point(text)):
        result = _java(point, lines, cited, read, used)
        if not result:
            return None
        agrees, details = result
    elif path.endswith(".py") and (purchase := _PURCHASE.fullmatch(text)):
        amount, expected = int(purchase[1] or purchase[3]), int(purchase[2] or purchase[4])
        details = _credit(source if source is not None else "\n".join(lines), amount, cited, read, used)
        if not details:
            return None
        agrees = expected == details["credit"]
    else:
        return None
    refs = [f"S1:{n}" for n in sorted(used)]
    return ("supported", "example_match", refs, details) if agrees else (
        "contradicted", "example_mismatch", refs, details)
