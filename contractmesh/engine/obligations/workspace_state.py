#!/usr/bin/env python3
"""Policy-scoped workspace snapshots for obligation evaluation."""

from __future__ import annotations

import os
from pathlib import Path

from contractmesh.engine.index_policy import IndexPolicy, load_index_policy

from .errors import CompletionCheckError
from .models import WorkspaceState


def load_workspace_state(
    workspace: Path,
    *,
    policy: IndexPolicy | None = None,
) -> WorkspaceState:
    """Load file contents allowed by IndexPolicy only.

    ``completion_check`` must never read paths the workspace policy denies.
    """
    root = workspace.resolve()
    if not root.is_dir():
        raise CompletionCheckError(
            code="workspace_not_found",
            message=f"workspace directory not found: {root}",
        )
    policy = policy or load_index_policy(root)
    files: dict[str, str] = {}

    for dirpath, dirnames, filenames in os.walk(root):
        policy.prune_walk_dirs(Path(dirpath), dirnames)
        for name in filenames:
            abs_path = Path(dirpath) / name
            try:
                rel = abs_path.relative_to(root).as_posix()
            except ValueError:
                continue
            if rel.startswith(".git/"):
                continue
            if abs_path.is_symlink() or not abs_path.is_file() or not policy.allows(rel, count=False):
                continue
            files[rel] = abs_path.read_text(encoding="utf-8", errors="replace")

    return WorkspaceState(files=files)


def load_workspace_state_or_error(
    workspace: Path,
    *,
    policy: IndexPolicy | None = None,
) -> WorkspaceState | CompletionCheckError:
    try:
        return load_workspace_state(workspace, policy=policy)
    except ValueError as exc:
        return CompletionCheckError(
            code="configuration_error",
            message=str(exc),
        )
    except FileNotFoundError as exc:
        return CompletionCheckError(
            code="workspace_not_found",
            message=str(exc),
        )
