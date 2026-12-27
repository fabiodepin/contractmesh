"""Read complete, bounded integer assignments from comment- and string-masked source."""
from __future__ import annotations

import re
from collections.abc import Iterator
from typing import NamedTuple


class Assignment(NamedTuple):
    name: str
    value: int | None
    lines: tuple[int, ...]
    constant: bool
    expression: str  # Local comparison only. Never include source text in a report.
    dependencies: tuple[tuple[str, int], ...] = ()

    @property
    def evidence_lines(self) -> tuple[int, ...]:
        return self.lines + tuple(line for _, line in self.dependencies)


_ASSIGNMENT = re.compile(
    r"^\s*((?:(?:public|private|protected|static|final|const|export|internal|int|long|var|val)\s+)*)"
    r"([A-Z][A-Z0-9_]{2,})\s*(?::\s*(?:int|number))?\s*=(?!=|>)\s*(.*)$"
)
_GO_SPEC = re.compile(r"([A-Z][A-Z0-9_]{2,})(?:\s+([a-zA-Z_]\w*))?\s*=(?!=|>)\s*(.*)")
_GO_GROUP = re.compile(r"const\s*\(")
_GO_RADIX = re.compile(r"0(?:[bB](?:_?[01])+|[oO](?:_?[0-7])+)")
_DECIMAL = re.compile(r"0|[1-9][0-9]{0,8}")
_JAVA = re.compile(
    r"(?:[0-9](?:_*[0-9])*|0[xX][a-fA-F0-9](?:_*[a-fA-F0-9])*|0[bB][01](?:_*[01])*)[Ll]?"
)
_CONTINUATION = re.compile(r"[-+*/%&|^<>=!?:.,(\[]|(?:as|in|instanceof|satisfies)\b")
_MAX_LOOKAHEAD = 32
_MAX_VALUE = 999_999_999
# Wider Go integer types can represent every value in the reader's range.
_GO_MAX = {
    **dict.fromkeys(("int", "uint", "int32", "uint32", "int64", "uint64", "uintptr", "rune"), _MAX_VALUE),
    "int8": 127, "uint8": 255, "byte": 255, "int16": 32_767, "uint16": 65_535,
}
_MAX_EXPRESSION = 256
_MAX_TERMS = 8
_MAX_DEPTH = 4
_PRECEDENCE = {
    "py": {"<<": 1, ">>": 1, "+": 2, "-": 2, "*": 3, "//": 3},
    "java": {"+": 2, "-": 2, "*": 3},
    "ts": {"+": 2, "-": 2, "*": 3},
}
_TOKEN = re.compile(r"[0-9][a-zA-Z0-9_]*|[A-Z][A-Z0-9_]*|<<|>>|//|\S")


def _integer_value(path: str, token: str) -> int | None:
    """Keep the nine-digit value limit, including for non-decimal spellings."""
    if _DECIMAL.fullmatch(token):
        return int(token)
    if len(token) > 64:
        return None
    base = 0
    if path.endswith(".java") and _JAVA.fullmatch(token):
        digits = token.rstrip("Ll").replace("_", "")
        if digits.startswith("0") and digits.isdecimal():
            base = 8
    elif path.endswith(".py") and re.fullmatch("[0-9][a-zA-Z0-9_]*", token):
        digits = token
    elif path.endswith(".go") and _GO_RADIX.fullmatch(token):
        digits = token
    elif path.endswith(".ts") and re.fullmatch(r"0[xX][0-9a-fA-F]+", token):
        digits = token
    elif path.endswith(".kt") and token.endswith("L") and _DECIMAL.fullmatch(token[:-1]):
        return int(token[:-1])
    else:
        return None
    try:
        value = int(digits, base)
    except ValueError:
        return None
    return value if value <= _MAX_VALUE else None


def integer_expression(path: str, expression: str, *, multiline: bool = False,
                       bindings: dict[str, int] | None = None) -> int | None:
    """Parse complete, nonnegative integer expressions. Never execute source."""
    operators = _PRECEDENCE.get(path.rpartition(".")[2])
    if not operators or (expression.isalnum() and not bindings):
        return _integer_value(path, expression)
    if len(expression) > _MAX_EXPRESSION:
        return None
    tokens = iter(_TOKEN.findall(expression))
    token = next(tokens, "")
    terms = 0

    def parse(minimum: int, depth: int) -> int | None:
        nonlocal token, terms
        if token == "(":
            if depth >= _MAX_DEPTH:
                return None
            token = next(tokens, "")
            value = parse(1, depth + 1)
            if token != ")":
                return None
        else:
            terms += 1
            value = bindings[token] if bindings and token in bindings else _integer_value(path, token)
        if value is None or not 0 <= value <= _MAX_VALUE or terms > _MAX_TERMS:
            return None
        token = next(tokens, "")
        while (precedence := operators.get(token, 0)) >= minimum:
            op = token
            # Keep Java subtraction and TypeScript sums and differences on one line.
            if multiline and ((op == "-" and path.endswith(".java")) or (op in ("+", "-") and path.endswith(".ts"))):
                return None
            token = next(tokens, "")
            # Operators at the same precedence associate left to right.
            right = parse(precedence + 1, depth)
            if right is None:
                return None
            if op == "+":
                value += right
            elif op == "-":
                value -= right
            elif op == "*":
                value *= right
            elif op == "//":
                if not right:
                    return None
                value //= right
            else:
                if right > 29:
                    return None
                value = value << right if op == "<<" else value >> right
            if not 0 <= value <= _MAX_VALUE:
                return None
        return value

    result = parse(1, 0)
    return result if not token else None


