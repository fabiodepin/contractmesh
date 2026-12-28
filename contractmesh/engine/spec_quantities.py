"""Compose proposed quantities only with explicit, section-local decision evidence."""
from __future__ import annotations

import re
from dataclasses import dataclass

WORD = r"[^\W\d_]\w{0,63}"
INTEGER = r"\d{1,9}(?!\w|[.,]\d)"
_SEGMENTS = re.compile(
    rf"(?:show|play) ({INTEGER}) ({WORD}) of ({WORD}) followed by ({INTEGER}) \2 of ({WORD})\.?"
)
_DURATION = re.compile(
    rf"(?:show|play) (?:a|an) ({WORD}) lasting ({INTEGER}) minutes? and ({INTEGER}) seconds?\.?"
)
_GROUPS = re.compile(
    rf"(allocate|reserve|assign) ({INTEGER}) full ({WORD}) of ({INTEGER}) ({WORD}) each for one ({WORD})\.?"
)
_SOURCES = re.compile(
    rf"deliver ({INTEGER}) ({WORD}) from the ({WORD} {WORD}) and ({INTEGER}) \2 "
    rf"from the ({WORD} {WORD}) simultaneously\.?"
)
_OVERHEAD = re.compile(
    rf"(?:produce|make) ({INTEGER}) ({WORD}) ({WORD}) in a single ({WORD}) including ({WORD})\.?"
)
_TIME = re.compile(rf"the ({WORD}) result is the total playing time in ({WORD}), including ({WORD})")
_SCALE = re.compile(rf"one minute equals ({INTEGER}) seconds")
_DELIVERED = re.compile(rf"the ({WORD}) result is the total ({WORD}) delivered in a single \1")
_TOTAL = re.compile(rf"the ({WORD}) result is the total (?:number of )?({WORD}) for one ({WORD})")
_SETUP = re.compile(
    rf"each (?:{WORD} )?({WORD}) consumes exactly ({INTEGER}) ({WORD}) ({WORD}) "
    rf"in addition to its ({WORD}) \4"
)


@dataclass(frozen=True)
class Composition:
    kind: str
    unit: str
    left: int
    right: int = 0
    labels: tuple[str, ...] = ()


def composition(text: str) -> Composition | None:
    """Full outcomes only. Keep the names that determine whether the parts can combine."""
    if m := _SEGMENTS.fullmatch(text):
        if m[3] != m[5]:
            return Composition("sequence", m[2], int(m[1]), int(m[4]), (m[3], m[5]))
    if m := _DURATION.fullmatch(text):
        return Composition("duration", "seconds", int(m[2]), int(m[3]), (m[1],))
    if m := _GROUPS.fullmatch(text):
        return Composition("groups", m[5], int(m[2]), int(m[4]), (m[1], m[3], m[6]))
    if m := _SOURCES.fullmatch(text):
        if m[3] != m[5]:
            return Composition("sources", m[2], int(m[1]), int(m[4]), (m[3], m[5]))
    if m := _OVERHEAD.fullmatch(text):
        if m[2] != m[5]:
            return Composition("overhead", m[3], int(m[1]), labels=(m[4], m[5], m[2]))
    return None


def matches(facts: dict, pattern: re.Pattern):
    for sentence, source in facts.items():
        if match := pattern.fullmatch(sentence):
            yield match, source


def resolve(expr: Composition, facts: dict) -> tuple[int, dict, list] | None:
    """Return the total, reproducible arithmetic and the lines authorizing the operation."""
    a, b, unit = expr.left, expr.right, expr.unit
    multiplier = 1
    if expr.kind == "groups":
        verb, group, event = expr.labels
        total = facts.get(f"{verb} returns the total {unit} for a single {event}")
        shared = re.compile(rf"all {group} belong to the same (?:{WORD} )?{WORD}")
        support = [total, next((src for _, src in matches(facts, shared)), None)]
    elif expr.kind == "sources":
        first, second = expr.labels
        total = [src for m, src in matches(facts, _DELIVERED) if m[2] == unit]
        if len(total) != 1:
            return None
        support = [total[0], facts.get(f"the {first} and {second} share one delivery limit")]
    elif expr.kind == "overhead":
        event, extra, output = expr.labels
        total = [src for m, src in matches(facts, _TOTAL) if (m[2], m[3]) == (unit, event)]
        costs = {int(m[2]): src for m, src in matches(facts, _SETUP)
                 if (m[1], m[3], m[4], m[5]) == (event, extra, unit, output)}
        if len(total) != 1 or len(costs) != 1:
            return None
        b, cost = next(iter(costs.items()))
        support = [total[0], cost, facts.get("both count against the same limit")]
    else:
        times = [(m, src) for m, src in matches(facts, _TIME) if m[2] == unit]
        if len(times) != 1:
            return None
        time, total = times[0]
        if expr.kind == "sequence":
            first, second = expr.labels
            if time[3] != second:
                return None
            support = [total, facts.get(f"{first} and {second} play consecutively within the same {time[1]}")]
        else:
            scales = {int(m[1]): src for m, src in matches(facts, _SCALE)}
            if expr.labels != (time[1],) or set(scales) != {60}:
                return None
            multiplier = 60
            support = [total, scales[60]]
    product = expr.kind == "groups"
    count = a * b if product else a * multiplier + b
    if not all(support) or count > 999_999_999:
        return None
    calculation = {"kind": expr.kind, "left": a, "right": b, "multiplier": multiplier}
    return count, calculation, support
