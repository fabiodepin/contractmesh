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


_ASSIGNMENT = re.compile(
    r"^\s*((?:(?:public|private|protected|static|final|const|export|internal|int|long|var|val)\s+)*)"
    r"([A-Z][A-Z0-9_]{2,})\s*(?::\s*(?:int|number))?\s*=(?!=|>)\s*(.*)$"
)
_DECIMAL = re.compile(r"0|[1-9][0-9]{0,8}")
_JAVA = re.compile(
    r"(?:[0-9](?:_*[0-9])*|0[xX][a-fA-F0-9](?:_*[a-fA-F0-9])*|0[bB][01](?:_*[01])*)[Ll]?"
)
_CONTINUATION = re.compile(r"[-+*/%&|^<>=!?:.,(\[]|(?:as|in|instanceof|satisfies)\b")
_MAX_LOOKAHEAD = 32
_MAX_VALUE = 999_999_999
_MAX_SUM_LENGTH = 256
_MAX_TERMS = 8
_MAX_DEPTH = 4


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
    elif path.endswith(".kt") and token.endswith("L") and _DECIMAL.fullmatch(token[:-1]):
        return int(token[:-1])
    else:
        return None
    try:
        value = int(digits, base)
    except ValueError:
        return None
    return value if value <= _MAX_VALUE else None


def _assignment_value(path: str, expression: str) -> int | None:
    """Read a literal or a bounded sum. Consume every token without running source code."""
    if "+" not in expression:
        return _integer_value(path, expression)
    if len(expression) > _MAX_SUM_LENGTH or not path.endswith((".java", ".py")):
        return None

    # Nonnegative integer addition needs no precedence or evaluation stack.
    # The fallback token ensures that unknown syntax cannot disappear.
    total = terms = depth = 0
    need_operand = True
    for token in re.findall(r"[0-9][a-zA-Z0-9_]*|\S", expression):
        if need_operand:
            if token == "(":
                depth += 1
                if depth > _MAX_DEPTH:
                    return None
                continue
            value = _integer_value(path, token)
            if value is None:
                return None
            total += value
            terms += 1
            if terms > _MAX_TERMS or total > _MAX_VALUE:
                return None
            need_operand = False
        elif token == ")" and depth:
            depth -= 1
        elif token == "+":
            need_operand = True
        else:
            return None
    return total if not need_operand and depth == 0 else None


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
        if ";" in parts[-1] or path.endswith(".go"):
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


def assignments(path: str, lines: list[str]) -> Iterator[Assignment]:
    """Include unreadable assignments so they cannot hide duplicate definitions."""
    depth = 0
    for index, line in enumerate(lines):
        if path.endswith(".py"):
            # A keyword argument in a continued call is not an assignment.
            nested = depth > 0
            depth += _nesting(line)
            if nested:
                continue
        match = _ASSIGNMENT.fullmatch(line)
        if not match:
            continue
        modifiers, name, rhs = match.groups()
        expression, locations = _expression(path, lines, index, rhs)
        constant = path.endswith(".py") or bool(re.search(r"\b(?:const|final|val)\b", modifiers))
        value = None
        if expression.endswith(";") or not path.endswith((".java", ".php")):
            value = _assignment_value(path, expression.removesuffix(";").strip())
        yield Assignment(name, value, locations, constant, expression)
