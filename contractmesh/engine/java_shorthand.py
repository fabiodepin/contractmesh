"""Document-scoped Java shorthand. A matching suffix alone is never an anchor."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace

from .evidence_selection import Evidence, EvidenceContext
from .scoped_declarations import _direct, _end

_TYPE = re.compile(r"\b(?:class|record)\s+(\w+)\b([^;{}]*)\{")
_PACKAGE = re.compile(r"\bpackage\s+([\w.]+)\s*;")
_IMPORT = re.compile(r"\bimport\s+([\w.]+)\.(\w+)\s*;")
_FIELD = re.compile(r"\b(?:private|public|protected)\s+(?:final\s+)?[\w.]+\s+([a-z]\w*)\s*(?=[;=])")
_MODELS = re.compile(r"\b(?:models?|modelos?)\s*:?\s*((?:`\w+`\s*(?:,|and\b|e\b)?\s*)+)", re.I)
_FAMILY = re.compile(
    r"`(?P<first>(?P<prefix>[a-z]\w*)[A-Z][a-z0-9]*)`\s*,\s*`(?P<short>[A-Z]\w+)`"
    r"\s*(?:,|and\b|e\b)\s*`(?P<last>[A-Z]\w+)`"
)
_HOLDER = "org.springframework.security.core.context.SecurityContextHolder"
_CLEAR = re.compile(r"(?<![\w.])SecurityContextHolder\.clearContext\s*\(\s*\)\s*;")
_SIBLING = re.compile(r"(?<![\w.])([A-Z]\w*Context)\.clear\s*\(\s*\)\s*;")
_CLEANUP = re.compile(r"\b(?:clear(?:ed|s|ing)?|cleanup|limp(?:ar|os|as|a|o|e))\b", re.I)


class JavaShorthand:
    def __init__(self, wanted: set[str]):
        self.wanted = wanted
        self.models = defaultdict(list)
        self.controllers = defaultdict(list)
        self.fields = defaultdict(list)
        self.cleanups = defaultdict(list)

    def observe(self, repo: str, path: str, text: str) -> None:
        """Inspect masked declarations and retain only relevant identifiers and lines."""
        if "SecurityContext" in self.wanted and "SecurityContextHolder" in text:
            self._cleanup(repo, path, text)
        for decl in _TYPE.finditer(text):
            owner, header = decl.groups()
            if not _direct(text, 0, decl.start()):
                continue
            name = owner.removesuffix("Model")
            if name != owner and name in self.wanted:
                package = _PACKAGE.search(text)
                line = text.count("\n", 0, decl.start(1)) + 1
                self.models[repo, name].append((package[1] if package else "", path, line))
            controller = re.fullmatch(r"(\w+)Controller(?:Impl)?", owner)
            if controller and controller[1] in self.wanted:
                name = controller[1]
                if re.search(rf"\b(?:implements|extends)\b[^{{}}]*\b\w*Controller\w*\s*<\s*{name}Model\s*>", header):
                    packages = {m[1] for m in _IMPORT.finditer(text) if m[2] == name + "Model"}
                    package = _PACKAGE.search(text)
                    if not packages and package:
                        packages.add(package[1])
                    line = text.count("\n", 0, decl.start(1)) + 1
                    self.controllers[repo, name].append((owner, packages, path, line))
            if not _FIELD.search(text, decl.end()):
                continue
            end = _end(text, decl.end())
            if end is None:
                continue
            fields = {m[1]: m.start(1) for m in _FIELD.finditer(text, decl.end(), end)
                      if _direct(text, decl.end(), m.start())}
            for field, offset in fields.items():
                for capital in re.finditer("[A-Z]", field):
                    suffix = field[capital.start():]
                    if suffix in self.wanted:
                        line = text.count("\n", 0, offset) + 1
                        site = Evidence(path, line, "java_field", usage=f"{owner}.{field}")
                        self.fields[repo, suffix].append((field, fields.keys(), site))

    def _cleanup(self, repo: str, path: str, text: str) -> None:
        imports = [f"{m[1]}.{m[2]}" for m in _IMPORT.finditer(text) if m[2] == "SecurityContextHolder"]
        if imports != [_HOLDER] or re.search(r"\b\w+\s+SecurityContextHolder\b", text):
            return
        for call in _CLEAR.finditer(text):
            start = max(text.rfind("{", 0, call.start()), text.rfind("}", 0, call.start()))
            block = re.split(r"[{}]", text[start + 1:], maxsplit=1)[0]
            siblings = set(_SIBLING.findall(block))
            if siblings:
                line = text.count("\n", 0, call.start()) + 1
                site = Evidence(path, line, "spring_context", _HOLDER, usage="SecurityContextHolder.clearContext()")
                self.cleanups[repo].append((siblings, site))

    def lookup(self, name: str, context: EvidenceContext, doc: dict) -> dict | None:
        repo = doc["repo"]
        key = repo, name
        if key not in self.models and key not in self.fields and name != "SecurityContext":
            return None
        lines = []
        for start, end in context.mentions.get(name, []):
            left = context.text.rfind("\n", 0, start) + 1
            right = context.text.find("\n", end)
            lines.append(context.text[left:right if right >= 0 else None])
        if not lines or name in doc.get("symbol_mentions", {}):
            return None

        candidates = []
        if name == "SecurityContext":
            category = "external"
            groups = [set(re.findall(r"`([A-Z]\w*Context)`", line)) - {name} for line in lines]
            if all(groups) and all(_CLEANUP.search(line) for line in lines):
                terms = set.union(*groups)
                candidates = [replace(site, exact_terms=tuple(sorted(terms)))
                              for siblings, site in self.cleanups[repo] if terms <= siblings]
        elif key in self.models and all(any(f"`{name}`" in m[1] for m in _MODELS.finditer(line))
                                        for line in lines):
            category = "model"
            if len(self.models[key]) == len(self.controllers[key]) == 1:
                package, path, line = self.models[key][0]
                owner, imports, source, at = self.controllers[key][0]
                if imports == {package} and f"`{owner}`" in context.text:
                    usage = f"{name}Model via {owner} ({source}:{at})"
                    candidates.append(Evidence(path, line, "java_model", usage=usage))
        else:
            category = "field"
            families = [{(m["prefix"], m["first"], m["prefix"] + m["last"])
                         for m in _FAMILY.finditer(line) if m["short"] == name} for line in lines]
            if all(len(g) == 1 for g in families) and len(set.union(*families)) == 1:
                prefix, first, last = next(iter(families[0]))
                candidates = [site for field, siblings, site in self.fields[key]
                              if field == prefix + name and len({field, first, last}) == 3
                              and {first, last} <= siblings]
        if not candidates:
            return None
        scoped = replace(context, local_repos={repo})
        return {"category": category, **scoped.select(name, candidates)}
