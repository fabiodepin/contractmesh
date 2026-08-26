#!/usr/bin/env python3
"""Contract obligations engine — verify before done."""

from __future__ import annotations

from .check import completion_check
from .completion_service import compute_completion_check
from .errors import CompletionCheckError
from .models import CompletionResult, WorkspaceState
from .registry import ObligationRegistry
from .aggregate import aggregate_completion_result
from .applicability import resolve_applicable_obligations
from .evaluation import evaluate_obligation
from .paths import normalize_paths_changed, validate_paths_allowed
from .workspace_state import load_workspace_state

__all__ = [
    "CompletionCheckError",
    "CompletionResult",
    "ObligationRegistry",
    "WorkspaceState",
    "aggregate_completion_result",
    "completion_check",
    "compute_completion_check",
    "evaluate_obligation",
    "load_workspace_state",
    "normalize_paths_changed",
    "resolve_applicable_obligations",
    "validate_paths_allowed",
]
