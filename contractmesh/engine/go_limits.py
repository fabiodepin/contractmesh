"""Corroborate a documented byte limit through a named Go consumer."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace
from pathlib import PurePosixPath

from .evidence_selection import Evidence, EvidenceContext
from .go_usage import _FUNCTION, _bindings
from .scoped_declarations import _end

_PACKAGE = re.compile(r"^package\s+(\w+)", re.M)
_CONSTANT = re.compile(r"^[ \t]*(\w+)(?:\s+u?int(?:64)?)?\s*=\s*"
                       r"(\d{1,9})\s*<<\s*(10|20|30)[ \t]*$", re.M)
_CONST_DECL = re.compile(r"^const[ \t]+(?:\(([^()]*)\)|([^\n]+))", re.M)
_CLOSURE = re.compile(r"\bfunc\s*\(")
_CLOSURE_BODY = re.compile(r"[^{};]*\)\s*[^{};\n]*\{")
_LIMIT = re.compile(r"(?<![\w.])io\.LimitReader\s*\(\s*[\w.]+\s*,\s*(\w+)\s*(?:\+\s*1\s*)?\)")
_CALL = re.compile(r"(?<![\w.])([a-zA-Z_]\w*)\s*\(")
_CONSUMER = re.compile(r"^\s*[-*]\s+`?([\w.-]+)`?:[ \t]+(.+)$")
_SIZE = re.compile(r"\b(\d{1,9})\s*(KiB|MiB|GiB)\b")
_SHIFTS = {"KiB": 10, "MiB": 20, "GiB": 30}


def _without_closures(body: str) -> str:
    """Skip nested callbacks without losing direct calls later in the function."""
    start = 0
    while match := _CLOSURE.search(body, start):
        signature = _CLOSURE_BODY.match(body, match.end())
        if not signature:
            return ""
        end = _end(body, signature.end())
        if end is None:
            return ""
        body = body[:match.start()] + re.sub(r"[^\n]", " ", body[match.start():end + 1]) + body[end + 1:]
        start = end + 1
    return body


class GoLimits:
    """Keep a bounded search local to a directory and package, without adding graph edges."""

    def __init__(self):
        self.calls = defaultdict(lambda: defaultdict(list))
        self.sites = defaultdict(list)

    def observe(self, repo: str, path: str, text: str, imports: set[str]) -> None:
        package = _PACKAGE.search(text)
        if not package:
            return
        key = repo, PurePosixPath(path).parent, package[1]
        read = "io" in imports and "LimitReader" in text
        sizes = {}
        if read:
            first = _FUNCTION.search(text)
            for decl in _CONST_DECL.finditer(text, 0, first.start() if first else len(text)):
                for m in _CONSTANT.finditer(decl[1] or decl[2] or ""):
                    sizes[m[1]] = int(m[2]) << int(m[3])
        for func in _FUNCTION.finditer(text):
            end = _end(text, func.end())
            if end is None:
                continue
            body = _without_closures(text[func.end():end])
            shadowed = _bindings(body) | set(re.findall(r"\w+", text[func.start(2):func.end()]))
            calls = {m[1] for m in _CALL.finditer(body) if not body[:m.start()].rstrip().endswith(".")}
            self.calls[key][func[1]].append(calls - shadowed)
            if sizes and "io" not in shadowed:
                for m in _LIMIT.finditer(body):
                    if m[1] in sizes and m[1] not in shadowed:
                        line = text.count("\n", 0, func.end() + m.start()) + 1
                        self.sites[key].append((func[1], sizes[m[1]], path, line))

    def _routes(self, key, entries: set[str]):
        """Follow up to three static, unqualified calls with unique definitions."""
        functions = self.calls[key]
        routes = {name: (name,) for name in sorted(entries) if len(functions.get(name, ())) == 1}
        frontier = list(routes)
        for _ in range(3):
            following = []
            for name in frontier:
                for callee in sorted(functions[name][0]):
                    if callee not in routes and len(functions.get(callee, ())) == 1:
                        routes[callee] = routes[name] + (callee,)
                        following.append(callee)
            frontier = following
        return routes

    def lookup(self, context: EvidenceContext, doc: dict) -> dict | None:
        mentions = context.mentions.get("LimitReader", [])
        if len(mentions) != 1 or "LimitReader" in doc.get("symbol_mentions", {}):
            return None
        offset = mentions[0][0]
        start = context.text.rfind("\n", 0, offset) + 1
        amounts = _SIZE.findall(context.text[start:].partition("\n")[0])
        if len(amounts) != 1:
            return None
        count, unit = amounts[0]
        limit = int(count) << _SHIFTS[unit]
        entries = defaultdict(set)
        for line in context.text[:start].splitlines()[-12:]:
            if m := _CONSUMER.match(line):
                entries[m[1]].update(re.findall(r"`([A-Z]\w*)`", m[2]))
        candidates = []
        for key, sites in self.sites.items():
            repo = key[0]
            if repo not in entries:
                continue
            routes = self._routes(key, entries[repo])
            for name, size, path, line in sites:
                if name in routes and size == limit:
                    chain = " → ".join((*routes[name], "io.LimitReader"))
                    candidates.append(Evidence(path, line, "go_limit", "io", module=repo,
                                               usage=f"{chain} ({count} {unit})"))
        if len(candidates) != 1:
            return None
        scoped = replace(context, local_repos={candidates[0].module})
        return {"category": "external", **scoped.select("LimitReader", candidates)}
