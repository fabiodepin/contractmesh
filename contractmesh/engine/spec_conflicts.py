"""Conservative, line-addressable comparisons for proposed quantitative changes."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from .check_coverage import CheckCoverage
from .spec_extraction import proposed_statements, visible_lines


def is_authority(doc: dict) -> bool:
    """Only current contracts and decisions can supply a constraint."""
    trust = {"contract": "confirmed", "adr": "accepted"}.get(doc["kind"])
    return (trust is not None and doc.get("trust_level") == trust
            and (doc.get("status") or "").lower() in {"", "active", "approved", "confirmed", "accepted"})


_WORD = r"[^\W\d_]\w{0,63}"
_INT = r"\d{1,9}(?!\w|[.,]\d)"
_DOZEN = r"(?:dozens?|d[uú]zias?)"
# A decision must state its bound in base units, even when the field precedes it.
_BOUND = rf"{_INT}(?!\s+{_DOZEN}\b)"
_VALUES = {"one": 1, "single": 1, "two": 2, "both": 2, "three": 3, "four": 4, "five": 5,
           "um": 1, "uma": 1, "dois": 2, "duas": 2, "ambos": 2, "ambas": 2}
_NUM = rf"(?:{_INT}|{'|'.join(_VALUES)})"
_MAX = r"(?:max(?:imum)?|máxim[oa]|máx|at most|no more than|no máximo|limit[e]?)\b\.?(?: of| de)?"
_MIN = r"(?:min(?:imum)?|mínim[oa]|mín|at least|no mínimo|pelo menos)\b\.?(?: of| de)?"
_TABLE_MAX = re.compile(rf"\b{_MAX}\s*[:=]?\s*({_BOUND})\b")
_TABLE_MIN = re.compile(rf"\b{_MIN}\s*[:=]?\s*({_BOUND})\b")
_PROSE_MAX = re.compile(rf"\b{_MAX}\s*[:=]?\s*({_BOUND})\s+({_WORD})")
_PROSE_MIN = re.compile(rf"\b{_MIN}\s*[:=]?\s*({_BOUND})\s+({_WORD})")
_FIELD_MAX = re.compile(rf"\b({_WORD})\s+(?:must not exceed|cannot exceed|não pode exceder|<=|≤)\s*({_BOUND})")
_FIELD_MIN = re.compile(rf"\b({_WORD})\s+(?:must be at least|cannot be below|deve ser no mínimo|>=|≥)\s*({_BOUND})")
_COST = re.compile(
    rf"\b(?:creating (?:a|an)|each|every|cada|criar (?:um|uma))\s+({_WORD})"
    rf"(?:\s+with\s+{_WORD})?\s+(?:consumes|uses|requires|consome|requer)\s+({_NUM})\s+({_WORD})"
)
_CHARACTERS = {"character", "characters", "caractere", "caracteres"}
_REQUEST = re.compile(
    rf"\b(?:allow|permit|support|return|show|display|send|accept|permitir|retornar|exibir|aceitar|suportar)s?\s+"
    rf"(?:(?P<subject>(?:{_WORD}\s+){{1,4}})(?:with|com)\s+)?"
    rf"(?:(?:up to|at most|até|no máximo|at least|no mínimo|pelo menos)\s+)?(?P<count>{_INT})\s+"
    rf"(?:(?P<dozen>dozen|d[uú]zias?\s+de)\s+)?(?P<unit>{_WORD})\b"
)
_MODAL = re.compile(r"^(?:(?:the )?\w+ (?:must|shall)|(?:[oa] )?\w+ deve)\s+")
_RETENTION = re.compile(
    rf"(?:retain {_WORD} for|reter {_WORD} por) ({_INT}) (days?|dias?|hours?|horas?)\.?"
)
_DAY_SCALE = re.compile(
    r"(?:(?:retention is measured in elapsed hours|a retenção é medida em horas corridas)\. )?"
    rf"(?:one day equals|1 day =|um dia equivale a|1 dia =) ({_INT}) (?:hours|horas)\.?"
)
_REFUND = re.compile(
    rf"(?:after refunding|após reembolsar) ({_NUM}) ({_WORD}) (?:to a balance of|a um saldo de) "
    rf"({_NUM}) ({_WORD}), (?:create|criar) ({_NUM}) ({_WORD})\.?"
)
_ALTERNATIVE = re.compile(r"\b(?:or|ou|unless|except|exceto|salvo)\b")
_CREATE = re.compile(
    rf"\b({_NUM})\s+"
    rf"(?:(?:concurrent|simultaneous|parallel|simultâneos|simultâneas)\s+)?({_WORD})"
    rf"\s+(?:creations? (?:to )?(?:complete|succeed)|(?:is |are |will be |shall be |must be )created|"
    rf"(?:são |serão )criad[oa]s)\b"
)
_CREATE_DIRECT = re.compile(
    rf"\b(?:create|criar)\s+({_NUM})\s+(?:concurrent\s+)?({_WORD})\b"
)
_REMAINING = re.compile(
    rf"\b({_NUM})\s+(?:(?:free|available|remaining)\s+)?({_WORD})\s+"
    r"(?:remains?|left|(?:is |are )?(?:available|remaining|free)|disponíve(?:l|is))\b"
)
_CONTENTION = re.compile(
    rf"\bcompete for (?:the )?({_NUM})\s+(?:{_WORD}\s+){{0,2}}({_WORD})\s*(?:[,.;]|then|$)"
)
_NEGATIVE = re.compile(
    r"\b(?:not|never|cannot|reject\w*|deny|block\w*|prevent\w*|fail\w*|instead|"
    r"não|nunca|rejeit\w*|impedir|bloquear|negar)\b|n't\b"
)
_IGNORE_SECTION = re.compile(
    r"^(?:examples?|history|deprecated|proposed|alternatives?|known gaps|exemplos?|histórico|obsoleto)"
    r"(?:$|:| [—-] )"
)


def _plain(text: str) -> str:
    return text.lower().replace("`", "").replace("**", "").strip()


def _number(value: str) -> int:
    return int(value) if value.isdecimal() else _VALUES[value]


def _singular(word: str) -> str:
    if word.endswith(("xes", "ches", "shes")):
        return word[:-2]
    if word.endswith("ies"):
        return word[:-3] + "y"
    return word[:-1] if word.endswith("s") and not word.endswith(("ss", "us")) else word


def _terms(text: str) -> set[str]:
    """Break up identifiers for ranking equivalent citations, never for comparing values."""
    words = re.findall(r"[^\W\d_]{4,}", re.sub(r"([a-z])([A-Z])", r"\1 \2", text).lower())
    return {_singular(w.removesuffix("ing")) for w in words}


@dataclass(frozen=True)
class Constraint:
    rule: str
    unit: str
    value: int
    item: str = ""


def constraints(text: str, *, include_scales: bool = False):
    """Extract limits with an explicit field or unit. Ignore examples and code."""
    skip_depth = 0
    section = ""
    section_start = 0
    for line, raw in visible_lines(text):
        text_line = _plain(raw)
        if heading := re.match(r"^(#{1,6})\s+(.+)", text_line):
            section = heading[2]
            section_start = line
            depth = len(heading[1])
            if not skip_depth or depth <= skip_depth:
                skip_depth = depth if _IGNORE_SECTION.match(heading[2]) else 0
            continue
        if skip_depth or len(raw) > 2000 or text_line.startswith(">"):
            continue
        source = {"line": line, "text": raw, "section": section}
        if include_scales:
            source["section_start"] = section_start
            if m := _DAY_SCALE.fullmatch(text_line):
                yield Constraint("day_hours", "hours", int(m[1])), source
                continue
        if text_line.startswith("|"):
            cells = text_line.strip("|").split("|")
            field = cells[0].strip()
            if re.fullmatch(_WORD, field) and (m := _TABLE_MAX.search(cells[-1])):
                yield Constraint("upper_bound", field, int(m[1])), source
            if re.fullmatch(_WORD, field) and (m := _TABLE_MIN.search(cells[-1])):
                yield Constraint("lower_bound", field, int(m[1])), source
            continue
        if m := _COST.search(text_line):
            yield Constraint("capacity", _singular(m[3]), _number(m[2]), _singular(m[1])), source
        if m := _FIELD_MAX.search(text_line):
            yield Constraint("upper_bound", m[1], int(m[2])), source
        elif m := _PROSE_MAX.search(text_line):
            yield Constraint("upper_bound", m[2], int(m[1])), source
        if m := _FIELD_MIN.search(text_line):
            yield Constraint("lower_bound", m[1], int(m[2])), source
        elif m := _PROSE_MIN.search(text_line):
            yield Constraint("lower_bound", m[2], int(m[1])), source


def _outcome(text: str) -> str:
    """Isolate the response, including conditions inside Kiro headings and THEN steps."""
    text = re.sub(r"^(?:requirement|requisito)\s+\d+\b\s*[:.–—-]?\s*", "", text)
    text = re.split(r"\b(?:then|então)\b", text, maxsplit=1)[-1].strip()
    if re.match(r"^(?:given|dad[oa]s?)\b", text):
        return ""
    if not re.match(r"^(?:when|if|quando|se)\b", text):
        return text
    # Without THEN, require one clearly separated, affirmative result.
    clauses = re.split(r",\s+", text)
    if len(clauses) != 2 or "?" in text:
        return ""
    response = clauses[1]
    modal = _MODAL.match(response)
    start = modal.end() if modal else 0
    return response if _REQUEST.match(response, start) or _RETENTION.fullmatch(response, start) else ""


def _comparison_unit(rule: str, unit: str) -> str:
    if rule != "capacity" and unit in {"hour", "hours", "hora", "horas"}:
        return "hours"
    return "characters" if rule != "capacity" and unit in _CHARACTERS else unit


def _quantities(statement: dict, steps: list[dict]):
    text = _plain(statement["text"])
    outcome = _outcome(text)
    if not outcome or _NEGATIVE.search(outcome) or "?" in outcome:
        return
    # A completed refund and the starting balance must belong to one outcome.
    # Do not reuse a pre-refund balance from a separate scenario step.
    if m := _REFUND.fullmatch(outcome):
        refund, initial = _number(m[1]), _number(m[3])
        unit = _singular(m[2])
        if unit == _singular(m[4]) and initial + refund <= 999_999_999:
            capacity = _singular(m[6]), initial + refund
            yield ("capacity", unit, _number(m[5]), capacity), {"balance": {"initial": initial, "refund": refund}}
        return
    if m := _RETENTION.fullmatch(_MODAL.sub("", outcome)):
        if re.search(r"\b(?:nothing|none|nada|no)\b", outcome):
            return
        count = int(m[1])
        details = {}
        if m[2].startswith(("day", "dia")):
            # A tentative scale must be confirmed in the same section as the bound.
            if count * 24 > 999_999_999:
                return
            details = {"conversion": {"unit": "days", "count": count, "multiplier": 24}}
        for rule in ("upper_bound", "lower_bound"):
            yield (rule, "hours", count, None), details
        return
    if m := _REQUEST.search(outcome):
        unit = m["unit"]
        if _ALTERNATIVE.search(outcome) or _REQUEST.search(outcome, m.end()):
            return
        if m["subject"] and (unit not in _CHARACTERS or m["subject"].startswith("no ")):
            return
        if re.fullmatch(_DOZEN, unit) or unit in {"of", "de"}:
            return
        count = int(m["count"])
        details = {}
        if m["dozen"]:
            details = {"conversion": {"count": count, "multiplier": 12}}
            count *= 12
            if count > 999_999_999:
                return
        # The proposed endpoint must fit the documented range. A minimum
        # above the current maximum (or the reverse) leaves no overlap.
        for rule in ("upper_bound", "lower_bound"):
            yield (rule, unit, count, None), details
    created = _CREATE.search(outcome) or _CREATE_DIRECT.search(outcome)
    if not created:
        return
    context = " ".join([*(_plain(s["text"]) for s in steps), text])
    if re.search(r"\b(?:refund\w*|reembols\w*)\b", context):
        return
    remaining = _REMAINING.search(context) or _CONTENTION.search(context)
    if remaining:
        capacity = _singular(created[2]), _number(remaining[1])
        yield ("capacity", _singular(remaining[2]), _number(created[1]), capacity), {}


def _closest(evidence: list[dict], proposal: list[dict]) -> list[dict]:
    """Prefer the matching operation when several sections repeat the very same limit."""
    if len(evidence) < 2:
        return evidence
    terms = _terms(" ".join(s["text"] for p in proposal for s in [p, *p["context"]]))
    scores = [len(terms & _terms(e["section"] + " " + e["text"])) for e in evidence]
    best = max(scores)
    return [e for e, score in zip(evidence, scores) if score == best]


def decision_scopes(files: list[dict], refs: list[dict], decisions: set[str]) -> dict:
    """Use local citations first. A sibling delta's decisions are not shared defaults."""
    cited = defaultdict(set)
    for ref in refs:
        for loc in ref["locations"]:
            cited[loc["path"]].update(decisions.intersection(ref.get("doc_ids", [])))
    dedicated = set()
    shared = set()
    for doc in files:
        destination = dedicated if doc["change_spec"]["artifact"] == "delta" else shared
        destination.update(cited[doc["path"]])
    default = shared or decisions.difference(dedicated)
    return {d["path"]: cited[d["path"]] or default for d in files}


