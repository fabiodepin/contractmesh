"""Opt-in file history for bootstrap. Never read patches, subjects or identities."""
from __future__ import annotations

import os
import re
import subprocess
from collections import defaultdict
from pathlib import Path

from .bootstrap_review import rank_groups, relevance
from .index_policy import IndexPolicy
from .referenced_anchors import mask_source

DEFAULT_HISTORY = 200
MAX_HISTORY = 500
MAX_FOCUSED_PATHS = 8


def validate_history_limit(limit: int) -> None:
    if not 0 <= limit <= MAX_HISTORY:
        raise ValueError(f"Git history limit must be between 0 and {MAX_HISTORY}")


def _git(root: Path, *args: str, data: bytes = b"") -> bytes:
    # A hook or IDE can export Git variables pointing at an unrelated repository.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0",
               GIT_OPTIONAL_LOCKS="0")
    return subprocess.run(
        ["git", "--no-replace-objects", "--literal-pathspecs", "-c", "core.fsmonitor=false", *args],
        cwd=root, input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
        check=True, timeout=10,
    ).stdout


def _root(workspace: Path, directory: str) -> Path:
    """Search from a declared repository up to, and including, the workspace."""
    current = workspace / directory
    while current != workspace and workspace in current.parents:
        marker = current / ".git"
        if marker.is_symlink() or marker.exists():
            return current
        current = current.parent
    return workspace


def _batches(paths: list[str]):
    """Bound argv independently of the number of files in the project."""
    batch = []
    size = 0
    for path in sorted(paths):
        cost = len(os.fsencode(path)) + 1
        if batch and size + cost > 16000:
            yield batch
            batch, size = [], 0
        batch.append(path)
        size += cost
    if batch:
        yield batch


def _matching_files(root: Path, head: str, paths: list[str]) -> list[str]:
    """Skip untracked files, symlinks and worktree content different from HEAD."""
    records = _git(root, "ls-tree", "-z", head, "--", *paths)
    blobs = {}
    for entry in records.split(b"\0"):
        if entry:
            metadata, path = entry.split(b"\t", 1)
            mode, kind, oid = metadata.split()
            if kind == b"blob" and mode.startswith(b"100"):
                blobs[os.fsdecode(path)] = oid
    tracked = [p for p in paths if p in blobs]
    if not tracked:
        return []
    actual = _git(root, "hash-object", "--no-filters", "--", *tracked).splitlines()
    return [p for p, oid in zip(tracked, actual, strict=True) if oid == blobs[p]]


def _changes(root: Path, mapping: dict[str, str], limit: int, info: dict) -> dict[str, set[str]]:
    marker = root / ".git"
    if marker.is_symlink() or not marker.exists():
        info["status"] = "no_git"
        return {}
    if Path(os.fsdecode(_git(root, "rev-parse", "--show-toplevel").rstrip(b"\n"))) != root:
        raise ValueError("Unexpected repository root")
    head = _git(root, "rev-parse", "--verify", "HEAD^{commit}").strip().decode("ascii")
    # Select one window before applying pathspecs. A quiet file must not pull in older commits.
    revisions = _git(root, "rev-list", "--min-parents=1", "--no-merges",
                     f"--max-count={limit + 1}", head).splitlines()
    selected = revisions[:limit]
    changes = {sha.decode("ascii"): set() for sha in selected}
    stdin = b"".join(sha + b"\n" for sha in selected)
    matched = 0
    for batch in _batches(list(mapping)):
        paths = _matching_files(root, head, batch)
        matched += len(paths)
        if not paths or not selected:
            continue
        # With -z, each record is a full commit ID followed by literal NUL-separated
        # names. Eligible source paths always have an extension, unlike commit IDs.
        output = _git(root, "diff-tree", "--stdin", "-r", "-z", "--no-renames", "--no-ext-diff",
                      "--no-textconv", "--ignore-submodules=all", "--name-only", "--no-abbrev",
                      "--", *paths, data=stdin)
        allowed = set(paths)
        commit = None
        for part in output.split(b"\0"):
            item = os.fsdecode(part)
            if item in changes:
                commit = item
            elif commit and item in allowed:
                changes[commit].add(mapping[item])
    info.update(status="ok", head=head, commits_scanned=len(selected), truncated=len(revisions) > limit,
                shallow=_git(root, "rev-parse", "--is-shallow-repository").strip() == b"true",
                skipped_snapshot=len(mapping) - matched)
    return changes


