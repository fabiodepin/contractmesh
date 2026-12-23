"""Document-local evidence for external types, components and runtime APIs."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace
from pathlib import PurePosixPath

from .evidence_selection import Evidence, EvidenceContext, adjacent_code
from .scoped_declarations import _direct, _end

_BROWSER = {"AbortController", "AudioContext", "BroadcastChannel"}
_CONSTRUCTOR = re.compile(r"(?<![\w$.])new\s+(\w+)\s*\(|(?<![\w$.])window\.(\w+)\b(?!\s*=(?!=))")
_JS_REGEX = re.compile(r"(?:^|[=(:,;]|\breturn)\s*/(?:\\.|[^/\\\n])+/[a-z]*", re.M)
_BOXED = {"Integer", "Boolean"}
_EXCEPTIONS = {"NumberFormatException", "IllegalArgumentException"}
_THROW = re.compile(r"\b(throw\s+new\s+|catch\s*\(\s*(?:final\s+)?)(\w+)\b(?=\s*(?:\(|\w+\s*\)))")
_HANDLER = re.compile(r'\s+\w+\s*\)\s*\{\s*throw\s+new\s+\w+\s*\(\s*"([A-Z0-9_]{3,64})"')
_TYPED = re.compile(r"(?:\b(?:private|protected|public)\s+(?:final\s+)?|[(,]\s*)"
                    r"(Integer|Boolean)\s+([a-z]\w*)\s*(?=(?P<end>[;=,)]))")
_SERVLET = re.compile(r"^[ \t]*import\s+((?:javax|jakarta)\.servlet\.http\.HttpServletRequest)\s*;", re.M)
_METHOD = re.compile(r"\b\w+\s+(\w+)\s*\(([^{}();]*)\)\s*(?:throws\s+[\w.,\s]+)?\{")
_GET = re.compile(r"(?<![\w.])(\w+)\.get(RemoteAddr|ServerName)\s*\(\s*\)")
_DECL = re.compile(r"\b(?:class|record|interface|enum)\s+(\w+)|\bimport\s+[\w.]+\.(\w+)\s*;")


def _servlet_uses(text: str):
    """Match a parameter or direct local in the method containing the getter."""
    if "HttpServletRequest" not in text or not _GET.search(text):
        return
    providers = _SERVLET.findall(text)
    if len(providers) != 1 or re.search(r"\b(?:class|interface|record)\s+HttpServletRequest\b", text):
        return
    for method in _METHOD.finditer(text):
        end = _end(text, method.end())
        if end is None:
            continue
        for call in _GET.finditer(text, method.end(), end):
            receiver, name = call.groups()
            typed = rf"\bHttpServletRequest\s+{receiver}\b"
            parameter = re.search(typed, method[2])
            prefix = text[method.end():call.start()]
            local = re.search(typed + r"\s*=", prefix)
            if not parameter and not (local and _direct(prefix, 0, local.start())):
                continue
            # A nested method or lambda may introduce a different receiver.
            if re.search(rf"(?:\w+\s+|\(\s*){receiver}\s*(?:[,)]|->)|\b{receiver}\s*->", prefix):
                continue
            yield name, call.start(2), providers[0], method[1]


def _boxed_matches(name: str, context: EvidenceContext, examples: list[Evidence]) -> list[Evidence]:
    # A common wrapper elsewhere in the repo is not evidence. Require the
    # documented property (including its owner, if given) or a query example.
    fields, parameters = set(), set()
    for start, end in context.mentions[name]:
        left = context.text[max(0, start - 160):start].rpartition("\n")[2]
        right = context.text[end:end + 160].partition("\n")[0]
        for token in adjacent_code(left, right):
            if re.fullmatch(r"(?:[A-Z]\w*\.)?[a-z]\w*", token):
                fields.add(token)
            elif match := re.fullmatch(r"([a-z]\w*)=[+-]?\d+", token):
                parameters.add(match[1])
    found = []
    for item in examples:
        variable = item.detail
        if item.kind == "java_parameter":
            if name == "Integer" and variable in parameters:
                found.append(item)
        elif variable in fields or f"{PurePosixPath(item.path).stem}.{variable}" in fields:
            found.append(item)
    return found


def _js_shadow(name: str, text: str) -> bool:
    # Be conservative across scopes, including named imports and parameters.
    return bool(re.search(
        rf"\b(?:var|let|const|class|function|import|as)\s+{name}\b|"
        rf"\bimport\s+(?:\w+\s*,\s*)?\{{[^}}]*\b{name}\b|"
        rf"[(,{{]\s*{name}\s*(?:[,):}}=])|(?<![\w$.]){name}\s*(?:=>|=(?!=))", text
    ))


class RuntimeEvidence:
    """Collect only requested examples. Never contribute an anchor or a binding."""

    def __init__(self, wanted: set[str]):
        self.wanted = wanted
        self.browser = wanted & _BROWSER
        self.examples: dict[tuple[str, str], list[Evidence]] = defaultdict(list)
        self.methods: dict[str, set[str]] = {}

    def add(self, repo: str, name: str, item: Evidence) -> None:
        if name in self.wanted:
            self.examples[repo, name].append(item)

    def javascript(self, repo: str, path: str, masked: str, first_line: int = 1) -> None:
        if not any(name in masked for name in self.browser):
            return
        text = _JS_REGEX.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), masked)
        seen = set()
        for match in _CONSTRUCTOR.finditer(text):
            name = match[1] or match[2]
            if name not in self.browser or name in seen:
                continue
            if _js_shadow(name if match[1] else "window", text) or re.search(rf"\bwindow\.{name}\s*=(?!=)", text):
                continue
            seen.add(name)
            usage = f"new {name}" if match[1] else f"window.{name}"
            line = first_line + text.count("\n", 0, match.start())
            self.add(repo, name, Evidence(path, line, "browser_api", "Web API", usage=usage))

    def java(self, repo: str, path: str, raw: str, text: str) -> None:
        wanted = self.wanted & (_EXCEPTIONS | _BOXED)
        if wanted and any(name in text for name in wanted):
            wanted -= {m[1] or m[2] for m in _DECL.finditer(text)}
            for match in _THROW.finditer(text):
                name = match[2]
                if name in wanted and name in _EXCEPTIONS:
                    line = text.count("\n", 0, match.start(2)) + 1
                    caught = match[1].startswith("catch")
                    handler = _HANDLER.match(raw, match.end()) if caught else None
                    usage = ("catch " if caught else "throw new ") + name
                    self.add(repo, name, Evidence(path, line, "java_exception", "java.lang",
                                                  detail=handler[1] if handler else "", usage=usage))
            for match in _TYPED.finditer(text):
                if match[1] in wanted:
                    line = text.count("\n", 0, match.start(1)) + 1
                    kind = "java_parameter" if match["end"] in ",)" else "java_field"
                    self.add(repo, match[1], Evidence(path, line, kind, "java.lang", detail=match[2],
                                                      usage=f"{match[1]} {match[2]}"))
        if self.wanted.intersection(("RemoteAddr", "ServerName")):
            for name, offset, provider, method in _servlet_uses(text):
                if path not in self.methods:
                    self.methods[path] = {m[1] for m in _METHOD.finditer(text)}
                line = text.count("\n", 0, offset) + 1
                self.add(repo, name, Evidence(path, line, "servlet_getter", provider,
                                              detail=method, usage=f"get{name}()"))

    def lookup(self, name: str, context: EvidenceContext, doc: dict) -> dict | None:
        repo = doc["repo"]
        examples = self.examples.get((repo, name))
        if not examples or not context.mentions.get(name) or name in doc.get("symbol_mentions", {}):
            return None
        if name in _BOXED:
            examples = _boxed_matches(name, context, examples)
        if not examples:
            return None
        if len({e.package for e in examples}) > 1:
            return None
        # A cited source file or its Java class/test can distinguish everyday
        # exceptions and getters. Keep all other eligible uses as alternatives.
        inline = re.findall(r"`([^`\n]+)`", context.text)
        names = {token.rsplit("/", 1)[-1] for token in inline}
        classes = {token.split(".")[0] for token in names}
        nearby = set()
        for start, end in context.mentions[name]:
            left = context.text.rfind("\n", 0, start) + 1
            right = context.text.find("\n", end)
            nearby.update(re.findall(r"`(\w+)`", context.text[left:right if right >= 0 else None]))
        candidates = []
        for item in examples:
            path = PurePosixPath(item.path)
            if path.name in names:
                item = replace(item, module=path.name)
            elif path.suffix == ".java" and (path.stem in classes or path.stem + "Test" in classes):
                item = replace(item, module=path.stem)
            # An exact handler code or a named getter's enclosing method
            # outweighs words shared with an unrelated filename.
            if item.kind == "java_exception" and item.detail in nearby:
                item = replace(item, exact_terms=(item.detail,))
            elif item.kind == "servlet_getter":
                match = self.methods[item.path] & nearby
                if item.detail in names:
                    match.add(item.detail)
                item = replace(item, exact_terms=tuple(sorted(match)))
            candidates.append(item)
        scoped = replace(context, repo_by_path={e.path: repo for e in candidates}, local_repos={repo})
        result = scoped.select(name, candidates)
        return {"category": "external", **result} if result else None
