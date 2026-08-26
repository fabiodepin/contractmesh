#!/usr/bin/env python3
"""Orchestration entry for completion_check (MCP and CLI call this, not the MCP handler)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from contractmesh.engine.index_policy import load_index_policy

from .check import completion_check as run_completion_check
from .errors import CompletionCheckError
from .registry_loader import load_obligation_registry
from .paths import validate_paths_allowed
from .workspace_state import load_workspace_state


def compute_completion_check(
    workspace: Path,
    paths_changed: list[str],
) -> dict[str, Any]:
    """Run completion_check with IndexPolicy boundary and return a JSON-ready dict.

    Called explicitly by MCP/CLI — never auto-run on session end or inferred
    "done" state. Success responses mirror :meth:`CompletionResult.as_dict`.
    Errors use ``{"error": {"code", "message", "path?"}}`` — no tracebacks.
    """
    root = workspace.resolve()
    if not root.is_dir():
        return CompletionCheckError(
            code="workspace_not_found",
            message=f"workspace directory not found: {root}",
        ).as_dict()

    try:
        policy = load_index_policy(root)
    except (ValueError, FileNotFoundError) as exc:
        return CompletionCheckError(
            code="configuration_error",
            message=str(exc),
        ).as_dict()

    try:
        paths = validate_paths_allowed(paths_changed, policy)
    except CompletionCheckError as exc:
        return exc.as_dict()

    try:
        state = load_workspace_state(root, policy=policy)
    except CompletionCheckError as exc:
        return exc.as_dict()

    try:
        registry = load_obligation_registry(root)
    except CompletionCheckError as exc:
        return exc.as_dict()

    result = run_completion_check(
        paths,
        registry=registry,
        workspace=state,
        policy=policy,
    )
    return result.as_dict()
