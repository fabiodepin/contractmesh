"""PR-local declarations for coverage diagnostics. These never enter the search index."""
from __future__ import annotations

import re
from bisect import bisect_right
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

from .build_code_anchors import (
    PASCAL_RE, TS_EXPORT_TYPE_RE, TS_EXPORT_VALUE_RE, collect_ts_sources, collect_vue_sources,
    java_declarations, should_index_java,
)
from .pr_evidence import eligible_source
from .source_mask import mask_source
from .spec_conflicts import is_authority
from .spec_extraction import visible_lines


def _declarations(path, text):
    if path.endswith(".vue"):
        stem = Path(path).stem
        tag = re.search(r"(?m)^\s*(<(?:template|script)\b)", re.sub(
            r"<!--.*?-->", lambda m: "\n" * m[0].count("\n"), text, flags=re.S))
        if PASCAL_RE.fullmatch(stem) and tag:
            yield stem, text.count("\n", 0, tag.start(1)) + 1, "component"
        return
    masked = mask_source(path, text)
    if path.endswith(".java"):
        for name, line, kind, _ in java_declarations(masked):
            yield name, line, kind
    else:
        for pattern in (TS_EXPORT_TYPE_RE, TS_EXPORT_VALUE_RE):
            for m in pattern.finditer(masked):
                yield m.groups()[-1], masked.count("\n", 0, m.start()) + 1, m[1] or m[2]


def _prioritize(declarations, before, text):
    """Order hints by proximity to head hunks. Never infer a link from proximity."""
    if len(declarations) < 2 or not before or len(before) > 512_000 or before.count("\n") > 10_000:
        return
    lines = [item[1] for item in declarations]
    near = set()
    for op, _, _, start, end in SequenceMatcher(None, before.splitlines(), text.splitlines()).get_opcodes():
        if op != "equal":
            left = bisect_right(lines, start + 1)
            near.update(lines[max(0, left - 1):max(left, bisect_right(lines, end))])
    declarations.sort(key=lambda item: item[1] not in near)


def _references(index, policy, sources):
    """Reuse unresolved destination references only when the file identity is unambiguous."""
    components = defaultdict(list)
    for path in sources:
        if path.endswith(".vue"):
            components[policy.resolve_repo(path)[0], Path(path).stem].append(path)
    refs = defaultdict(list)
    for key, doc in index.documents.items():
        if not is_authority(doc) and doc.get("trust_level") != "partial":
            continue
        repo = doc.get("repo")
        for issue in doc.get("symbol_diagnostics", []):
            name, reason = issue["symbol"], issue["reason"]
            paths = issue.get("candidates", [])
            if reason == "capacity" and len(paths) == 1:
                path = paths[0]
            elif reason == "not_found" and len(components[repo, name]) == 1:
                path = components[repo, name][0]
            else:
                continue
            if path not in sources or policy.resolve_repo(path)[0] != repo:
                continue
            token = re.compile(r"(?<!\w)" + re.escape(name) + r"(?!\w)")
            for line, text in visible_lines(index.text(key)):
                if token.search(text):
                    refs[path, name].append({"doc_id": key, "path": doc["path"], "line": line, "symbol": name,
                                             "trust_level": doc["trust_level"], "diagnostic": reason})
                    break
    return refs


def local_anchors(index, snapshot, policy):
    paths = [p for p in snapshot.changed if p in snapshot.sources and not index.anchors.get(p)
             and p.endswith((".java", ".ts", ".tsx", ".vue"))]
    if not paths:
        return
    refs = _references(index, policy, snapshot.sources)
    collected = {}
    for path in paths:
        if not eligible_source(path):
            index.missing[path] = "excluded_source"
            continue
        repo, root = policy.resolve_repo(path)
        if root is None:
            index.missing[path] = "outside_repository"
            continue
        source = index.root / path
        with source.open("rb") as stream:
            raw = stream.read(512_001)
        if len(raw) > 512_000 or b"\0" in raw or raw.count(b"\n") > 10_000:
            index.missing[path] = "binary_or_large"
            continue
        text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
        declarations = sorted(_declarations(path, text), key=lambda d: d[1])
        if not declarations:
            index.missing[path] = "unsupported_declaration"
            continue

        _prioritize(declarations, snapshot.previous_code.get(path), text)
        references = [ref for name, _, _ in declarations for ref in refs[path, name]]
        if any(ref["diagnostic"] == "capacity" for ref in references):
            reason = "capacity"
        elif path.endswith(".java"):
            reason = "not_indexed" if should_index_java(Path(path)) else "outside_collection"
        else:
            collect = collect_vue_sources if path.endswith(".vue") else collect_ts_sources
            if (root, collect) not in collected:
                collected[root, collect] = set(collect(index.root, root))
            reason = "not_indexed" if source in collected[root, collect] else "outside_collection"
        index.local[path] = {
            "path": path, "repo": repo, "trust_level": "inferred", "scope": "pull_request", "reason": reason,
            "declarations": [{"symbol": name, "line": line, "kind": kind} for name, line, kind in declarations],
            "references": references,
        }
