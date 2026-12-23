"""Rank advisory evidence per document, independently of anchor resolution."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Iterable, NamedTuple

from .build_contract_crosslinks import iter_document_mentions, preferred_symbols_from_doc

# Only report a bounded sample of locations. Totals always cover the full scan.
_SAMPLE = 8
_LAYOUT = frozenset("src main java lib internal cmd app apps components pages config service services".split())
_WORDS = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\b)|[A-Z]?[a-z]+|[A-Z]+")


@dataclass(frozen=True, order=True)
class Evidence:
    path: str
    line: int
    kind: str
    package: str = ""
    detail: str = ""
    template_line: int = 0
    module: str = ""
    catalogs: tuple[str, ...] = ()
    catalog_key: str = ""
    usage: str = ""
    binding_line: int = 0
    exact_terms: tuple[str, ...] = ()


def _words(text: str) -> set[str]:
    return {w.lower() for w in _WORDS.findall(text) if len(w) >= 4 or w.lower() == "php"}


def adjacent_code(before: str, after: str) -> list[str]:
    """Only complete adjacent inline spans can identify a Go operation."""
    sides = before[-160:].rsplit("`", 2), after[:90].split("`", 2)
    return [side[1] for side in sides if len(side) == 3]


class _Clues(NamedTuple):
    parts: set[str]
    inline: set[str]
    prose: set[str]
    adjacent: set[str]


def _locations(candidates: Iterable[Evidence], adjacent: set[str]) -> list[Evidence]:
    """Keep one location per file and provider, preferring a matched operation."""
    locations = {}
    for example in candidates:
        key = example.path, example.package, example.catalog_key
        match = len(_words(example.detail) & adjacent) if example.kind == "os_call" else 0
        choice = -len(example.exact_terms), -match, example
        if key not in locations or choice < locations[key]:
            locations[key] = choice
    return sorted(example for _, _, example in locations.values())


@dataclass
class EvidenceContext:
    text: str
    repo_by_path: dict[str, str]
    direct: set[str]
    local_repos: set[str]
    mentions: dict[str, list[tuple[int, int]]]

    @classmethod
    def for_document(cls, doc: dict, text: str, by_id: dict, repo_by_path: dict[str, str]):
        """Use only explicit, uniquely linked anchors and exact configured bindings."""
        explicit = set(preferred_symbols_from_doc(doc))
        paths = defaultdict(set)
        direct = set()
        for aid in doc.get("code_anchors", []):
            anchor = by_id[aid]
            if anchor["symbol"] in explicit and not anchor.get("resolution_only"):
                paths[anchor["symbol"]].add(anchor["path"])
        for group in paths.values():
            if len(group) == 1:
                direct.update(group)
        for resolution in doc.get("symbol_resolutions", {}).values():
            if resolution["source"] == "configured":
                direct.add(resolution["target"])
        # A single root repository gives no extra evidence over a global match.
        repos = set()
        if len(set(repo_by_path.values())) > 1:
            repos.add(doc["repo"])
            repos.update(repo_by_path[p] for p in direct if p in repo_by_path)
        mentions = defaultdict(list)
        # A label elsewhere in the document cannot bias a genuine reference.
        for name, start, end, mention in iter_document_mentions(text):
            if mention["category"] in ("reference", "literal"):
                mentions[name].append((start, end))
        return cls(text, repo_by_path, direct, repos, mentions)

    def _clues(self, name: str, *, php_only: bool = False) -> _Clues:
        """Parse complete inline spans outwards from each mention on its own line."""
        inline, prose, adjacent = set(), set(), set()
        for start, end in self.mentions.get(name, []):
            before = self.text[max(0, start - 240):start].rpartition("\n")[2]
            after = self.text[end:end + 160].partition("\n")[0]
            if php_only and not re.search(r"\bphp\b", before + " " + after, re.I):
                continue
            for side in (before.split("`")[::-1], after.split("`")):
                inline.update(side[1:len(side) - 1:2])
            prose.update(_words(before + " " + after))
            # Go os calls require an adjacent command/path with a whole stem.
            for token in adjacent_code(before, after):
                adjacent.update(re.findall(r"[a-z][a-z0-9_]+", token.lower()))
        parts = {part.lower() for token in inline for part in re.split(r"[/\\=:]", token)}
        return _Clues(parts, _words(" ".join(inline)), prose, adjacent)

    def select(self, name: str, candidates: Iterable[Evidence]) -> dict | None:
        clues = self._clues(name)
        php_clues = None
        ranked = []
        for example in _locations(candidates, clues.adjacent):
            cues = clues
            if example.kind == "embedded_php":
                # The PHP cue must accompany the same mention as the operation.
                if php_clues is None:
                    php_clues = self._clues(name, php_only=True)
                cues = php_clues
            path = PurePosixPath(example.path)
            repo = self.repo_by_path.get(example.path, "")
            explicit = example.path in self.direct
            modules = ({part.lower() for part in path.parts} | {repo.lower()}) & cues.parts
            modules -= _LAYOUT | {""}
            if example.module:
                modules.add(example.module)
            module = bool(modules)
            # Only code-formatted tokens can introduce an operation match.
            # Nearby prose can refine that match or a named module.
            stem = _words(path.stem) - _LAYOUT - _words(name)
            operations = stem & cues.inline
            operations.update(example.exact_terms)
            if example.kind == "os_call":
                operations = {path.stem.lower()} & cues.adjacent
            local = repo in self.local_repos
            if example.kind == "embedded_php":
                # A raw string is only corroboration in a matching PHP context.
                if not (explicit or module or operations) or "php" not in cues.prose:
                    continue
            rank = (explicit, len(example.exact_terms), module, len(operations), local,
                    len(stem & cues.prose) if module or operations else 0)
            scope = ("explicit_anchor" if explicit else "operation" if example.exact_terms else
                     "module" if module else "operation" if operations else "repository" if local else "global")
            record = {"path": example.path, "line": example.line, "kind": example.kind,
                      "repo": repo, "scope": scope}
            if example.package:
                record["package"] = example.package
            if example.usage:
                record["usage"] = example.usage
            if example.binding_line:
                record["binding_line"] = example.binding_line
            if example.kind == "vue_import":
                record.update(template_line=example.template_line, import_kind=example.detail)
            if example.catalog_key:
                record.update(catalog_key=example.catalog_key, catalog_paths=list(example.catalogs[:_SAMPLE]))
            if operations or modules:
                record["matched_terms"] = sorted(operations | modules)
            ranked.append((rank, example, record))
        return _report(ranked) if ranked else None


def _sample(rows: list[tuple[tuple, Evidence, dict]]) -> list[dict]:
    """Reserve space for distinct providers, then fill in rank order."""
    first = {}
    for index, (_, example, _) in enumerate(rows):
        first.setdefault(example.package, index)
        if len(first) == _SAMPLE:
            break
    selected = set(first.values())
    for index in range(len(rows)):
        if len(selected) == _SAMPLE:
            break
        selected.add(index)
    return [rows[index][2] for index in sorted(selected)]


def _report(ranked: list[tuple[tuple, Evidence, dict]]) -> dict:
    """Show the leading group and a bounded sample of alternative locations."""
    # Stable location order is for presentation only. Equal evidence stays tied.
    ranked.sort(key=lambda row: row[0], reverse=True)
    best = [row for row in ranked if row[0] == ranked[0][0]]
    top = [row[1] for row in best]
    packages = sorted({entry.package for entry in top if entry.package})
    if len(top) == 1:
        item = top[0]
        location = f"{item.path}:{item.line}"
        if item.catalog_key:
            description = f"{item.catalog_key} in {', '.join(item.catalogs[:_SAMPLE])}, used at {location}"
        elif item.kind == "embedded_php":
            description = f"{item.package} embedded PHP reference in {location}"
        elif item.kind == "os_call":
            description = f"os call in {location}"
        elif item.kind == "vue_import":
            description = f"{item.package} import in {location} (template line {item.template_line})"
        elif item.usage and not item.package:
            description = f"{item.usage} in {location}"
        elif item.usage:
            description = f"{item.package} use ({item.usage}) in {location}"
        elif item.package:
            description = f"{item.package} import in {location}"
        else:
            description = f"{location} ({item.detail})"
    elif top[0].catalog_key:
        keys = sorted({item.catalog_key for item in top})
        description = f"{', '.join(keys[:_SAMPLE])} ({len(top)} tied uses)"
    else:
        provider = ", ".join(packages) or top[0].kind
        files = len({row[1].path for row in ranked})
        description = f"{provider} ({len(top)} tied locations, {files} eligible files)"
    result = {
        "evidence": description,
        "evidence_selection": {
            "scope": best[0][2]["scope"],
            "status": "selected" if len(top) == 1 else "tied",
            "candidate_count": len(ranked), "top_count": len(top),
            "top": _sample(best),
            "alternatives": _sample(ranked[len(top):]),
        },
    }
    if packages:
        result["packages"] = packages
    return result
