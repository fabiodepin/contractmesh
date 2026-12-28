"""Additional declarations whose visibility depends on the referencing document."""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import PurePosixPath

from .php_go_symbols import declared_go_package
from .symbol_resolution import Candidate, export_form

_JAVA = re.compile(r"\b(?:class|interface|enum|record)\s+(\w+)\b[^;{}]*\{")
_STRUCT = re.compile(r"^[ \t]*type\s+([A-Z]\w*)(\s*\[[^]{}]+\])?\s+struct\s*\{", re.M)
_FIELD = re.compile(r"(?:^|;)[ \t]*([A-Z]\w*)[ \t]+(?=[*\[\w])", re.M)
_CONST = re.compile(r"^[ \t]*const[ \t]+([A-Z]\w*)(?:[ \t]+[\w.]+)?[ \t]*=", re.M)
_TS_TYPE = re.compile(
    r"^[ \t]*(export\s+)?(?:default\s+)?(?:abstract\s+)?(class|type|interface)\s+([A-Z]\w*)\b", re.M
)
_TS_EXPORT = re.compile(r"^[ \t]*export\s+(?:async\s+)?(function|const)\s+(\w+)\b", re.M)
_TS_METHOD = re.compile(
    r"(?:^|[;{}])[ \t]*(?:(?:public|async|static|override)\s+)*(\w+)\s*\(", re.M
)
_REPO = re.compile(r"(\*\*|`)([\w.-]+):?\1")
_INLINE = re.compile(r"`([a-zA-Z_]\w*)`")
_CALL = re.compile(r"`(\w+)\.(\w+)(?=`|\()")
_BRACE = re.compile(r"[{}]")
_ACTIONS = re.compile(r"\bactions\s*:\s*\{")
_CONSUMER = re.compile(
    r"^#{1,6}[ \t]+(?:fluxo consumidor|consumidor|consumer(?: flow)?)\s+\(([\w.-]+)\)\s*$", re.I
)
_OPTIONAL = re.compile(r"\b(?:optional|opcional|opcionais)\s+(`\w+`(?:\s*[/,]\s*`\w+`)*)", re.I)
_PROPERTY = re.compile(r"(?:^|[;,{])\s*(\w+)\s*\??\s*:", re.M)


def consumer_heading(text: str) -> str | None:
    """Recognize a single declared consumer, excluding examples and comments."""
    consumers = set()
    fence = ""
    for line in re.sub(r"<!--.*?(?:-->|\Z)", "", text, flags=re.S).splitlines():
        if fence:
            if line.strip().startswith(fence):
                fence = ""
            continue
        if match := re.match(r"^[ \t]*(`{3,}|~{3,})", line):
            fence = match[1]
        elif match := _CONSUMER.fullmatch(line):
            consumers.add(match[1])
    return next(iter(consumers)) if len(consumers) == 1 else None


def _direct(text: str, start: int, pos: int) -> bool:
    """Comments and strings have already been replaced with spaces."""
    return text.count("{", start, pos) == text.count("}", start, pos)


def _end(text: str, start: int) -> int | None:
    """Find the matching close brace, given the position after the opening one."""
    depth = 1
    for token in _BRACE.finditer(text, start):
        depth += 1 if token[0] == "{" else -1
        if not depth:
            return token.start()
    return None


def _members(text: str, start: int) -> dict[str, int]:
    end = _end(text, start)
    if end is None:
        return {}
    return {m[1]: text.count("\n", 0, m.start(1)) + 1
            for m in _TS_METHOD.finditer(text, start - 1, end)
            if _direct(text, start, m.start(1))}


def _candidate(repo: str, path: str, text: str, name: str, offset: int, kind: str,
               declaration: str = "") -> Candidate:
    return Candidate(repo, path, text.count("\n", 0, offset) + 1, kind, name, declaration)


