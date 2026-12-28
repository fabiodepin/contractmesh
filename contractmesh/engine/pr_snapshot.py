"""Build an isolated review tree from Git objects, independent of the working tree."""
from __future__ import annotations

import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .change_specs import can_enter, identify
from .git_workspace_tools import _run_git, resolve_commit
from .index_policy import load_index_policy
from .obligations.paths import normalize_relative_path
from .pr_diagnostics import CODE_SUFFIXES
from .workspace_manifest import load_workspace_manifest, validate_manifest


_POLICY = {"contractmesh.yml", ".contractmeshignore"}


@dataclass
class Snapshot:
    revisions: dict
    changed: list[str]
    excluded: int
    decision_changes: list[str]
    previous_code: dict[str, str]
    prefix: str
    excluded_by_reason: dict[str, int] = field(default_factory=dict)
    sources: set[str] = field(default_factory=set)


def _tree(repo: Path, revision: str) -> dict[str, str]:
    """Keep object IDs for regular files only. Never follow a link or a submodule."""
    output = _run_git(repo, "ls-tree", "-rz", "--full-tree", revision)
    files = {}
    for record in output.split("\0"):
        if record:
            metadata, path = record.split("\t", 1)
            mode, kind, oid = metadata.split()
            if kind == "blob" and mode.startswith("100"):
                files[path] = oid
    return files


def _blobs(repo: Path, files: dict[str, str]):
    """No checkout, Git filters, hooks, or reads of excluded blob contents."""
    if not files:
        return
    with subprocess.Popen(["git", "cat-file", "--batch"], cwd=repo, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        assert process.stdin and process.stdout
        for path, oid in files.items():
            process.stdin.write(oid.encode("ascii") + b"\n")
            process.stdin.flush()
            header = process.stdout.readline().split()
            if len(header) != 3 or header[:2] != [oid.encode("ascii"), b"blob"]:
                raise ValueError("Missing Git blob. Fetch the full history before running pr check.")
            content = process.stdout.read(int(header[2]))
            if process.stdout.read(1) != b"\n":
                raise ValueError("Incomplete Git blob.")
            yield path, content
        process.stdin.close()
        if process.wait():
            raise ValueError("Could not read the Git snapshot.")


def _copy(repo: Path, dest: Path, files: dict[str, str]) -> None:
    for path, data in _blobs(repo, files):
        target = dest / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(data)


def _safe(path: str) -> bool:
    return (path == normalize_relative_path(path)
            and not {".git", ".contractmesh"}.intersection(path.split("/"))
            and not any(ord(c) < 32 for c in path))


def build_snapshot(workspace: Path, dest: Path, base: str, head: str, repo: str | None) -> Snapshot:
    """Compare the PR delta with the destination's policy, obligations and decisions."""
    if not (workspace / ".git").exists():
        raise ValueError("Run pr check from the root of a Git workspace.")
    config_revision = resolve_commit(workspace, "HEAD" if repo else base)
    config_tree = _tree(workspace, config_revision)
    if "contractmesh.yml" not in config_tree:
        raise ValueError("The policy revision must contain contractmesh.yml.")
    _copy(workspace, dest, {p: config_tree[p] for p in _POLICY if p in config_tree})
    config = load_workspace_manifest(dest)
    policy = load_index_policy(dest, config)
    for path in policy.repo_paths.values():
        if path != "." and not _safe(path):
            raise ValueError("Invalid repository path in contractmesh.yml.")
        (dest / path).mkdir(parents=True, exist_ok=True)
    for paths in config["docs"].values():
        if any(p != "." and not _safe(p) for p in paths):
            raise ValueError("Invalid document path in contractmesh.yml.")
    errors = validate_manifest(dest, config)
    if errors:
        raise ValueError(errors[0])

    root, prefix = workspace, ""
    if repo:
        path = policy.repo_paths.get(repo)
        if not path or path == "." or not can_enter(workspace, Path(path), policy):
            raise ValueError("Select a declared, independent Git repository with --repo.")
        root, prefix = workspace / path, path + "/"
        if not (root / ".git").exists() or (root / ".git").is_symlink():
            raise ValueError("The selected repository needs its own local Git history.")
    target = resolve_commit(root, base) if repo else config_revision
    tip = resolve_commit(root, head)
    common = _run_git(root, "merge-base", target, tip).strip()
    delta = _run_git(root, "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", common, tip, "--")
    changes = {prefix + p for p in delta.split("\0") if p}
    before = _tree(root, target) if repo else config_tree
    after = _tree(root, tip)
    included, decisions = [], []
    selected, previous = {}, {}
    exclusions = Counter()
    for rel in sorted(before.keys() | after.keys() | {p[len(prefix):] for p in changes}):
        path = prefix + rel
        if not _safe(path):
            if path in changes:
                exclusions["unsafe_path"] += 1
            continue
        if rel in _POLICY:
            if path in changes:
                decisions.append(path)
            continue
        inclusion = policy.explain(path)
        if not inclusion.allowed:
            if path in changes:
                exclusions[inclusion.reason] += 1
            continue
        if path in changes:
            included.append(path)
        # Newly authored rules cannot weaken the checks on the same PR.
        decision = (path.lower().endswith((".md", ".obligations.yml", ".bindings.yml"))
                    and not identify(path, policy))
        if decision and path in changes:
            decisions.append(path)
        tree = before if decision else after
        if rel in tree:
            selected[path] = tree[rel]
        if (path in changes and rel in before and rel in after and not decision
                and path.endswith(CODE_SUFFIXES)):
            previous[path] = before[rel]

    _copy(root, dest, selected)
    previous_code = {p: data.decode("utf-8", errors="replace") for p, data in _blobs(root, previous)}
    return Snapshot(
        revisions={"base": target, "head": tip, "merge_base": common, "policy": config_revision, "repo": repo},
        changed=included, excluded=sum(exclusions.values()), excluded_by_reason=dict(exclusions),
        decision_changes=decisions, previous_code=previous_code, prefix=prefix,
        sources={path for path in selected if path.endswith(CODE_SUFFIXES)},
    )