def _nesting(line: str) -> int:
    return sum(line.count(c) for c in "([{") - sum(line.count(c) for c in ")]}")


def _expression(path: str, lines: list[str], index: int, rhs: str) -> tuple[str, tuple[int, ...]]:
    """Require a terminator in Java/PHP. Look past blank and comment lines for continuations."""
    required = path.endswith((".java", ".php"))
    python = path.endswith(".py")
    depth = _nesting(rhs) if python else 0
    parts = [rhs.strip()]
    locations = [index + 1]
    # Bound the lookahead even on malformed input. An incomplete scan is never a literal.
    for i in range(index + 1, len(lines)):
        if ";" in parts[-1]:
            break
        if python and depth <= 0 and not parts[-1].endswith("\\"):
            break
        if i - index > _MAX_LOOKAHEAD:
            parts.append("...")
            break
        following = lines[i].strip()
        if not following:
            continue
        if python:
            depth += _nesting(following)
        elif not required and not _CONTINUATION.match(following):
            break
        parts.append(following)
        # Draft citations require code on the line. Keep the name and all operands.
        if re.search(r"\w", following):
            locations.append(i + 1)
    return " ".join(parts).strip(), tuple(locations)


class GoDeclaration(NamedTuple):
    line: int
    name: str
    kind: str | None
    expression: str
    constant: bool = True


def go_declarations(lines: list[str]) -> Iterator[GoDeclaration]:
    """Read package-level declarations from masked lines for both values and guards."""
    depth = 0
    group: list[GoDeclaration] | None = None
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line:
            continue
        level = depth
        depth += _nesting(line)
        if depth < 0:
            return
        if group is None:
            if level:
                continue
            if _GO_GROUP.fullmatch(line):
                group = []
            elif single := re.fullmatch(r"(const|var)\s+(.+)", line):
                spec = _GO_SPEC.fullmatch(single[2])
                # Retain simple var initializers for comparison, never as guard constants.
                if spec and (single[1] == "const" or not spec[2]):
                    yield GoDeclaration(number, *spec.groups(), constant=single[1] == "const")
        elif depth == 0:
            # Wait for a complete declaration before trusting any of its members.
            if line in (")", ");"):
                yield from group
            group = None
        elif level == 1:
            if spec := _GO_SPEC.fullmatch(line):
                group.append(GoDeclaration(number, *spec.groups()))
            elif re.fullmatch(r"[A-Z][A-Z0-9_]{2,};?", line):
                # An omitted initializer repeats the previous spec and can depend on iota.
                group.append(GoDeclaration(number, line.rstrip(";"), None, ""))


def assignments(path: str, lines: list[str]) -> Iterator[Assignment]:
    """Include unreadable assignments so they cannot hide duplicate definitions."""
    if path.endswith(".go"):
        for decl in go_declarations(lines):
            maximum = _GO_MAX.get(decl.kind) if decl.kind else _MAX_VALUE
            value = integer_expression(path, decl.expression.removesuffix(";").strip())
            if maximum is None or (value is not None and value > maximum):
                value = None
            yield Assignment(decl.name, value, (decl.line,), decl.constant, decl.expression)
        return
    depth = 0
    for index, line in enumerate(lines):
        if path.endswith(".py"):
            # A keyword argument in a continued call is not an assignment.
            nested = depth > 0
            depth += _nesting(line)
            if nested:
                continue
        if not (match := _ASSIGNMENT.fullmatch(line)):
            continue
        modifiers, name, rhs = match.groups()
        expression, locations = _expression(path, lines, index, rhs)
        constant = path.endswith(".py") or bool(re.search(r"\b(?:const|final|val)\b", modifiers))
        value = None
        if expression.endswith(";") or not path.endswith((".java", ".php")):
            value = integer_expression(path, expression.removesuffix(";").strip(), multiline=len(locations) > 1)
        yield Assignment(name, value, locations, constant, expression)