class ScopedDeclarations:
    """Collect only requested names. Never publish document decisions as aliases."""

    def __init__(self, wanted: set[str]):
        self.wanted = wanted
        self.owners = {n.split(".")[0] for n in wanted if "." in n}
        self.names: dict[str, list[Candidate]] = defaultdict(list)
        self.exports: dict[str, list[Candidate]] = defaultdict(list)
        self.members: dict[Candidate, dict[str, int]] = {}
        self.interfaces: dict[Candidate, set[str]] = {}
        self.vue: dict[Candidate, str] = {}

    def observe(self, repo: str, path: str, text: str) -> None:
        """Use the same masked source as the import and declaration scans."""
        if path.endswith(".java") and self.owners:
            self._java(repo, path, text)
        elif path.endswith(".go"):
            self._go(repo, path, text)
        elif path.endswith(".ts"):
            self._typescript(repo, path, text)
            stem = PurePosixPath(path).stem
            if stem in self.wanted:
                self._exports(repo, path, text, stem)

    def _java(self, repo: str, path: str, text: str) -> None:
        for outer in _JAVA.finditer(text):
            if outer[1] not in self.owners or not _direct(text, 0, outer.start()):
                continue
            end = _end(text, outer.end())
            if end is None:
                continue
            for inner in _JAVA.finditer(text, outer.end(), end):
                name = f"{outer[1]}.{inner[1]}"
                if name in self.wanted and _direct(text, outer.end(), inner.start()):
                    self.names[name].append(_candidate(repo, path, text, name, inner.start(1), "java_type"))

    def _go(self, repo: str, path: str, text: str) -> None:
        package = declared_go_package(text)
        for const in _CONST.finditer(text):
            if const[1] in self.wanted and _direct(text, 0, const.start()):
                self.names[const[1]].append(_candidate(repo, path, text, const[1], const.start(1), "go_const"))
        for struct in _STRUCT.finditer(text):
            owner = struct[1]
            if owner not in self.owners and owner not in self.wanted:
                continue
            if not _direct(text, 0, struct.start()):
                continue
            end = _end(text, struct.end())
            if end is None:
                continue
            if struct[2] and owner in self.wanted:
                item = _candidate(repo, path, text, owner, struct.start(1), "go_type", "struct")
                self.names[owner].append(item._replace(go_package=package))
            for field in _FIELD.finditer(text[struct.end():end]):
                name = f"{owner}.{field[1]}"
                pos = struct.end() + field.start(1)
                if name in self.wanted and _direct(text, struct.end(), pos):
                    self.names[name].append(_candidate(repo, path, text, name, pos, "go_field"))

    def _typescript(self, repo: str, path: str, text: str) -> None:
        for decl in _TS_TYPE.finditer(text):
            exported, kind, name = decl.groups()
            if name not in self.wanted or not _direct(text, 0, decl.start()):
                continue
            if kind != "class" and not exported and len(re.findall(r"\b" + name + r"\b", text)) < 2:
                continue
            item = _candidate(repo, path, text, name, decl.start(3),
                              "ts_class" if kind == "class" else "ts_type", kind)
            item = item._replace(declaration_form=export_form(text, decl))
            self.names[name].append(item)
            if exported and kind == "interface":
                body = re.match(r"\s*\{", text[decl.end():])
                if body:
                    start = decl.end() + body.end()
                    end = _end(text, start)
                    if end is not None:
                        self.interfaces[item] = {m[1] for m in _PROPERTY.finditer(text, start - 1, end)
                                                 if _direct(text, start, m.start(1))}
            if kind == "class":
                body = re.match(r"[^;{}]*\{", text[decl.end():])
                if body:
                    self.members[item] = _members(text, decl.end() + body.end())

    def _exports(self, repo: str, path: str, text: str, stem: str) -> None:
        for export in _TS_EXPORT.finditer(text):
            if not _direct(text, 0, export.start()):
                continue
            if export[1] == "function":
                self.exports[stem].append(_candidate(repo, path, text, export[2], export.start(2), "ts_function", "function"))
            elif export[2] == "use" + stem:
                store = re.match(r"\s*=\s*defineStore\s*\([^{};]*\{", text[export.end():])
                if not store:
                    continue
                start = export.end() + store.end()
                end = _end(text, start)
                if end is None:
                    continue
                item = _candidate(repo, path, text, export[2], export.start(2), "ts_store")
                for block in _ACTIONS.finditer(text, start, end):
                    if _direct(text, start, block.start()):
                        self.members[item] = _members(text, block.end())
                        self.exports[stem].append(item)

    def component(self, repo: str, path: str, name: str, usage: str) -> None:
        item = Candidate(repo, path, 1, "vue_component", name)
        if item not in self.vue:
            self.names[name].append(item)
            self.vue[item] = usage

    def select(self, name: str, repo: str, lines: list[str], repos: set[str], *,
               consumer: str | None = None, module: str = "") -> tuple[list[Candidate], dict | None]:
        """Prefer per-line scope. A matching consumer contract can scope exported interfaces."""
        if any(c in self.interfaces and c.repo != repo for c in self.names.get(name, ())):
            # Do not borrow a consumer or list of properties from another sentence.
            token = re.compile(r"\b" + re.escape(name) + r"\b")
            lines = [part for line in lines for part in re.split(r"(?<=[.!?;])\s+", line) if token.search(part)]
        scopes = [{m[2] for m in _REPO.finditer(line) if m[2] != name and m[2] in repos}
                  for line in lines]
        named = set().union(*scopes)
        if len(named) > 1:
            return [], None
        target = next(iter(named), repo)
        from_heading = False
        if not named and consumer and lines and not any(c.repo == repo for c in self.names.get(name, ())):
            target = consumer
            from_heading = True
        remote = target != repo
        if remote and not from_heading and not all(scopes):
            return [], None

        available = [c for c in self.names.get(name, ()) if c.repo == target]
        calls = {m[2] for line in lines for m in _CALL.finditer(line) if m[1] == name}
        fields = {field for line in lines for m in _OPTIONAL.finditer(line)
                  for field in _INLINE.findall(m[1])} if remote else set()
        details = {}
        for item in available:
            if remote and item in self.interfaces and not calls:
                if from_heading and module not in PurePosixPath(item.path).parts[:-1]:
                    continue
                if fields <= self.interfaces[item]:
                    detail = f"consumer contract {module}" if from_heading else "exported interface"
                    if fields:
                        detail += ", fields " + ", ".join(sorted(fields))
                    details[item] = detail
            elif from_heading:
                continue
            elif item in self.vue:
                details[item] = self.vue[item]
            elif item.kind == "ts_class":
                methods = self.members.get(item, {})
                if (not remote or calls) and calls <= methods.keys():
                    details[item] = ", ".join(f"{n} at line {methods[n]}" for n in sorted(calls))
            elif not remote:
                details[item] = ""

        # A filename alone is not an implementation. Require a named export
        # or an action of the exported store on the same line as the module.
        if not available and not remote:
            for item in self.exports.get(name, ()):
                if item.repo != repo:
                    continue
                for line in lines:
                    tokens = set(_INLINE.findall(line))
                    if item.kind == "ts_function" and f"`{name}.ts`" in line and item.qualified in tokens:
                        details[item] = f"{name}.ts exports {item.qualified}"
                    if item.kind == "ts_store" and name in tokens:
                        for action, number in self.members[item].items():
                            if action in tokens:
                                details[item] = f"{item.qualified} action {action} at line {number}"
        if len(details) != 1:
            return list(details), None
        item, detail = next(iter(details.items()))
        evidence = f"{item.qualified} in {item.path}:{item.line}"
        if remote:
            evidence = f"Document names {target}, " + evidence
        if detail:
            evidence += f" ({detail})"
        return [item], {"source": "module" if item.qualified != name else "declaration",
                        "candidate_count": len(available) or 1, "evidence": evidence}
