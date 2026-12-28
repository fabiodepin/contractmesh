"""Resolve a tie only through evidence specific to the referencing document."""
from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from typing import NamedTuple

_NAMED_IMPORT = re.compile(
    r"""^[ \t]*import\s+(?:type\s+)?\{([^{}]+)\}\s+from\s+['"]([@\w./-]+)['"]""",
    re.MULTILINE,
)


class Candidate(NamedTuple):
    repo: str
    path: str
    line: int
    kind: str
    qualified: str
    declaration_kind: str = ""
    go_package: str = ""
    declaration_form: str = ""

    @property
    def is_go_method(self) -> bool:
        return self.kind in {"go_method", "go_interface_method"}

    @property
    def display_path(self) -> str:
        return f"{self.path}:{self.line} ({self.qualified})" if self.is_go_method else self.path

    @classmethod
    def from_anchor(cls, anchor: dict) -> Candidate:
        return cls(anchor["repo"], anchor["path"], anchor.get("line_start", 1),
                   anchor.get("anchor_type", ""), anchor["symbol"], anchor.get("declaration_kind", ""),
                   anchor.get("go_package", ""), anchor.get("declaration_form", ""))


def export_form(masked: str, match: re.Match) -> str:
    """Only a direct, module-level export proves a name or a default."""
    if masked.count("{", 0, match.start()) != masked.count("}", 0, match.start()):
        return ""
    if not re.match(r"^\s*export\s+", match[0]):
        return ""
    return "default" if re.match(r"^\s*export\s+default\s+", match[0]) else "named"


class LocalImports:
    """Imports are collected from the same masked, policy-approved scan as candidates."""

    def __init__(self):
        self.java_packages: dict[str, str] = {}
        self.tsx_exports: set[tuple[str, str]] = set()
        self.modules: set[str] = set()
        self.targets: dict[tuple[str, str], set[str]] = defaultdict(set)

    def observe_typescript(self, path: str, raw: str, masked: str, wanted: set[str]) -> None:
        self.modules.add(path)
        for match in _NAMED_IMPORT.finditer(raw):
            if not masked[match.start():match.start(1)].lstrip().startswith("import"):
                continue
            for item in masked[match.start(1):match.end(1)].split(","):
                name = item.strip().removeprefix("type ").strip()
                if name in wanted:
                    self.targets[path, name].add(match[2])

    def _target_paths(self, root: str, path: str, module: str) -> set[str]:
        if module.startswith("@/"):
            stem = posixpath.join(root, "src", module[2:])
        elif module.startswith(("./", "../")):
            stem = posixpath.join(posixpath.dirname(path), module)
        else:
            # A dependency import in another explicit source contradicts a local match.
            return set()
        stem = posixpath.normpath(stem)
        if stem.endswith((".ts", ".tsx")):
            return {stem}
        return self.modules.intersection(stem + tail for tail in
                                         (".ts", ".tsx", "/index.ts", "/index.tsx"))

    def resolve(self, symbol: str, candidates: list[Candidate], sources: list[dict],
                repo_paths: dict[str, str]) -> tuple[Candidate, dict] | None:
        """Every applicable import must identify the same single declaration."""
        chosen = None
        evidence = []
        for source in sources:
            repo, path = source["repo"], source["path"]
            for module in sorted(self.targets.get((path, symbol), ())):
                if path.endswith(".java"):
                    matches = [c for c in candidates if c.repo == repo
                               and self.java_packages.get(c.path) == module]
                else:
                    paths = self._target_paths(repo_paths[repo], path, module)
                    matches = [c for c in candidates if c.repo == repo and paths == {c.path}
                               and (c.path, symbol) in self.tsx_exports]
                if len(matches) != 1 or (chosen and chosen != matches[0]):
                    return None
                chosen = matches[0]
                evidence.append(f"{path} imports {symbol} from {module}")
        if chosen:
            return chosen, {"source": "import", "evidence": " | ".join(sorted(set(evidence)))}
        return None


def explicit_sources(doc: dict, references: dict, registry: dict, by_id: dict) -> list[dict]:
    """Use only unique, explicit, first-pass anchors. Never chain inferred links."""
    sources = []
    for symbol, origin in references.items():
        if origin != "explicit":
            continue
        ids = registry.get((doc["repo"], symbol)) or [
            aid for (_, name), anchors in registry.items() if name == symbol for aid in anchors
        ]
        if len(ids) == 1:
            sources.append(by_id[ids[0]])
    return sources
