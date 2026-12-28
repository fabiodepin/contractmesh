"""Advisory Java field evidence. Never promote lexical matches to checks."""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .index_policy import IndexPolicy
from .pr_diagnostics import DecisionIndex, is_test_path
from .referenced_anchors import masked_lines
from .spec_conflicts import is_authority
from .spec_extraction import visible_lines

_NUMBER = r"(?:0|[1-9](?:_?\d){0,11})"
_INITIALIZER = re.compile(
    rf"\s*(?:(?:public|protected|private|static|final)\s+)*(?:int|long|Integer|Long)\s+"
    rf"([a-zA-Z_]\w*)\s*=\s*({_NUMBER})[Ll]?\s*;\s*"
)
_FALLBACK = re.compile(rf"\?\s*(?:\w+\.)?get([A-Z]\w*)\(\)\s*:\s*({_NUMBER})[Ll]?\s*[,);]")
_ANNOTATION = re.compile(r"\s*@(\w+)(?:\(([^()]*)\))?\s*")
_FIELD = re.compile(r"\s*(?:private|public|protected)\s+(?:final\s+)?[\w.<>?\[\]]+\s+(\w+)\s*;\s*")
_MESSAGE = re.compile(r'\bmessage\s*=\s*"([A-Z][A-Z_0-9]{3,79})"')
_PARAMETER = re.compile(rf"(?:^|,)\s*(?:(min|max|value)\s*=\s*)?({_NUMBER})[Ll]?\s*(?=,|$)")


@dataclass(frozen=True)
class _Field:
    name: str
    operation: str
    value: int
    line: int
    declaration: int
    message: str = ""


def _fields(path, text):
    """Keep the annotation, the actual field, and the operation together."""
    lines = masked_lines(path, text)
    raw = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    pending = []
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        if annotation := _ANNOTATION.fullmatch(line):
            kind, args = annotation.groups()
            for param, value in _PARAMETER.findall(args or ""):
                if kind in {"Min", "Max"} and param in {"", "value"}:
                    operation = kind
                elif param in {"min", "max"}:
                    operation = f"{kind}.{param}"
                else:
                    continue
                # The literal is used only as a lookup key, never as a rule.
                message = _MESSAGE.search(raw[n - 1]) if re.search(r"\bmessage\s*=", line) else None
                pending.append((operation, int(value), n, message[1] if message else ""))
            continue
        if pending and (field := _FIELD.fullmatch(line)):
            for operation, value, source, key in pending:
                yield _Field(field[1], operation, value, source, n, key)
        pending.clear()
        if match := _INITIALIZER.fullmatch(line):
            name, value = match.groups()
            role = name.split("_", 1)[0].lower() if name.isupper() else "default"
            yield _Field(name, role if role in {"min", "max", "default"} else "constant", int(value), n, n)
        elif match := _FALLBACK.search(line):
            name, value = match.groups()
            yield _Field(name[:1].lower() + name[1:], "fallback", int(value), n, n)


def _replacements(path, before, after):
    """Match the same guard with a literal on one side and a named constant on the other."""
    def guards(text, operand):
        pattern = re.compile(rf"[<>]=?\s*({operand})\b")
        for n, line in enumerate(masked_lines(path, text), 1):
            if match := pattern.search(line):
                yield (line[:match.start(1)], line[match.end(1):]), n, match[1]

    old = defaultdict(list)
    for key, number, value in guards(before, _NUMBER):
        old[key].append((number, int(value)))
    matches = defaultdict(list)
    for key, _, name in guards(after, r"[A-Z][A-Z0-9_]+"):
        if len(old[key]) == 1:
            n, value = old[key][0]
            matches[name].append(_Field(name, "condition", value, n, n))
    return {name: items[0] for name, items in matches.items() if len(items) == 1}


def _changes(path, before, after):
    def grouped(text):
        result = defaultdict(list)
        for field in _fields(path, text):
            key = field.name, field.operation.split(".")[-1]
            result[key].append(field)
        return result

    old = grouped(before)
    replacements = None
    for key, fields in grouped(after).items():
        if len(fields) != 1 or len(old[key]) > 1:
            continue
        current = fields[0]
        if not old[key]:
            if current.name.isupper() and "_" in current.name:
                if replacements is None:
                    replacements = _replacements(path, before, after)
                yield replacements.get(current.name), current
            continue
        prior = old[key][0]
        if (prior.operation, prior.value) != (current.operation, current.value):
            yield prior, current


# Normalize identifiers and a small set of bilingual domain-neutral terms.
_ALIASES = {"nome": "name", "equipes": "team", "equipe": "team", "teams": "team",
            "organizacoes": "organization", "organizacao": "organization", "organizations": "organization",
            "atividade": "activity", "day": "days", "dias": "days", "dia": "days",
            "minimum": "min", "floor": "min", "maximum": "max", "padrao": "default"}
