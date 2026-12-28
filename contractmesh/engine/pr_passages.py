"""Bounded, optional reading suggestions inside already linked decisions."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from .pr_evidence import eligible_source
from .pr_method_evidence import METHOD as _METHOD, MethodEvidence, method_evidence
from .pr_route_rules import Authorization, authorization, authorization_matches
from .source_mask import mask_source
from .spec_conflicts import is_authority
from .spec_extraction import visible_lines

_WIDTH = 400
DOCUMENT_LIMIT = 3
_EXCERPTS = 5
_SUGGESTIONS = 2
_METADATA = re.compile(r"^[*_ ]*(?:status|scope|ticket|owner|version|last updated|updated)[* _]*:", re.I)
_TABLE_RULE = re.compile(r"\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?")
_WORD = re.compile(r"\b[A-Za-z_]\w*\b")
_COMPOUND = re.compile(r"[a-z][A-Z]|[a-zA-Z]_[a-zA-Z]")
_ENUM = re.compile(r"\b[A-Z][A-Z0-9_]{2,}\b")
_CHAIN = re.compile(r"`(\w+(?:\.\w+){2,})`")
_MAPPING = re.compile(r'@(Get|Post|Put|Patch|Delete)Mapping\(\s*(?:(?:path|value)\s*=\s*)?"(/[^"]*)"')
_ROOT = re.compile(r'@RequestMapping\(\s*(?:(?:path|value)\s*=\s*)?"(/[^"]*)"')
_CONDITION = re.compile(
    r"""(\w+)\s*:\s*(\w+)\.\w+\s*={2,3}\s*['"]([A-Z][A-Z_0-9]+)['"]\s*\?\s*(true|false)\b"""
)
_QUALIFIED = re.compile(r"\b(\w+)\.([A-Z][A-Z0-9_]{2,})\b")
_RULE = re.compile(r"\b(?:must|shall|require[sd]?|cannot|reject(?:s|ed)?|not|deve[m]?|exige|não)\b", re.I)
_LABEL = re.compile(r"^(?:[-*+]|\d+[.)])?\s*[*`]*([A-Z][A-Z0-9_]+)\b")
_CALL = re.compile(r"\b(?:(\w+)\s*\.\s*)?(\w+)\s*\(")
_QUALIFIER = re.compile(r"(?:By|Using|With|Via)([A-Z]\w*)|_(?:by|using|with|via)_(\w+)")
_GENERIC = frozenset("service impl model entity request response data object result list item".split())
_SKIP = frozenset("get set new var val const null true false return public protected private static final "
                  "string int void boolean number function this import from default class export await async "
                  "throw case try catch else name value type length".split())


def _terms(text):
    split = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text.replace("_", " "))
    return {s.lower() for s in _WORD.findall(split) if len(s) >= 3} - _SKIP


@dataclass
class Operation:
    main: set[str]
    nearby: set[str]
    names: set[str]
    enums: set[str]
    adjacent_enums: set[str]
    method: str
    method_terms: set[str]
    calls: tuple[tuple[str, str, str], ...]
    route: tuple[str, str] | None
    auth: Authorization | None
    condition: tuple[str, ...] | None
    refactoring: MethodEvidence | None
    optional: bool


def _context(code, n):
    """Stay within the local declaration when borrowing nearby names."""
    for direction in (-1, 1):
        for step in range(1, 4):
            j = n + direction * step
            if not 0 <= j < len(code):
                break
            line = code[j][:_WIDTH]
            if _METHOD.match(line) or line.strip() == "}":
                break
            yield line


def _route(lines, code, n, roots):
    """Only bind literal mappings in the annotation block, never a sibling handler."""
    if len(roots) > 1:
        return None
    for j in range(n, max(-1, n - 4), -1):
        if re.search(r"[;{}]", code[j]):
            break
        m = _MAPPING.search(lines[j][:_WIDTH])
        if m and code[j][m.start():].startswith("@"):
            return m[1].upper(), (roots[0].rstrip("/") if roots else "") + m[2]
    return None


