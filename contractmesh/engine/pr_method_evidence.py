"""Narrow Java refactoring evidence for the advisory passage selector."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from .source_mask import mask_source

METHOD = re.compile(
    r"^\s*(?:(?:public|protected|private)\s+[\w<>,.? \[\]]+?\s+|"
    r"(?:export\s+)?(?:async\s+)?(?:function|def|fun|func)\s+)(\w+)\s*\("
)
_TYPE = re.compile(r"\b(?:class|record|enum|interface)\s+(\w+)")
_LOCAL = re.compile(r"^[ \t]*(?:final\s+)?(?:boolean|Boolean)\s+(\w+)\s*=\s*([^;{}]+);[ \t]*$", re.M)
_IF = re.compile(r"^[ \t]*if\s*\(([^;{}]+)\)\s*\{", re.M)
_CALL = re.compile(r"\b\w+(?:\.\w+)*\s*\(")


@dataclass(frozen=True)
class MethodEvidence:
    symbol: str
    predicate: str = ""


def _methods(lines):
    """Skip ambiguous declarations, including overloads."""
    owners = []
    depth = 0
    found = defaultdict(list)
    for i, line in enumerate(lines):
        if m := _TYPE.search(line):
            owners.append((m[1], depth))
        if owners and (m := METHOD.match(line[:400])):
            found[owners[-1][0] + "." + m[1]].append(i)
        depth += line.count("{") - line.count("}")
        while owners and depth <= owners[-1][1] and ("{" in line or "}" in line):
            owners.pop()
    return found


def _body(lines, start):
    depth = 0
    opened = False
    for i in range(start, min(start + 300, len(lines))):
        if len(lines[i]) > 400:
            break
        opened |= "{" in lines[i]
        depth += lines[i].count("{") - lines[i].count("}")
        if opened and depth == 0:
            return "\n".join(lines[start:i + 1])
        if depth < 0 or not opened and ";" in lines[i]:
            break
    return ""


def _guards(body):
    for m in _IF.finditer(body):
        if len(m[1]) > 1200:
            continue
        # Require the same first guarded call. Do not cross another branch.
        action = _CALL.search(re.split(r"[{}]", body[m.end():m.end() + 600], maxsplit=1)[0])
        if action and action[0].split("(")[0].rstrip() not in {"if", "while", "for", "switch"}:
            yield re.sub(r"\s+", "", m[1]), action[0].split("(")[0].rstrip(), m


def _extractions(before, after, raw_before, raw_after):
    inline = defaultdict(list)
    for expression, action, match in _guards(before):
        if raw_before[slice(*match.span(1))] == match[1]:
            inline[expression, action].append(match)
    guards = list(_guards(after))
    for local in _LOCAL.finditer(after):
        name, expr = local.groups()
        # Masked strings could make two different constants look identical.
        if len(expr) > 1200 or not _CALL.search(expr) or raw_after[slice(*local.span(2))] != expr:
            continue
        if len(re.findall(rf"\b{re.escape(name)}\s*(?:[&|^]?=)(?!=)", after)) != 1:
            continue
        for condition, action, test in guards:
            if condition != name or test.start(1) < local.end(2):
                continue
            hits = inline[re.sub(r"\s+", "", expr), action]
            if len(hits) == 1:
                yield hits[0], local, test, expr


def method_evidence(path, rows, before, after):
    """Map changed rows to removed declarations or the two sides of an extracted guard."""
    if not path.endswith(".java") or not any(r["side"] == "merge_base" for r in rows):
        return {}
    raw = [data.decode("utf-8", errors="replace") for data in (before, after)]
    old, new = [mask_source(path, text).splitlines() for text in raw]
    original, current = [text.splitlines() for text in raw]
    if len(original) != len(old) or len(current) != len(new):
        return {}
    left, right = _methods(old), _methods(new)
    selected = {(r["side"], r["line"] - 1): i for i, r in enumerate(rows)}
    evidence = {}
    for symbol, positions in left.items():
        if len(positions) != 1:
            continue
        start = positions[0]
        if symbol not in right:
            if ("merge_base", start) in selected:
                evidence[selected["merge_base", start]] = MethodEvidence(symbol)
            continue
        if len(right[symbol]) != 1 or not any(start <= n < start + 300 for side, n in selected
                                              if side == "merge_base"):
            continue
        end = right[symbol][0]
        a, b = _body(old, start), _body(new, end)
        if not a or not b or a == b:
            continue
        raw_a = "\n".join(original[start:start + a.count("\n") + 1])
        raw_b = "\n".join(current[end:end + b.count("\n") + 1])
        for guard, local, test, expr in _extractions(a, b, raw_a, raw_b):
            for side, body, offset, part in (("merge_base", a, start, guard),
                                             ("head", b, end, local), ("head", b, end, test)):
                first = offset + body.count("\n", 0, part.start(1))
                last = offset + body.count("\n", 0, part.end())
                for n in range(first, last + 1):
                    if (side, n) in selected:
                        evidence[selected[side, n]] = MethodEvidence(symbol, expr)
    return evidence
