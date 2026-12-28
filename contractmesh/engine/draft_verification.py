"""Check narrow factual claims against cited implementation lines, independently of draft generation."""
from __future__ import annotations

import re

from .draft_examples import PREDICATES, check_example, cited_value
from .draft_scenarios import check_scenario, from_text, parse_scenario
from .java_ranges import clamps, interval_claim
from .limit_values import resolved_assignments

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
_LENGTH_EXAMPLES = (
    re.compile(rf"(?:(?:a|an|the) )?({_NAME}) (?:of|with) ({_NUMBER}) characters? "
               r"(passes|fails) validation", re.I),
    re.compile(rf"(?:(?:um|uma|o|a) )?({_NAME}) (?:de|com) ({_NUMBER}) caracteres? "
               r"(passa|falha) na validação", re.I),
)
# Bare supplementary characters can be shown directly. Ordinary words must
# be quoted so prose such as "The label field is accepted" stays unresolved.
_LITERAL = r"""("[^"\\]{0,256}"|'[^'\\]{0,256}'|`[^`\\]{0,256}`|[^\s"'`\\]{1,256})"""
_STRING_EXAMPLES = (
    re.compile(rf"(?:(?:a|an|the) )?({_NAME}) {_LITERAL} is (accepted|rejected)", re.I),
    re.compile(rf"(?:(?:o|a|um|uma) )?({_NAME}) {_LITERAL} é (aceit[oa]|rejeitad[oa])", re.I),
)
_UNKNOWN = "insufficient_evidence"


def _claim(text: str, *, java: bool):
    """Match the whole sentence. Never discard conditions or exceptions in prose."""
    text = text.strip().removesuffix(".")
    if m := re.fullmatch(rf"({_CONSTANT})\s*=\s*({_NUMBER})", text):
        return "constant", m[1], "=", int(m[2]), None
    if m := re.fullmatch(rf"({_ACCESS})\s*({_OPERATOR})\s*({_NUMBER}) (?:triggers|lança) ({_NAME})", text):
        return "guard", m[1], m[2], int(m[3]), m[4]
    if m := re.fullmatch(
            rf"(?:[Rr]eject|[Rr]ejeit(?:ar|e)) ({_ACCESS}) (above|below|acima de|abaixo de) ({_NUMBER})", text):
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
    if not java:
        return None
    for pattern in _STRING_EXAMPLES:
        if m := pattern.fullmatch(text):
            value = m[2]
            if value[0] in ("'", '"', "`"):
                value = value[1:-1]
            elif not any(ord(c) > 0xffff for c in value):
                return None
            if not value.isprintable():
                return None
            units = len(value.encode("utf-16-le")) // 2
            outcome = "pass" if m[3].lower() in ("accepted", "aceito", "aceita") else "fail"
            return "string_literal", m[1] + ".length()", outcome, units, value
    for pattern in _LENGTH_EXAMPLES:
        if m := pattern.fullmatch(text):
            outcome = "pass" if m[3].lower() in ("passes", "passa") else "fail"
            return "length_example", m[1] + ".length()", outcome, int(m[2]), None
    return None


def _direct_string_guard(lines, n, subject):
    """Restrict point examples to the first statement of a simple String validator."""
    previous = n - 2
    while previous >= 0 and not lines[previous].strip():
        previous -= 1
    if previous < 0:
        return False
    field = re.escape(subject.removesuffix(".length()"))
    signature = re.search(rf"\b{_NAME}\s*\(\s*(?:final\s+)?(java\.lang\.)?String\s+{field}\s*\)\s*\{{\s*$",
                          lines[previous])
    if not signature:
        return False
    shadow = r"\b(?:class|record|interface|enum)\s+String\b|\bimport\s+(?!java\.lang\.)[\w.]+\.String\s*;"
    return bool(signature[1]) or not any(re.search(shadow, line) for line in lines)


def _matches(kind, subject, op, lines, cited):
    """Yield the expression and lines needed to support this specific subject."""
    for n in sorted(cited):
        line = lines[n - 1]
        if kind in ("guard", "negated_guard", "length_example", "string_literal"):
            match = _IF.fullmatch(line)
            if not match:
                continue
            if match[1] != subject:
                # An acronym in prose may name a lowercase parameter. The guard
                # and method signature must still agree exactly in Java.
                if (kind != "string_literal" or not subject.removesuffix(".length()").isupper()
                        or match[1] != subject.lower()):
                    continue
            if kind == "guard" and op[0] in "<>" and match[2][0] != op[0]:
                # An upper bound says nothing about a lower bound. Keep > vs >= comparable.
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