def _claims(files: list[dict]):
    for doc in files:
        for statement, req, context in proposed_statements(doc["change_spec"]):
            for quantity, details in _quantities(statement, context):
                yield quantity, {
                    "path": doc["path"], "line": statement["line"], "text": statement["text"],
                    "requirement_id": req, "context": context,
                    **details,
                }


def check_conflicts(files: list[dict], sources: list[dict], texts: dict[str, str], refs: list[dict]) -> dict:
    """Return advisory findings. No comparison can establish compliance."""
    decisions = {d["id"] for d in sources if d["kind"] in {"contract", "adr"}}
    scopes = decision_scopes(files, refs, decisions)
    by_unit = defaultdict(list)
    scales = defaultdict(dict)
    for doc in sources:
        if not is_authority(doc):
            continue
        for constraint, source in constraints(texts[doc["path"]], include_scales=True):
            unit = _comparison_unit(constraint.rule, constraint.unit)
            key = constraint.rule, unit, constraint.item
            citation = {"doc_id": doc["id"], "path": doc["path"], **source,
                        "kind": doc["kind"], "trust_level": doc["trust_level"]}
            section = doc["path"], citation.pop("section_start")
            if constraint.rule == "day_hours":
                scales[section][constraint.value] = citation
            else:
                by_unit[key].append((constraint.value, citation, section))

    comparisons = set()
    findings = {}
    coverage = CheckCoverage(d["path"] for d in files)
    # A request for one quantity probes both bounds. One matching bound is
    # sufficient, but a conflicting set of limits still needs human review.
    claims = set()
    checked = set()
    ambiguous = set()
    for (rule, unit, count, capacity), claim in _claims(files):
        location = (claim["path"], claim["line"], unit)
        claims.add(location)
        scope = scopes[claim["path"]]
        item = capacity[0] if capacity else ""
        limits = defaultdict(list)
        match_unit = _comparison_unit(rule, unit)
        conversion = claim.get("conversion", {})
        days = conversion.get("unit") == "days"
        for value, source, section in by_unit[rule, match_unit, item]:
            if source["doc_id"] not in scope:
                continue
            if days:
                factors = scales.get(section, {})
                if len(factors) > 1:
                    ambiguous.add(location)
                if set(factors) != {conversion["multiplier"]}:
                    continue
                source = {**source, "scale": factors[conversion["multiplier"]]}
            limits[value].append(source)
        # Different limits for the same field may describe separate operations.
        if len(limits) != 1 or (days and location in ambiguous):
            if limits:
                ambiguous.add(location)
            continue
        checked.add(location)
        coverage.checked(claim["path"], "proposal")
        value, evidence = next(iter(limits.items()))
        if days:
            count *= conversion["multiplier"]
        proposed = count * value if capacity else count
        limit = capacity[1] if capacity else value
        key = rule, match_unit, item, proposed, limit, value, frozenset(scope)
        comparisons.add(key)
        if not violates_bound(rule, proposed, limit):
            continue
        finding = findings.setdefault(key, {
            "rule": rule, "unit": unit, "proposed": proposed, "limit": limit,
            "operator": "<" if rule == "lower_bound" else ">",
            "proposal": [], "evidence": evidence,
        })
        if capacity:
            finding.update(item=item, count=count, per_item=value)
        if days:
            finding["evidence"] = evidence
        finding["proposal"].append(claim)
    for finding in findings.values():
        citations = _closest(finding["evidence"], finding["proposal"])
        # Keep the scale with its bound even when lexical ranking prefers the bound.
        finding["evidence"] = []
        for source in citations:
            source = source.copy()
            scale = source.pop("scale", None)
            finding["evidence"].append(source)
            if scale and scale not in finding["evidence"]:
                finding["evidence"].append(scale)
    for location in sorted((claims - checked) | ambiguous):
        path, line, unit = location
        reason = "ambiguous_constraint" if location in ambiguous else "no_matching_constraint"
        coverage.skipped(path, reason, line=line, unit=unit)
    for path in sorted(set(scopes) - {claim[0] for claim in claims}):
        coverage.skipped(path, "no_supported_quantity")
    status = "no_conflict_detected" if comparisons else "not_assessed"
    return {
        "behavior_checked": bool(comparisons),
        "coverage": coverage.report(),
        "conflict_check": {
            "status": "potential_conflict" if findings else status,
            "comparisons": len(comparisons), "advisory": True,
        },
        "potential_conflicts": list(findings.values()),
    }


def violates_bound(rule: str, value: int, limit: int) -> bool:
    return value < limit if rule == "lower_bound" else value > limit