def operations_for_rows(path, rows, before, after):
    if not eligible_source(path):
        return
    refactorings = method_evidence(path, rows, before, after)
    for side, data in (("head", after), ("merge_base", before)):
        selected = {r["line"] - 1: i for i, r in enumerate(rows) if r["side"] == side}
        if not selected:
            continue
        raw = data.decode("utf-8", errors="replace")
        lines = raw.splitlines()
        code = mask_source(path, raw).splitlines()
        if len(lines) != len(code):
            continue
        roots = [m[1] for n, line in enumerate(lines) if (m := _ROOT.search(line))
                 and code[n][m.start():].startswith("@RequestMapping")]
        method, indent = "", -1
        for n, line in enumerate(code):
            if not line.strip():
                continue
            spaces = len(line) - len(line.lstrip())
            if spaces <= indent:
                method = ""
            if match := _METHOD.match(line[:_WIDTH]):
                method, indent = match[1], spaces
            if n not in selected or re.match(r"\s*(?:import|package)\b", line):
                continue
            main = line[:_WIDTH]
            near = " ".join(_context(code, n))
            condition = _CONDITION.search(lines[n][:_WIDTH])
            enums = set(_ENUM.findall(main))
            owners = {name for name, _ in _QUALIFIED.findall(main)}
            siblings = {state for owner, state in _QUALIFIED.findall(near) if owner in owners}
            calls = tuple((m[1] or "", m[2], main[m.end():].split(")", 1)[0])
                          for m in _CALL.finditer(main) if method and m[2] != method and _terms(m[2]))
            yield selected[n], Operation(
                _terms(main), _terms(near), set(_WORD.findall(main)), enums, siblings - enums,
                method, _terms(method), calls, _route(lines, code, n, roots),
                authorization(main, lines[n][:_WIDTH]),
                condition.groups() if condition and main.startswith(condition[1], condition.start()) else None,
                refactorings.get(selected[n]), bool(re.search(r"\brequired\s*[:=]\s*false\b", main)),
            )


@dataclass(frozen=True)
class Passage:
    number: int
    text: str
    column: int
    cropped: bool
    section: int | None
    header: int | None

    def quote(self, doc):
        result = {"path": doc["path"], "doc_id": doc["id"], "trust_level": doc["trust_level"],
                  "line": self.number, "text": self.text[:_WIDTH], "column": self.column}
        if self.cropped or len(self.text) > _WIDTH:
            result["truncated"] = True
        if self.section:
            result["section_line"] = self.section
        if self.header:
            result["table_header_line"] = self.header
        return result


def _lines(content, pinned=()):
    original = content.splitlines()
    section = header = previous = None
    for number, text in visible_lines(content):
        if not previous or previous != number - 1 or "|" not in text:
            header = None
        if _TABLE_RULE.fullmatch(text):
            header = number - 1 if previous == number - 1 and "|" in original[number - 2] else None
            previous = number
            continue
        previous = number
        if text.startswith("#"):
            section = number
        if text.startswith(("#", ">")) or (number not in pinned and (len(text) < 8 or _METADATA.match(text))):
            continue
        indent = original[number - 1].find(text)
        if indent >= 0:  # Never splice a hidden comment into a quoted range.
            yield Passage(number, text, indent + 1, False, section, header)


