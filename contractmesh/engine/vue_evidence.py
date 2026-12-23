"""Advisory evidence from static Vue component imports and matching template tags."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace
from html.parser import HTMLParser
from typing import Iterator

from .build_structural_graph import VUE_IMPORT_ALIASES
from .evidence_selection import Evidence, EvidenceContext

_TAG = re.compile(r"<([A-Z]\w*)(?=[\s/>])")
_IMPORT = re.compile(
    r"^[ \t]*(?P<keyword>import)\s+(?!type\b)(?:(?P<default>\w+)\s*(?:,\s*)?)?"
    r"(?:\{(?P<named>[^{}]*)\}\s*)?(?P<source>from)\s*"
    r"""(?P<quote>['"])(?P<package>(?:@[\w-]+/)?[\w-]+(?:/[\w.-]+)*)(?P=quote)""", re.M,
)
_ALIAS = tuple(prefix for prefix, _ in VUE_IMPORT_ALIASES)
_INLINE_PATH = re.compile(r"`([\w.-]+/(?:[\w.-]+/)+[\w.-]*)`")
_MODULE = re.compile(r"(\*\*|`)([\w.-]+)\1")


class _Component(HTMLParser):
    """Read SFC sections without interpreting scripts, attributes or comments as tags."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.depth = 0
        self.setup = False
        self.scripts: list[tuple[int, str]] = []
        self.tags: dict[str, int] = {}

    def handle_starttag(self, tag, attrs):
        if tag == "template":
            self.depth += 1
        elif self.depth:
            # HTMLParser folds tag names to lowercase. Binding names are case sensitive.
            if match := _TAG.match(self.get_starttag_text()):
                self.tags.setdefault(match[1], self.getpos()[0])
        elif tag == "script":
            options = dict(attrs)
            self.setup = ("setup" in options and "src" not in options
                          and options.get("lang", "js") in {"ts", "js"})

    def handle_endtag(self, tag):
        if tag == "template" and self.depth:
            self.depth -= 1
        elif tag == "script":
            self.setup = False

    def handle_data(self, data):
        if self.setup:
            self.scripts.append((self.getpos()[0], data))


def _bindings(script: str, tokens: re.Pattern) -> Iterator[tuple[str, str, int, str]]:
    masked = tokens.sub(lambda t: re.sub(r"[^\n]", " ", t[0]), script)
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
                    offset = m.start("named") + item.start() + binding.start(1)
                    yield binding[1], package, offset, "named"


def vue_imports(path: str, text: str, wanted: set[str],
                tokens: re.Pattern) -> Iterator[tuple[str, Evidence]]:
    """Require the imported local name and a live PascalCase tag in this file."""
    if "<template" not in text or "import" not in text:
        return
    component = _Component()
    # A tag-shaped string in an interpolation is not a component.
    component.feed(re.sub(r"{{.*?}}", lambda t: re.sub(r"[^\n]", " ", t[0]), text, flags=re.S))
    component.close()
    for first_line, script in component.scripts:
        for name, package, offset, kind in _bindings(script, tokens):
            if name in wanted and name in component.tags:
                line = first_line + script.count("\n", 0, offset)
                yield name, Evidence(path, line, "vue_import", package, detail=kind,
                                     template_line=component.tags[name])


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

    def __init__(self, wanted: set[str]):
        self.wanted = wanted
        self.repos: dict[str, str] = {}
        self.examples: dict[str, list[Evidence]] = defaultdict(list)

    def observe(self, path: str, text: str, repo: str, tokens: re.Pattern) -> None:
        for name, entry in vue_imports(path, text, self.wanted, tokens):
            self.repos[path] = repo
            self.examples[name].append(entry)

    def lookup(self, name: str, context: EvidenceContext, repo: str) -> dict | None:
        if name not in self.examples:
            return None
        scoped = replace(context, repo_by_path=self.repos, local_repos={repo})
        candidates = _scoped_imports(name, scoped, self.examples[name])
        result = scoped.select(name, candidates) if candidates else None
        return {"category": "external", **result} if result else None