def _check_interval(interval, lines, cited, definitions):
    matches = [(n, clamp) for n, clamp in clamps(lines, sorted(cited)) if interval.matches(clamp)]
    if len(matches) != 1:
        return _UNKNOWN, "ambiguous_evidence" if matches else "missing_cited_behavior", [], None
    n, clamp = matches[0]
    used = {n}
    low, error = cited_value(clamp.lower, definitions, cited, used)
    if error:
        return _UNKNOWN, error, [], None
    high, error = cited_value(clamp.upper, definitions, cited, used)
    if error:
        return _UNKNOWN, error, [], None
    low, high = int(low), int(high)
    if low > high:
        return _UNKNOWN, "invalid_range", [], None
    refs = [f"S1:{line}" for line in sorted(used)]
    actual = {"minimum": low, "maximum": high}
    if (low, high) != (interval.minimum, interval.maximum):
        return "contradicted", "range_mismatch", refs, actual
    return "supported", "range_match", refs, actual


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
    if kind in ("length_example", "string_literal"):
        line = min(used)
        operand = _IF.fullmatch(lines[line - 1])[1]
        if not _direct_string_guard(lines, line, operand):
            return _UNKNOWN, "unsupported_guard_context", []
    value, error = cited_value(value, definitions, cited, used)
    if error:
        return _UNKNOWN, error, []
    refs = [f"S1:{n}" for n in sorted(used)]
    if kind in ("length_example", "string_literal"):
        # The claimed length is an input, not a replacement for the threshold.
        if not PREDICATES[actual_op](expected, int(value)):
            return _UNKNOWN, "no_matching_rejection", []
        return ("contradicted" if op == "pass" else "supported"), "length_rejected", refs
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
    # Resolve each candidate's actual declaration before deciding uniqueness.
    required = None
    kind, subject, op = claim[:3]
    for actual_op, value, _, locations in _matches(kind, subject, op, lines, range(1, len(lines) + 1)):
        if kind == "negated_guard" and actual_op != op:
            continue
        if not value.isdecimal():
            entries = definitions.get(value, [])
            if len(entries) != 1:
                continue
            locations.update(entries[0].evidence_lines)
        if cited < locations:
            if required is not None:
                return None
            required = locations
    if required is None:
        return None
    missing = [f"S1:{line}" for line in sorted(required - cited)]
    if len(citations) + len(missing) > 10:
        return None
    status, reason, _ = _check(claim, lines, required, definitions)
    if status == _UNKNOWN:
        return None
    return {"trust_level": "inferred", "missing_citations": missing,
            "status_if_cited": status, "reason": reason}


def verify_rules(rules: list[dict], primary: dict, lines: list[str], *, source: str | None = None) -> dict:
    """Only called after the snapshot, source identities and citations have been validated."""
    # Explicit calls name the method and parameters, so operands can also be
    # ordinary constants (e.g. UNIT_COST). Keep the limit vocabulary for prose.
    constants = {}
    for entry in resolved_assignments(primary["path"], lines, source=source):
        constants.setdefault(entry.name, []).append(entry)
    definitions = {name: items for name, items in constants.items() if re.fullmatch(_CONSTANT, name)}
    java = primary["path"].endswith(".java")
    results = []
    for number, rule in enumerate(rules, 1):
        cited = {int(r[3:]) for r in rule["citations"] if r.startswith("S1:")}
        structured = "scenario" in rule
        text = rule.get("text", "")
        claim = None if structured else _claim(text, java=java)
        case = parse_scenario(rule["scenario"]) if structured else from_text(primary["path"], text, claim)
        bounds = example = None
        if primary["kind"] == "test":
            status, reason, evidence = _UNKNOWN, "test_only", []
        elif case and (checked := check_scenario(
                case, primary["path"], lines, cited, constants if structured or type(case.expected) is int else definitions,
                source,
                structured=structured)):
            status, reason, evidence, example = checked
        elif structured:
            status, reason, evidence = _UNKNOWN, "unsupported_scenario", []
        elif java and not claim and (interval := interval_claim(text, lines)):
            status, reason, evidence, bounds = _check_interval(interval, lines, cited, definitions)
        elif not claim and (checked := check_example(primary["path"], text, lines, cited, definitions, source)):
            status, reason, evidence, example = checked
        else:
            status, reason, evidence = _check(claim, lines, cited, definitions)
        result = {"rule": number, "status": status, "reason": reason, "evidence": evidence,
                  "unchecked_citations": sorted(set(rule["citations"]) - set(evidence))}
        if structured:
            result["origin"] = "agent"
        if example:
            result["example"] = example
            for key in ("utf16_units", "code_points", "utf8_bytes"):
                if key in example:
                    result[key] = example[key]
        if bounds:
            result["range"] = bounds
        if evidence and claim and claim[0] == "string_literal":
            result["utf16_units"] = claim[3]
        if reason in ("missing_cited_behavior", "missing_definition"):
            suggestion = _suggest_citations(claim, lines, cited, definitions, rule["citations"])
            if suggestion:
                result["citation_suggestion"] = suggestion
        results.append(result)
    summary = next(v for v in ("contradicted", _UNKNOWN, "supported") if any(r["status"] == v for r in results))
    return {"status": summary, "rules": results, "requires_human_review": True, "tests_executed": False}
