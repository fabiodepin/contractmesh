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
    paths_changed: list[str], *, task: str = "", category: str = "",
    baseline: str | None = None, feedback: dict | None = None, symbols: list[str] | None = None,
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
    payload = result.as_dict()
    from contractmesh.engine.workspace_manifest import load_workspace_manifest
    from contractmesh.engine.workspace_search import load_index
    from contractmesh.engine.intent_review import review_intent

    try:
        configured = load_workspace_manifest(root)["preflight"].get("intent_contracts")
        if (paths and configured) or baseline is not None or feedback is not None:
            review = review_intent(root, *load_index(root), task=task, category=category,
                                   paths=paths, symbols=symbols or [], baseline=baseline, feedback=feedback)
            payload["intent_review"] = review
            if review["agent_policy"]["review_before_proceeding"]:
                if payload["status"] == "passed":
                    payload["status"] = "warning"
                payload["requires_ack"] = payload["agent_policy"]["requires_ack"] = True
                payload["can_mark_done"] = payload["agent_policy"]["can_mark_done"] = False
    except (OSError, ValueError) as exc:
        return CompletionCheckError(code="intent_review_failed", message=str(exc)).as_dict()
    return payload
