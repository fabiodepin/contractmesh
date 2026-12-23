"""Discover proposed changes at the workspace root and declared repository roots."""
from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
from typing import Iterator

from .index_policy import IndexPolicy


# A docs/specs mirror also needs protection from the generic docs/** collector.
ROOTS = {
    "spec-kit": ("specs", "docs/specs"),
    "kiro": (".kiro/specs",),
    "openspec": ("openspec/changes",),
}
ARTIFACTS = {
    "spec-kit": {"spec.md", "plan.md", "tasks.md"},
    "kiro": {"requirements.md", "bugfix.md", "design.md", "tasks.md"},
    "openspec": {"proposal.md", "design.md", "tasks.md"},
}


def validate_spec_driven(manifest: dict) -> list[str]:
    providers = (manifest.get("index") or {}).get("spec_driven", [])
    if (not isinstance(providers, list)
            or any(not isinstance(p, str) or p not in ROOTS for p in providers)
            or len(providers) != len(set(providers))):
        return ["index.spec_driven must be a list of distinct providers: " + ", ".join(ROOTS)]
    return []


def _local_path(rel: str, policy: IndexPolicy) -> str:
    _, repo_path = policy.resolve_repo(rel)
    return rel.removeprefix(repo_path + "/") if repo_path else rel


def identify(rel: str, policy: IndexPolicy) -> dict | None:
    """Use the path alone. A title or front matter cannot grant authority."""
    local = _local_path(rel, policy)
    for provider, roots in ROOTS.items():
        for root in roots:
            if not local.startswith(root + "/"):
                continue
            parts = local[len(root) + 1:].split("/")
            if len(parts) < 2 or any(p in ("", ".", "..") for p in parts):
                return None
            feature, filename = parts[0], parts[-1]
            if provider == "openspec" and feature == "archive":
                return None
            scope = rel.rsplit("/", len(parts) - 1)[0]
            info = {"provider": provider, "feature": feature, "scope": scope}
            if len(parts) == 2 and filename in ARTIFACTS[provider]:
                return {**info, "artifact": filename[:-3]}
            if (provider == "openspec" and len(parts) == 4
                    and parts[1] == "specs" and filename == "spec.md"):
                return {**info, "artifact": "delta", "capability": parts[2]}
    return None


def reserved(rel: str, policy: IndexPolicy) -> bool:
    """Overlapping document roots must not turn proposals or history into contracts."""
    local = _local_path(rel, policy)
    return local.startswith(("openspec/", ".kiro/specs/")) or identify(rel, policy) is not None


def can_enter(workspace: Path, directory: PurePosixPath, policy: IndexPolicy) -> bool:
    """Check every ancestor, including repository roots, before following a path."""
    if directory.is_absolute() or ".." in directory.parts:
        return False
    parent = Path()
    for part in directory.parts:
        parent /= part
        if (workspace / parent).is_symlink() or not policy.may_enter(parent, count=False):
            return False
    return True


def discover(workspace: Path, policy: IndexPolicy, providers: list[str]) -> Iterator[tuple[str, dict]]:
    """Only visit enabled layouts and permitted directories. Never follow directory links."""
    bases = {Path("."), *(Path(p) for p in policy.repo_paths.values())}
    visited = set()
    for base in sorted(bases):
        for provider in sorted(providers):
            for root in ROOTS[provider]:
                start = base / root
                if start in visited or not can_enter(workspace, start, policy):
                    continue
                visited.add(start)
                for directory, dirs, files in os.walk(workspace / start):
                    relative = Path(directory).relative_to(workspace)
                    depth = len(relative.relative_to(start).parts)
                    if provider == "openspec" and depth == 0:
                        dirs[:] = [d for d in dirs if d != "archive"]
                    if provider == "openspec" and depth == 1:
                        dirs[:] = [d for d in dirs if d == "specs"]
                    if depth >= (3 if provider == "openspec" else 1):
                        dirs.clear()
                    policy.prune_walk_dirs(Path(directory), dirs)
                    dirs.sort()
                    for filename in sorted(files):
                        rel = (relative / filename).as_posix()
                        info = identify(rel, policy)
                        if not info or info["provider"] != provider or not policy.allows(rel):
                            continue
                        path = workspace / rel
                        if not path.is_symlink() and path.is_file():
                            yield rel, info


def summary(data: dict) -> dict:
    """Short provenance for search hits. Full source locations live in the manifest."""
    return {key: len(value) if isinstance(value, list) else value for key, value in data.items()}
