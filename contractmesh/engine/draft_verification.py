"""Check narrow factual claims against cited implementation lines, independently of draft generation."""
from __future__ import annotations

import re

from .integer_literals import assignments

_NAME = r"[A-Za-z_]\w{0,79}"
_ACCESS = rf"{_NAME}(?:\(\))?(?:\.{_NAME}(?:\(\))?){{0,4}}"
_CONSTANT = r"(?:MAX|MIN)_[A-Z][A-Z0-9_]{0,79}"
_NUMBER = r"(?:0|[1-9][0-9]{0,8})"
_VALUE = rf"(?:{_NUMBER}|{_CONSTANT})"
_OPERATOR = r"(?:>=|<=|>|<|==|!=)"
_IF = re.compile(
    rf"\s*if\s*\(\s*({_ACCESS})\s*({_OPERATOR})\s*({_VALUE})\s*\)\s*\{{?\s*(throw\b.*)?"
)
_THROW = re.compile(rf"\s*throw\s+new\s+({_NAME})\s*\(")
_DIRECTIONS = {"above": ">", "below": "<", "acima de": ">", "abaixo de": "<"}
_UNKNOWN = "insufficient_evidence"


def _claim(text: str):
    """Match the whole sentence. Never discard conditions or exceptions in prose."""
    text = text.strip().removesuffix(".")
    if m := re.fullmatch(rf"({_CONSTANT})\s*=\s*({_NUMBER})", text):
        return "constant", m[1], "=", int(m[2]), None
    if m := re.fullmatch(rf"({_ACCESS})\s*({_OPERATOR})\s*({_NUMBER}) (?:triggers|lança) ({_NAME})", text):
        return "guard", m[1], m[2], int(m[3]), m[4]
    if m := re.fullmatch(
            rf"(?:[Rr]eject|[Rr]ejeitar) ({_ACCESS}) (above|below|acima de|abaixo de) ({_NUMBER})", text):
        return "guard", m[1], _DIRECTIONS[m[2]], int(m[3]), None
    if m := re.fullmatch(
            rf"(?:[Nn]ever|[Dd]o not) reject ({_ACCESS}) (above|below) ({_NUMBER})", text):
        return "negated_guard", m[1], _DIRECTIONS[m[2]], int(m[3]), None
    if m := re.fullmatch(
            rf"(?:[Nn]unca|[Nn]ão) rejeit(?:ar|e) ({_ACCESS}) (acima de|abaixo de) ({_NUMBER})", text):
        return "negated_guard", m[1], _DIRECTIONS[m[2]], int(m[3]), None
    if m := re.fullmatch(rf"({_NAME}) @Size\(\s*(max|min)\s*=\s*({_NUMBER})\s*\)", text):
        return "size", m[1], m[2], int(m[3]), None
    if m := re.fullmatch(rf"({_NAME}) @(Max|Min)\(({_NUMBER})\)", text):
        return "validation", m[1], m[2], int(m[3]), None
    if m := re.fullmatch(rf"({_NAME}) @(NotEmpty|NotBlank|Positive|PositiveOrZero)", text):
        return "annotation", m[1], m[2], None, None
    if m := re.fullmatch(rf"({_ACCESS}) (?:is capped at|tem teto de) ({_NUMBER})", text):
        return "clamp", m[1], "min", int(m[2]), None
    return None


def _matches(kind, subject, op, lines, cited):
    """Yield the expression and lines needed to support this specific subject."""
    for n in sorted(cited):
        line = lines[n - 1]
        if kind in ("guard", "negated_guard"):
            match = _IF.fullmatch(line)
            if not match or match[1] != subject:
                continue
            throw_at = n if match[4] else n + 1
            if throw_at not in cited:
                continue
            exc = _THROW.match(match[4] or lines[n])
            if exc:
                yield match[2], match[3], exc[1], {n, throw_at}
        elif kind == "clamp":
            match = re.fullmatch(rf"\s*return\s+Math\.min\(\s*{re.escape(subject)}\s*,\s*({_VALUE})\s*\)\s*;?\s*", line)
            if match:
                yield op, match[1], None, {n}
        elif kind in ("size", "validation", "annotation"):
            # A constraint on a neighbouring field is not evidence for this one.
            annotation = re.fullmatch(r"\s*@(\w+)(?:\(([^()]*)\))?\s*", line)
            if not annotation or annotation[1] != ("Size" if kind == "size" else op):
                continue
            field = n + 1
            while field <= len(lines) and re.fullmatch(r"\s*@\w+(?:\([^()]*\))?\s*", lines[field - 1]):
                field += 1
            if field not in cited or not re.fullmatch(
                    rf"\s*(?:public|private|protected)\s+(?:final\s+)?[\w.<>?\[\]]+\s+{re.escape(subject)}\s*;\s*",
                    lines[field - 1]):
                continue
            if kind == "annotation":
                yield op, None, None, {n, field}
                continue
            param = rf"{op}\s*=\s*" if kind == "size" else r"(?:value\s*=\s*)?"
            for value in re.findall(rf"(?:^|,)\s*{param}({_VALUE})[Ll]?\s*(?=,|$)", annotation[2] or ""):
                yield op, value, None, {n, field}


