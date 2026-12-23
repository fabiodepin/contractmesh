"""Corroborate display values with local consumers, never implementation links."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import replace
from typing import Iterator

from .evidence_selection import Evidence, EvidenceContext

LOCALE_DIRS = {"locale", "locales", "i18n", "l10n", "lang", "translations"}

# Match the call or property in unmasked code. Captures in strings and
# comments cannot supply their own executable marker.
_COMPARISON = re.compile(r'"([A-Z]\w*)"\s*(\.equals\()')
_PREFIX = re.compile(r'\bstrings\.HasPrefix\(\s*\w+\s*,\s*"([A-Z]\w*) +"\s*\)')
_REGISTRY = re.compile(r'\.SetStringValue\(\s*"([A-Z]\w*)"\s*,')
_CHANGE = re.compile(r'\.change\(\s*"([A-Z]\w*)"\s*,')
_NAMESPACE = re.compile(r'\b(\w+)\s*=\s*(?:\w+\s*!=\s*null\s*\?\s*)?\w+\.path\(\s*"([\w-]+)"\s*\)')
_TEXT = re.compile(r'\btext\(\s*"([\w-]+)"\s*,\s*"([\w-]+)"\s*\)')
_FALLBACK = re.compile(r'\btext\(\s*(\w+)\s*,\s*"([\w-]+)"\s*,\s*"([A-Z]\w*)"\s*\)')
_KEY_USE = re.compile(
    r"""\b(\w+)\s*:\s*(t\(\s*)?(['"])([\w-]+(?:\.[\w-]+)+)\3"""
)
_VALUES = re.compile(r"`\w+`\s+(?:values|valores)\s*:\s*(?:`\w+`\s*[,/]\s*)*$", re.I)
_ACTION = re.compile(r"\b(?:acções|ações|actions)\s*\((?:`\w+`\s*/\s*)*$", re.I)
_OWNER = re.compile(r"\bUI\s*\(([\w.-]+)\)", re.I)
_SENTENCE = re.compile(r"[.!?]\s+")
_DISPLAY = re.compile(r"\b(?:header meta|bloco|block|autor|author|tempo total|labels?|esquerda|direita)\b", re.I)
_DIRECT = {"comparison": "literal", "prefix": "literal", "registry": "configuration", "slot": "literal"}


def _unique_object(pairs: list[tuple]) -> dict:
    """Discard duplicate branches without hiding unrelated translations."""
    obj = {}
    for key, value in pairs:
        obj[key] = None if key in obj else value
    return obj


def _entries(data: dict, prefix: str = "") -> Iterator[tuple[str, str]]:
    for key, value in data.items():
        if not re.fullmatch(r"[\w-]+", key):
            continue
        if isinstance(value, dict):
            yield from _entries(value, prefix + key + ".")
        elif isinstance(value, str):
            yield prefix + key, value


def _cue(name: str, left: str, right: str) -> str:
    """Limit each cue to the specific mention, including repeated labels."""
    if _VALUES.search(left):
        return "comparison"
    if re.search(r"`[^`]+ -[a-zA-Z][^`]*` \($", left) and right.startswith(" + "):
        return "prefix"
    if re.search(r"\b(?:HKLM|HKCU|HKEY_\w+)\\", right):
        return "registry"
    if re.search(r"\bslots?\s+`\*$", left, re.I):
        return "slot"
    if _ACTION.search(left) and re.search(r"\b(?:menu|popover)\b", left, re.I):
        return "menu"
    if re.search(r"\b(?:booleanos?|booleans?)\s*(?:→|->)\s*$", left, re.I) and right.startswith("/`"):
        return "boolean"
    if re.search(r"\b(?:audit\w*|registr\w*) (?:em|in) `\w+`\s+\($", left, re.I):
        return "audit"
    if re.match(r",\s*`" + re.escape(name) + r"\s+2`", right):
        return "numbered"
    if re.search(r"`[+-]\d+[a-z]`|(?:seleção única|single choice),\s*default|presets (?:de|for)", left, re.I):
        return "preset"
    if _DISPLAY.search(left):
        return "report"
    return ""


class DisplayEvidence:
    """Join a documented value to a use in the same repository as its catalog."""

    def __init__(self, wanted: set[str]):
        self.wanted = wanted
        self.catalogs: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(dict)
        self.uses: dict[tuple[str, str, str], dict[str, Evidence]] = defaultdict(dict)

    def catalog(self, repo: str, path: str, text: str) -> None:
        try:
            data = json.loads(text, object_pairs_hook=_unique_object)
            if not isinstance(data, dict):
                return
            matches = [(key, name) for key, name in _entries(data) if name in self.wanted]
        except (ValueError, RecursionError):
            return
        # A key translated identically in two languages is one candidate.
        for key, name in matches:
            self.catalogs[repo, name].setdefault(key, set()).add(path)

    def record(self, repo: str, kind: str, token: str, path: str, line: int) -> None:
        self.uses[repo, kind, token].setdefault(path, Evidence(path, line, kind, detail=kind))

    def observe(self, repo: str, path: str, raw: str, masked: str, first_line: int = 1) -> None:
        def record(kind: str, token: str, match: re.Match) -> None:
            self.record(repo, kind, token, path, first_line + raw.count("\n", 0, match.start()))

        if path.endswith((".ts", ".tsx", ".vue")):
            for m in _KEY_USE.finditer(raw):
                prop, translate, _, key = m.groups()
                if not masked.startswith(prop, m.start()):
                    continue
                if prop == "name" and translate:
                    record("numbered", key, m)
                elif prop == "labelKey":
                    record("preset", key, m)
                elif "menu." in key.lower() and key.endswith("." + prop):
                    record("menu", key, m)
            return

        if path.endswith(".go"):
            for kind, pattern in (("prefix", _PREFIX), ("registry", _REGISTRY)):
                for m in pattern.finditer(raw):
                    if m[1] in self.wanted and not masked[m.start()].isspace():
                        record(kind, m[1], m)
            return

        if not path.endswith(".java"):
            return
        for m in _COMPARISON.finditer(raw):
            if m[1] in self.wanted and masked.startswith(m[2], m.start(2)):
                record("comparison", m[1], m)
        for m in _CHANGE.finditer(raw):
            if m[1] in self.wanted and masked.startswith(".change", m.start()):
                record("audit", m[1], m)
        for m in _TEXT.finditer(raw):
            if masked.startswith("text", m.start()):
                record("boolean", f"{m[1]}.{m[2]}", m)
        if ".path(" in raw and "text(" in raw:
            bindings = defaultdict(set)
            for m in _NAMESPACE.finditer(raw):
                if masked.startswith(m[1], m.start()):
                    bindings[m[1]].add((m[2], m.start()))
            for m in _FALLBACK.finditer(raw):
                if m[3] not in self.wanted or not masked.startswith("text", m.start()):
                    continue
                definitions = bindings[m[1]]
                if len(definitions) == 1:
                    (block, offset), = definitions
                    if offset < m.start() and "}" not in masked[offset:m.start()]:
                        record("report", f"{block}.{m[2]}", m)

    def lookup(self, name: str, context: EvidenceContext, doc: dict) -> dict | None:
        if name in doc.get("symbol_mentions", {}):
            return None  # Mixed contextual and ordinary references.
        choices = set()
        blocks = None
        for start, end in context.mentions.get(name, []):
            text = context.text
            left = text[text.rfind("\n", 0, start) + 1:start].replace("**", "")
            newline = text.find("\n", end)
            right = text[end:newline if newline >= 0 else None].replace("**", "")
            cue = _cue(name, left[-160:], right[:140])
            if not cue:
                return None
            sentence = _SENTENCE.split(left)[-1] + " " + _SENTENCE.split(right, maxsplit=1)[0]
            owners = set(_OWNER.findall(sentence))
            if len(owners) > 1:
                return None
            repo = next(iter(owners), doc["repo"])
            choices.add((repo, cue))
            if cue == "report":
                line = left + " " + right
                if not re.search(r"\bPDF\b", line, re.I):
                    return None
                named = set(re.findall(r"`([\w-]+)`", line))
                blocks = named if blocks is None else blocks & named

        if len(choices) != 1:
            return None
        repo, cue = choices.pop()
        if cue in _DIRECT:
            examples = list(self.uses.get((repo, cue, name), {}).values())
            category = _DIRECT[cue]
        else:
            examples = []
            for key, catalogs in self.catalogs.get((repo, name), {}).items():
                if cue == "report" and (not blocks or key.split(".")[0] not in blocks):
                    continue
                if cue == "audit" and (key.split(".")[-1] != name or
                                       not re.search(r"\b(?:fields|fieldLabels)\.", key, re.I)):
                    continue
                lookup = name if cue == "audit" else key
                for use in self.uses.get((repo, cue, lookup), {}).values():
                    examples.append(replace(use, kind="translation", catalog_key=key,
                                            catalogs=tuple(sorted(catalogs))))
            multiple = len({e.catalog_key for e in examples}) > 1
            if multiple and cue != "report":
                return None
            category = "label" if multiple else "translation"

        if not examples:
            return None
        if repo != doc["repo"]:
            examples = [replace(e, module=repo) for e in examples]
        scoped = replace(context, repo_by_path={e.path: repo for e in examples}, local_repos={doc["repo"]})
        selected = scoped.select(name, examples)
        return {"category": category, **selected} if selected else None