def _reference(symbol: str | None, test: str, source: str) -> dict | None:
    """Require a separate, present-day signal before boosting a co-change."""
    if not symbol or not symbol.isidentifier() or symbol not in source:
        return None
    pattern = re.compile(rf"\b{re.escape(symbol)}\b")
    for line, text in enumerate(mask_source(test, source).splitlines(), 1):
        if not re.match(r"\s*(?:package|import|from)\b", text) and pattern.search(text):
            return {"symbol": symbol, "line": line}
    return None


def add_history(workspace: Path, policy: IndexPolicy, contracts: list[dict],
                groups: list[dict], limit: int, test_sources: dict[str, str]) -> dict:
    """Annotate existing review groups. Never mine additional files or create drafts."""
    validate_history_limit(limit)
    paths = {}
    tests = set()
    symbols = {}
    for draft in contracts:
        path = draft["evidence"][0]["path"]
        paths[path] = draft["repo"]
        if draft["kind"] == "test":
            tests.add(path)
        elif draft["related_anchors"]:
            symbols[path] = draft["related_anchors"][0]

    mappings = defaultdict(dict)
    for path, repo in paths.items():
        root = _root(workspace, policy.repo_paths[repo])
        mappings[root][(workspace / path).relative_to(root).as_posix()] = path

    repositories = []
    touches = defaultdict(list)
    focused = defaultdict(list)
    together = defaultdict(lambda: defaultdict(list))
    locations = {}
    for root, mapping in sorted(mappings.items()):
        name = root.relative_to(workspace).as_posix()
        info = {"root": name, "files": len(mapping)}
        repositories.append(info)
        try:
            changes = _changes(root, mapping, limit, info)
        except (OSError, ValueError, subprocess.SubprocessError):
            info["status"] = "unavailable"
            continue
        for commit, changed in changes.items():
            # Evaluate width per logical repository so --repo produces the same ranking.
            scoped = defaultdict(set)
            for path in changed:
                scoped[paths[path]].add(path)
                locations[path] = name
                touches[path].append(commit)
            for files in scoped.values():
                if len(files) > MAX_FOCUSED_PATHS:
                    continue
                for path in files:
                    focused[path].append(commit)
                for path in files - tests:
                    for test in files & tests:
                        together[path][test].append(commit)

    boosted = linked = referenced = 0
    for group in groups:
        path = group["path"]
        if path not in touches:
            continue
        links = [
            {"path": test, "count": len(ids), "commits": ids[:3],
             "reference": _reference(symbols.get(path), test, test_sources[test])}
            for test, ids in together[path].items() if len(ids) >= 2
        ]
        links.sort(key=lambda link: (not link["reference"], -link["count"], link["path"]))
        linked += len(links)
        referenced += sum(bool(link["reference"]) for link in links)
        group["git_history"] = {
            "trust_level": "inferred", "root": locations[path],
            "changes": len(touches[path]), "focused_changes": len(focused[path]),
            "commits": touches[path][:3], "focused_commits": focused[path][:3],
            "co_changed_tests": links,
        }
        # Activity alone cannot elevate an isolated declaration or controller dependency.
        if not (group["by_kind"].keys() & {"guard", "limit", "validation", "test"}):
            continue
        bonus = {}
        if len(focused[path]) >= 3:
            bonus["git_repeated_changes"] = 5
        if any(link["reference"] for link in links):
            bonus["git_test_cochange"] = 10
        if bonus:
            boosted += 1
            group["relevance"] = relevance({**group["relevance"]["signals"], **bonus})
    rank_groups(groups)
    return {
        "trust_level": "inferred", "limit": limit, "repositories": repositories,
        "matched_groups": sum("git_history" in g for g in groups),
        "boosted_groups": boosted, "test_links": linked, "test_links_with_reference": referenced,
    }