def _check(claim, lines, cited, definitions):
    if not claim:
        return _UNKNOWN, "unsupported_claim", []
    kind, subject, op, expected, exception = claim
    if kind == "constant":
        matches = [("=", subject, None, set())]
    else:
        matches = list(_matches(kind, subject, op, lines, cited))
    if len(matches) != 1:
        return _UNKNOWN, "ambiguous_evidence" if matches else "missing_cited_behavior", []
    actual_op, value, thrown, used = matches[0]
    if value is not None and not value.isdecimal():
        candidates = definitions.get(value, [])
        if len(candidates) > 1:
            return _UNKNOWN, "ambiguous_definition", []
        if not candidates or not cited.issuperset(candidates[0].lines):
            return _UNKNOWN, "missing_definition", []
        definition = candidates[0]
        if not definition.constant or definition.value is None:
            return _UNKNOWN, "unsupported_definition", []
        value = definition.value
        used.update(definition.lines)
    refs = [f"S1:{n}" for n in sorted(used)]
    if kind == "negated_guard":
        # Only a rejection under the exact cited condition refutes a negative claim.
        # A different guard or the absence of a throw cannot establish acceptance.
        if op == actual_op and int(value) == expected:
            return "contradicted", "negated_guard", refs
        return _UNKNOWN, "no_matching_rejection", []
    if op != actual_op:
        return "contradicted", "operator_mismatch", refs
    if value is not None and int(value) != expected:
        return "contradicted", "value_mismatch", refs
    if exception and exception != thrown:
        return "contradicted", "exception_mismatch", refs
    return "supported", kind + "_match", refs


def _suggest_citations(claim, lines, cited, definitions, citations):
    """Check a unique guard separately. Never add uncited lines to a rule's evidence."""
    if not claim or claim[0] not in ("guard", "negated_guard") or not cited or len(lines) > 10_000:
        return None
    guards = [n for n, line in enumerate(lines, 1)
              if (match := _IF.fullmatch(line)) and match[1] == claim[1]]
    if len(guards) != 1:
        return None
    guard, = guards
    locations = {guard}
    if guard < len(lines):
        locations.add(guard + 1)
    matches = list(_matches(claim[0], claim[1], claim[2], lines, locations))
    if len(matches) != 1:
        return None
    _, value, _, required = matches[0]
    if not value.isdecimal():
        entries = definitions.get(value, [])
        if len(entries) != 1:
            return None
        required.update(entries[0].lines)
    if not cited < required:
        return None
    missing = [f"S1:{line}" for line in sorted(required - cited)]
    if len(citations) + len(missing) > 10:
        return None
    status, reason, _ = _check(claim, lines, required, definitions)
    if status == _UNKNOWN:
        return None
    return {"trust_level": "inferred", "missing_citations": missing,
            "status_if_cited": status, "reason": reason}


def verify_rules(rules: list[dict], primary: dict, lines: list[str]) -> dict:
    """Only called after the snapshot, source identities and citations have been validated."""
    definitions = {}
    for entry in assignments(primary["path"], lines):
        if re.fullmatch(_CONSTANT, entry.name):
            definitions.setdefault(entry.name, []).append(entry)
    results = []
    for number, rule in enumerate(rules, 1):
        cited = {int(r[3:]) for r in rule["citations"] if r.startswith("S1:")}
        claim = _claim(rule["text"])
        if primary["kind"] == "test":
            status, reason, evidence = _UNKNOWN, "test_only", []
        else:
            status, reason, evidence = _check(claim, lines, cited, definitions)
        result = {"rule": number, "status": status, "reason": reason, "evidence": evidence,
                  "unchecked_citations": sorted(set(rule["citations"]) - set(evidence))}
        if reason in ("missing_cited_behavior", "missing_definition"):
            suggestion = _suggest_citations(claim, lines, cited, definitions, rule["citations"])
            if suggestion:
                result["citation_suggestion"] = suggestion
        results.append(result)
    summary = next(v for v in ("contradicted", _UNKNOWN, "supported") if any(r["status"] == v for r in results))
    return {"status": summary, "rules": results, "requires_human_review": True, "tests_executed": False}
