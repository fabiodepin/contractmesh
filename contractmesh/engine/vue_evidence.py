"""Collect package evidence and local component imports used by a Vue template."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace
from html.parser import HTMLParser
from pathlib import PurePosixPath
from typing import Iterator

from .build_structural_graph import VUE_IMPORT_ALIASES
from .display_evidence import DisplayEvidence
from .evidence_selection import Evidence, EvidenceContext
from .runtime_evidence import RuntimeEvidence

_TAG = re.compile(r"<([A-Z]\w*)(?=[\s/>])")
_IMPORT = re.compile(
    r"^[ \t]*(?P<keyword>import)\s+(?!type\b)(?:(?P<default>\w+)\s*(?:,\s*)?)?"
    r"(?:\{(?P<named>[^{}]*)\}\s*)?(?P<source>from)\s*"
    r"""(?P<quote>['"])(?P<package>(?:@[\w-]+/)?[\w-]+(?:/[\w.-]+)*)(?P=quote)""", re.M,
)
_ALIAS = tuple(prefix for prefix, _ in VUE_IMPORT_ALIASES)
_INLINE_PATH = re.compile(r"`([\w.-]+/(?:[\w.-]+/)+[\w.-]*)`")
_MODULE = re.compile(r"(\*\*|`)([\w.-]+)\1")
_LOCAL = re.compile(
    r"^[ \t]*(?:import\s+(?P<direct>\w+)\s+from\s*|"
    r"const\s+(?P<async_name>\w+)\s*=\s*defineAsyncComponent\(\s*\(\s*\)\s*=>\s*import\(\s*)"
    r"""(?P<quote>['"])(?P<file>[\w@~./-]+\.vue)(?P=quote)(?(async_name)\s*\)\s*\))""", re.M
)


class _Component(HTMLParser):
    """Read SFC sections without interpreting scripts, attributes or comments as tags."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.depth = 0
        self.template = False
        self.setup = False
        self.other_script = False
        self.scripts: list[tuple[int, str]] = []
        self.tags: dict[str, int] = {}
        self.slots: dict[str, int] = {}

    def handle_starttag(self, tag, attrs):
        if tag == "template":
            self.template = True
            self.depth += 1
        elif self.depth:
            if tag == "slot":
                options = dict(attrs)
                expr = options.get(":name") or options.get("v-bind:name") or ""
                if suffix := re.fullmatch(r"""\s*[\w.]+\s*\+\s*(['"])(\w+)\1\s*""", expr):
                    raw = self.get_starttag_text()
                    line = self.getpos()[0] + raw[:raw.find(expr)].count("\n")
                    self.slots.setdefault(suffix[2], line)
            # HTMLParser folds tag names to lowercase. Binding names are case sensitive.
            if match := _TAG.match(self.get_starttag_text()):
                self.tags.setdefault(match[1], self.getpos()[0])
        elif tag == "script":
            options = dict(attrs)
            self.setup = ("setup" in options and "src" not in options
                          and options.get("lang", "js") in {"ts", "js"})
            self.other_script |= not self.setup

    def handle_endtag(self, tag):
        if tag == "template" and self.depth:
            self.depth -= 1
        elif tag == "script":
            self.setup = False

    def handle_data(self, data):
        if self.setup:
            self.scripts.append((self.getpos()[0], data))


def _bindings(script: str, masked: str) -> Iterator[tuple[str, str, int, str]]:
    for m in _IMPORT.finditer(script):
        if not masked.startswith("import", m.start("keyword")) or not masked.startswith("from", m.start("source")):
            continue
        package = m["package"]
        if package.startswith(_ALIAS):
            continue
        if package.endswith((".vue", ".ts", ".js")) or ".." in package.split("/"):
            continue
        if m["default"]:
            yield m["default"], package, m.start("default"), "default"
        if m["named"]:
            names = masked[m.start("named"):m.end("named")]
            for item in re.finditer(r"[^,]+", names):
                binding = re.fullmatch(r"\s*(?:\w+\s+as\s+)?(\w+)\s*", item[0])
                if binding:
                    if binding[1] == "defineAsyncComponent" and item[0].strip() != binding[1]:
                        continue
                    offset = m.start("named") + item.start() + binding.start(1)
                    yield binding[1], package, offset, "named"


def vue_imports(path: str, component: _Component, wanted: set[str], tokens: re.Pattern,
                repo: str, display: DisplayEvidence, runtime: RuntimeEvidence) -> Iterator[tuple[str, Evidence]]:
    """Require the imported local name and a live PascalCase tag in this file."""
    builtin = "Teleport" in wanted and "Teleport" in component.tags and not component.other_script
    for first_line, script in component.scripts:
        masked = tokens.sub(lambda t: re.sub(r"[^\n]", " ", t[0]), script)
        runtime.javascript(repo, path, masked, first_line)
        if builtin and re.search(r"\bTeleport\b", masked):
            builtin = False
        display.observe(repo, path, script, masked, first_line)
        async_factory = False
        for name, package, offset, kind in _bindings(script, masked):
            if name == "defineAsyncComponent" and package == "vue" and kind == "named":
                async_factory = True
            if name in wanted and name in component.tags:
                line = first_line + script.count("\n", 0, offset)
                yield name, Evidence(path, line, "vue_import", package, detail=kind,
                                     template_line=component.tags[name])
        for match in _LOCAL.finditer(script):
            key = "direct" if match["direct"] else "async_name"
            name, offset = match[key], match.start(key)
            if name not in wanted or name not in component.tags or not masked.startswith(name, offset):
                continue
            if match["async_name"] and (not async_factory or
                                        masked.count("{", 0, offset) != masked.count("}", 0, offset)):
                continue
            if PurePosixPath(match["file"]).stem != name:
                continue
            line = first_line + script.count("\n", 0, offset)
            yield name, Evidence(path, line, "vue_local", match["file"], template_line=component.tags[name])
    if builtin:
        runtime.add(repo, "Teleport", Evidence(path, component.tags["Teleport"], "vue_builtin", "vue",
                                              usage="<Teleport>"))


def _under(path: str, scope: str) -> bool:
    return path == scope or path.startswith(scope.rstrip("/") + "/")


def _scoped_imports(name: str, context: EvidenceContext, imports: list[Evidence]) -> list[Evidence]:
    """A workspace-wide package match alone cannot explain a Vue reference."""
    repos = context.repo_by_path
    matches = [e for e in imports if repos[e.path] in context.local_repos]
    if not matches:
        # Cross-repo contracts may give a UI source directory in a separate table
        # or name the owning repo in the same line as the component.
        paths = {m[1] for m in _INLINE_PATH.finditer(context.text)}
        paths = {p for p in paths if any(_under(e.path, p) for e in imports)}
        modules = set()
        for start, end in context.mentions.get(name, []):
            left = context.text.rfind("\n", 0, start) + 1
            right = context.text.find("\n", end)
            line = context.text[left:right if right >= 0 else None]
            modules.update(m[2] for m in _MODULE.finditer(line) if m[2] != name)
        modules &= {repos[e.path] for e in imports}
        if len(paths) > 1 or len(modules) > 1 or not (paths or modules):
            return []
        path = next(iter(paths), "")
        module = next(iter(modules), "")
        matches = [replace(e, module=path or module) for e in imports
                   if (not module or repos[e.path] == module)
                   and (not path or _under(e.path, path))]
    # Imports from a package and its subpaths refer to the same provider.
    providers = {"/".join(e.package.split("/")[:2]) if e.package.startswith("@")
                 else e.package.split("/")[0] for e in matches}
    return matches if len(providers) == 1 else []


class VueImports:
    """Keep component examples separate from the existing declaration and import scans."""

    def __init__(self, wanted: set[str], display: DisplayEvidence, runtime: RuntimeEvidence):
        self.wanted = wanted
        self.display = display
        self.runtime = runtime
        self.repos: dict[str, str] = {}
        self.examples: dict[str, list[Evidence]] = defaultdict(list)
        self.local: list[tuple[str, str, Evidence]] = []
        self.components: dict[str, str] = {}

    def observe(self, path: str, text: str, repo: str, tokens: re.Pattern) -> None:
        target = PurePosixPath(path).stem in self.wanted
        if "<template" not in text or (not target and "<script" not in text and "<slot" not in text
                                       and not ("Teleport" in self.wanted and "<Teleport" in text)):
            return
        component = _Component()
        # A tag-shaped string in an interpolation is not a component.
        component.feed(re.sub(r"{{.*?}}", lambda t: re.sub(r"[^\n]", " ", t[0]), text, flags=re.S))
        component.close()
        if target and component.template:
            self.components[path] = repo
        for suffix, line in component.slots.items():
            if suffix in self.wanted:
                self.display.record(repo, "slot", suffix, path, line)
        for name, entry in vue_imports(path, component, self.wanted, tokens, repo, self.display, self.runtime):
            if entry.kind == "vue_local":
                self.local.append((name, repo, entry))
                continue
            self.repos[path] = repo
            self.examples[name].append(entry)

    def lookup(self, name: str, context: EvidenceContext, repo: str) -> dict | None:
        if name not in self.examples:
            return None
        scoped = replace(context, repo_by_path=self.repos, local_repos={repo})
        candidates = _scoped_imports(name, scoped, self.examples[name])
        result = scoped.select(name, candidates) if candidates else None
        return {"category": "external", **result} if result else None