_UNITS = {"ms", "mb", "gb", "kb", "days", "hours", "seconds", "minutes", "bytes"}
_GENERIC = {"public", "request", "dto", "create", "update", "upsert", "response", "service", "configuration"}


def _tokens(text):
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    text = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    return {_ALIASES.get(w, w) for w in re.findall(r"[a-z]+|\d+", text)}


def _sections(text):
    heading, previous = set(), []
    for number, line in visible_lines(text):
        if line.startswith(("#", "**")):
            heading, previous = _tokens(line), []
        tokens = _tokens(line)
        if not line.startswith(("#", ">")) and re.search(r"\d", line):
            yield number, line, tokens, heading, set().union(*previous[-2:])
        previous.append(set().union(*(_tokens(k) for k in re.findall(r"`(\w+)`", line))))


def _score(item, prior, owner, section, linked):
    """Require a field identity or a scoped validation key. Numbers alone never link."""
    _, text, tokens, heading, nearby = section
    old_value = prior is not None and str(prior.value) in tokens
    if (item.message and prior and item.message == prior.message and f"`{item.message}`" in text
            and old_value and owner & heading):
        return 100
    if not linked:
        return 0
    words = _tokens(item.name) - {"max", "min", "default"}
    unit = words & _UNITS
    subjects = words - unit
    if not subjects or (unit and not unit <= tokens):
        return 0
    identifiers = [_tokens(key) for key in re.findall(r"`(\w+)`", text)]
    exact = _tokens(item.name) in identifiers or words in identifiers
    if not exact:
        if not (subjects & tokens and subjects <= tokens | nearby):
            return 0
        if not unit or (prior and not old_value and str(item.value) not in tokens):
            return 0
    operation = item.operation.split(".")[-1].lower()
    # Prefer the baseline, including a literal at the appropriate end of an interval.
    interval = False
    if prior and operation in {"min", "max"}:
        left, right = (str(prior.value), r"\d+") if operation == "min" else (r"\d+", str(prior.value))
        interval = bool(re.search(rf"\b{left}\s*[-–…]\s*{right}\b", text))
    # Context can disambiguate a role, but never substitute for the measured subject.
    if not exact and subjects - tokens and not any(
            re.search(rf"\b{word}\b\W*\d+", text, re.I) for word in subjects & tokens):
        return 0
    with_unit = any(re.search(rf"\d\s*{word}\b", text, re.I) for word in unit)
    return (5 * with_unit + 40 * exact + 15 * old_value + 8 * interval + 6 * (operation in tokens)
            + 4 * (subjects <= tokens) + 2 * (str(item.value) in tokens) + 1)


def field_links(index: DecisionIndex, previous: dict[str, str], policy: IndexPolicy | None = None):
    """Infer unique destination citations. Ambiguous matches stay unresolved."""
    sections = {}
    eligible = {k: d for k, d in index.documents.items() if is_authority(d) or d.get("trust_level") == "partial"}
    for path, before in sorted(previous.items()):
        if not path.endswith(".java") or is_test_path(path):
            continue
        repo = index.repos.get(path) or (policy.resolve_repo(path)[0] if policy else None)
        if not repo and path not in index.anchors:
            continue
        after = (index.root / path).read_text(encoding="utf-8", errors="replace")
        if (max(len(before), len(after)) > 512_000 or max(before.count("\n"), after.count("\n")) >= 10000
                or "\0" in before or "\0" in after):
            continue
        stem = Path(path).stem
        if path not in index.anchors:
            # Even with an exhausted anchor budget, a scoped validation key can be cited.
            declaration = re.compile(rf"\bclass\s+{re.escape(stem)}\b")
            if not all(any(declaration.search(line) for line in masked_lines(path, src)) for src in (before, after)):
                continue
        owner = _tokens(stem) - _GENERIC
        for prior, item in _changes(path, before, after):
            matches = []
            for key, doc in eligible.items():
                linked = key in index.links[path]
                if not linked and not (item.message and repo and doc.get("repo") == repo
                                       and item.message in index.text(key)):
                    continue
                if key not in sections:
                    sections[key] = list(_sections(index.text(key)))
                for section in sections[key]:
                    if score := _score(item, prior, owner, section, linked):
                        matches.append((score, key, section[0]))
            matches.sort(reverse=True)
            if not matches or (len(matches) > 1 and matches[0][0] == matches[1][0]):
                continue
            _, key, number = matches[0]
            doc = eligible[key]
            units = _tokens(item.name) & _UNITS
            yield {"path": path, "line": item.line, "field_line": item.declaration,
                   "field": item.name, "operation": item.operation, "value": item.value,
                   "unit": next(iter(units)) if len(units) == 1 else None,
                   "previous": prior.value if prior else None, "previous_line": prior.line if prior else None,
                   "previous_operation": prior.operation if prior else None,
                   "advisory": True, "trust_level": "inferred",
                   "evidence": {"path": doc["path"], "doc_id": key, "line": number,
                                "trust_level": doc["trust_level"]}}