def _windows(line):
    """Prefer whole sentences. Overlap slices only for a single oversized sentence."""
    if len(line.text) <= _WIDTH:
        yield line
        return
    start = 0
    for boundary in re.finditer(r"(?<=[.!?])\s+|\Z", line.text):
        end = boundary.start()
        for pos in range(start, end, _WIDTH // 2):
            stop = min(end, pos + _WIDTH)
            left = max(start, stop - _WIDTH)
            yield Passage(line.number, line.text[left:stop], line.column + left, True, line.section, line.header)
            if stop == end:
                break
        start = boundary.end()


def _method_action(op, text, names):
    """Look for a called operation, independently of the enclosing method and its owner."""
    if not (op.calls and op.method in names and op.method[0].islower() and _COMPOUND.search(op.method)):
        return False
    owners = re.findall(rf"\b(\w+)\.{re.escape(op.method)}\b", text)
    excluded = op.method_terms | _terms(" ".join(owners)) | _GENERIC
    # A fragment inside another compound identifier is not prose about this action.
    words = {word.lower() for word in names} - excluded
    for receiver, name, argument in op.calls:
        action = _terms(name) - excluded
        if action and name in names and (_COMPOUND.search(name) or receiver in names):
            return True
        if not action & words:
            continue
        if action <= words and len((action | _terms(receiver)) & words) >= 2:
            return True
        # A named qualifier and an independent argument can disambiguate a call.
        qualifier = _QUALIFIER.search(name)
        if (qualifier and _terms(qualifier[1] or qualifier[2]) & words
                and (_terms(argument) - action) & words):
            return True
    return False


def _signal(op, text, names, parts, enums, paragraph):
    """Require operation evidence beyond a file link or a single generic word."""
    ref = op.refactoring
    if ref and f"`{ref.symbol}`" in text:
        if not ref.predicate:
            return 7, "removed_method"
        distinct = _terms(ref.predicate) - _terms(ref.symbol) - _GENERIC
        if len(distinct & parts) >= 2:
            return 7, "extracted_guard"
    if op.route:
        verb, path = op.route
        if re.search(rf"\b{verb}\b[\s`|]*{re.escape(path)}(?=[`\s|]|$)", text):
            return 6, "route_context" if op.auth else "route"
        return None
    common = op.names & names
    shared = op.main & parts
    if op.condition:
        field, owner, literal, value = op.condition
        if (literal in enums and value in names and f"`{field}`" in paragraph
                and re.search(rf"\b{re.escape(owner)}\b", paragraph, re.I)):
            return 5, "conditional_field"
        return None
    if op.method and _method_action(op, text, names):
        return 5, "method"
    for path in _CHAIN.findall(text):
        keys = set(path.lower().split("."))
        if len(keys) >= 3 and keys & op.main and keys <= op.main | op.nearby:
            return 5, "member_path"
    if op.enums & enums:
        if len(op.enums) == 1 and any("_" in word for word in op.enums & enums):
            label = _LABEL.match(text)
            return (5 if label and label[1] in op.enums else 4), "constant"
        if len(op.enums) == 1 and op.adjacent_enums & enums:
            return 4, "state_pair"
        # A collection method often pluralizes the name of its element.
        if len(shared) >= 3 and any(word in op.method_terms or
                                    (len(word) >= 5 and word + "s" in op.method_terms) for word in shared):
            return 4, "scoped_constant"
    if not op.optional and any(_COMPOUND.search(word) and f"`{word}`" in text for word in common):
        if "required" in op.main and re.search(r"\b(?:require[ds]?|obrigatóri[oa])\b", text, re.I):
            return 4, "field_requirement"
    label = _LABEL.match(text)
    if label and label[1].lower() in op.names and len(shared) >= 2 and _RULE.search(text):
        # A cropped sentence can start with a scope label instead of the
        # subject of the paragraph. Require independent support for the subject.
        if not paragraph.startswith(text):
            lead = re.split(r"(?<=[.!?])\s+", paragraph, maxsplit=1)[0]
            title = re.split(r"`|\b(?:is|are|must|requires?|for|with|deve|exige)\b", lead, maxsplit=1, flags=re.I)[0]
            subject = _terms(title) - parts - _GENERIC
            if not subject or not subject & (op.main | op.method_terms | op.nearby):
                return None
        return 3, "qualified_rule"
    return None


def _matches(lines, operations, labels, rows):
    yield from authorization_matches(lines, operations, rows, _windows, _WIDTH)
    for line in lines:
        context = labels.get(line.section, set()) | labels.get(line.header, set())
        for span in _windows(line):
            names = set(_WORD.findall(span.text))
            enums = set(_ENUM.findall(span.text))
            parts = _terms(span.text)
            for i, op in operations.items():
                signal = _signal(op, span.text, names, parts, enums, line.text)
                if signal:
                    strength, reason = signal
                    support = len(parts & op.main) + len(parts & op.method_terms)
                    if reason == "state_pair":
                        support = int(bool(_RULE.search(span.text)))
                    # Section and table context can break a tie, never establish a match.
                    yield i, span, reason, (strength, support, len(context & (op.main | op.method_terms)))


@dataclass(frozen=True)
class Candidate:
    doc_id: str
    span: Passage
    reason: str
    score: tuple[int, int, int]

    def priority(self):
        return self.score, -len(self.span.text), -self.span.number


def _allocate(chosen, pools, matches, pinned, routes):
    selected = {}
    for doc in chosen:
        key = doc["id"]
        # Keep preferred citations, or reserve the leading file-level reference.
        selected[key] = [p for p in pools[key] if p.number in pinned[key]] or pools[key][:1]

    choices = {}
    for i, candidates in matches.items():
        options = [candidates[key] for key in selected if key in candidates]
        options.sort(key=Candidate.priority, reverse=True)
        if options:
            # A section heading can break a tie but cannot supply operation evidence.
            choices[i] = [c for c in options if c.score[:2] == options[0].score[:2]][:_SUGGESTIONS]

    suggestions = defaultdict(list)
    # Allocate one per operation before spending remaining slots on alternatives.
    for rank in range(_SUGGESTIONS):
        for i in sorted(choices):
            if rank >= len(choices[i]):
                continue
            candidate = choices[i][rank]
            key, span = candidate.doc_id, candidate.span
            keep = selected[key]
            if span not in keep:
                if len(keep) >= _EXCERPTS:
                    continue
                keep.append(span)
            suggestions[i].append((key, span, candidate.reason))
    # Use remaining room for the handler description behind a policy citation.
    for i, items in suggestions.items():
        for key, _, _ in items:
            route = routes.get((i, key))
            if route and len(selected[key]) < _EXCERPTS and route.span not in selected[key]:
                selected[key].append(route.span)
    return selected, suggestions


def select_passages(workspace, path, before, after, rows, docs, preferred, direct, *, operations=None):
    """Return the context pool plus ordered, line-scoped suggestions within its budget."""
    if operations is None:
        operations = dict(operations_for_rows(path, rows, before, after)) if direct else {}
    terms = set(re.findall(r"\w{4,}", " ".join(c["text"] for c in rows).lower()))
    pools, best, routes = {}, {}, {}
    matches = defaultdict(dict)
    pinned = {d["id"]: preferred.get((path, d["id"]), set()) for d in docs}
    for doc in docs:
        key = doc["id"]
        content = (workspace / doc["path"]).read_text(encoding="utf-8", errors="replace")
        lines = list(_lines(content, pinned[key]))

        def priority(line):
            overlap = terms.intersection(re.findall(r"\w{4,}", line.text.lower()))
            return line.number not in pinned[key], -len(overlap), line.number

        pools[key] = sorted(lines, key=priority)[:_EXCERPTS]
        best[key] = (0, 0, 0)
        if key not in direct or not operations:
            continue
        context = {n for line in lines for n in (line.section, line.header) if n}
        labels = {n: _terms(text[:_WIDTH]) for n, text in visible_lines(content) if n in context}
        for i, span, reason, score in _matches(lines, operations, labels, rows):
            if span.number in pinned[key]:
                continue
            best[key] = max(best[key], score)
            candidate = Candidate(key, span, reason, score)
            if reason == "route_context" and ((i, key) not in routes or
                                               candidate.priority() > routes[i, key].priority()):
                routes[i, key] = candidate
            if key not in matches[i] or candidate.priority() > matches[i][key].priority():
                matches[i][key] = candidate

    # Field citations and deterministic evidence have priority even when their
    # document scores poorly. Use stable document IDs for otherwise equal ranks.
    def document_priority(doc):
        key = doc["id"]
        return bool(pinned[key]), bool(pinned[key]) and is_authority(doc), best[key], is_authority(doc)

    chosen = sorted(docs, key=document_priority, reverse=True)[:DOCUMENT_LIMIT]
    selected, suggestions = _allocate(chosen, pools, matches, pinned, routes)
    quotes = []
    for doc in chosen:
        key = doc["id"]
        keep = selected[key]
        used = {p.number for p in keep}
        keep.extend(p for p in pools[key] if p.number not in used)
        for span in keep[:_EXCERPTS]:
            quotes.append((key, span, span.quote(doc)))
    return quotes, suggestions
