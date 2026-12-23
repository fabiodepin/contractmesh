#!/usr/bin/env python3
"""Core completion_check engine entry (no workspace I/O)."""

from __future__ import annotations

from dataclasses import replace
from typing import Iterable

from contractmesh.engine.check_coverage import CheckCoverage
from contractmesh.engine.index_policy import IndexPolicy

from .aggregate import aggregate_completion_result
from .applicability import resolve_applicable_obligations
from .evaluation import evaluate_obligation
from .models import CompletionResult, WorkspaceState
from .paths import normalize_paths_changed, validate_paths_allowed
from .registry import ObligationRegistry


def completion_check(
    paths_changed: Iterable[str],
    *,
    registry: ObligationRegistry,
    workspace: WorkspaceState,
    policy: IndexPolicy | None = None,
) -> CompletionResult:
    """Evaluate applicable obligations for changed paths.

    When ``policy`` is provided, each path is validated against IndexPolicy
    before evaluation. ``agent_policy`` is always derived — callers must not
    supply it.

    ``paths_changed=[]`` yields ``status=passed`` with no obligations.
    """
    if policy is not None:
        paths = validate_paths_allowed(paths_changed, policy)
    else:
        paths = normalize_paths_changed(paths_changed)

    applicable = resolve_applicable_obligations(paths, registry)
    coverage = CheckCoverage(paths)
    evaluations = []
    for obligation, matched_paths in applicable:
        result = evaluate_obligation(obligation, matched_paths, workspace)
        evaluations.append(result)
        verified = {e.path for e in result.evidence if e.type != "unresolved"}
        for path in matched_paths:
            if path in verified:
                coverage.checked(path, "obligation")
            else:
                coverage.skipped(path, "unresolved_obligation", obligation_id=result.id)
    return replace(aggregate_completion_result(evaluations), coverage=coverage.report())
