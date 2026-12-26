"""Two-sided Java return bounds and English/Portuguese interval claims."""
from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import NamedTuple

_NAME = r"[A-Za-z_]\w{0,79}"
_NUMBER = r"(?:0|[1-9][0-9]{0,8})"
_BOUND = rf"(?:{_NUMBER}|(?:MIN|MAX)_[A-Z][A-Z0-9_]{{0,79}})"
_TERM = rf"(?:{_NAME}|{_NUMBER})"
_METHOD = re.compile(
    rf"\s*(?:(?:public|protected|private|static|final|synchronized)\s+)*"
    rf"(int|long)\s+({_NAME})\s*\(\s*(?:final\s+)?\1\s+({_NAME})\s*\)\s*\{{\s*"
)
# The outer call has exactly one bound, before or after the inner call.
_RETURN = re.compile(
    rf"\s*return\s+Math\.(min|max)\(\s*(?:({_BOUND})\s*,\s*)?"
    rf"Math\.(min|max)\(\s*({_TERM})\s*,\s*({_TERM})\s*\)\s*"
    rf"(?(2)|,\s*({_BOUND})\s*)\)\s*;\s*"
)
_WORDS = {"zero": 0, "one": 1, "um": 1, "uma": 1}
_ENDPOINT = rf"({_NUMBER}|{'|'.join(_WORDS)})"
_INTERVAL = re.compile(
    rf"(.{{1,100}}?) (?:ranges from|vai de) {_ENDPOINT} (?:to|a) {_ENDPOINT}(?: ([^\W\d_]+))?", re.I
)
_UNITS = {
    word: key for key, variants in (
        ("second", "second seconds segundo segundos"),
        ("minute", "minute minutes minuto minutos"),
        ("hour", "hour hours hora horas"),
        ("day", "day days dia dias"),
        ("week", "week weeks semana semanas"),
        ("month", "month months mês meses"),
        ("year", "year years ano anos"),
    ) for word in variants.split()
}
_OWNERS = {"passe": "pass", "sessão": "session", "reserva": "booking", "assinatura": "subscription"}


class Clamp(NamedTuple):
    method: str
    parameter: str
    lower: str
    upper: str


def clamps(lines: list[str], positions: Iterable[int]) -> Iterator[tuple[int, Clamp]]:
    """Require a direct return as the first statement of a single-argument method."""
    checked_math = False
    for n in positions:
        line = lines[n - 1]
        if len(line) > 1024 or not (call := _RETURN.fullmatch(line)):
            continue
        op, first, nested_op, left, right, last = call.groups()
        if op == nested_op:
            continue
        if not checked_math:
            # A declared or imported Math could provide unrelated min/max functions.
            if any(re.search(r"\bMath\b(?!\.)", source) for source in lines):
                return
            checked_math = True
        previous = n - 2
        while previous >= 0 and not lines[previous].strip():
            previous -= 1
        if previous < 0 or not (method := _METHOD.fullmatch(lines[previous])):
            continue
        parameter = method[3]
        if (left, right).count(parameter) != 1:
            continue
        inner = right if left == parameter else left
        outer = first or last
        if outer == parameter or not re.fullmatch(_BOUND, inner):
            continue
        lower, upper = (outer, inner) if op == "max" else (inner, outer)
        yield n, Clamp(method[2], parameter, lower, upper)


class Interval(NamedTuple):
    subject: str
    unit: str | None
    minimum: int
    maximum: int

    def matches(self, clamp: Clamp) -> bool:
        if self.unit is None:
            return self.subject == clamp.parameter
        return (clamp.method in ("duration", "duracao", "duração")
                and _UNITS.get(clamp.parameter) == self.unit)


def interval_claim(text: str, lines: list[str]) -> Interval | None:
    match = _INTERVAL.fullmatch(text.strip().removesuffix("."))
    if not match:
        return None
    subject, low, high, unit = match.groups()
    low, high = (int(s) if s.isdecimal() else _WORDS[s.lower()] for s in (low, high))
    if low > high:
        return None
    if not unit:
        name = re.fullmatch(rf"(?:[Tt]he result for )?({_NAME})", subject)
        return Interval(name[1], None, low, high) if name else None
    # Keep the duration, unit and optional owner distinct. Never convert units.
    duration = re.fullmatch(r"(?:a )?duração(?: d[oa] (\w+))?|(?:the )?(?:(\w+) )?duration", subject.lower())
    if not duration or unit.lower() not in _UNITS:
        return None
    if owner := duration[1] or duration[2]:
        classes = re.findall(r"\bclass\s+([A-Za-z_]\w*)", "\n".join(lines))
        if len(classes) != 1:
            return None
        words = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", classes[0]).lower().split()
        if owner not in words and _OWNERS.get(owner) not in words:
            return None
    return Interval(subject, _UNITS[unit.lower()], low, high)
