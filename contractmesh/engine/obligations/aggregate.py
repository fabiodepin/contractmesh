#!/usr/bin/env python3
"""Aggregate per-obligation evaluations into a completion result."""

from __future__ import annotations

from .models import (
    AgentPolicy,
    AggregateStatus,
    CompletionResult,
    ObligationEvaluation,
    VerificationKind,
)


def aggregate_completion_result(
    evaluations: list[ObligationEvaluation],
) -> CompletionResult:
    ordered = tuple(sorted(evaluations, key=lambda item: item.id))
    blocked: list[str] = []
    unresolved_warn: list[str] = []
    has_warning = False

    for evaluation in ordered:
        if evaluation.status == "unresolved":
            if evaluation.severity in ("warn", "block"):
                unresolved_warn.append(evaluation.id)
            has_warning = True
            continue
        if evaluation.status == "failed":
            if evaluation.severity == "block":
                blocked.append(evaluation.id)
            elif evaluation.severity == "warn":
                has_warning = True

    status: AggregateStatus
    if blocked:
        status = "blocked"
    elif has_warning:
        status = "warning"
    else:
        status = "passed"

    can_mark_done = not blocked
    requires_ack = any(
        evaluation.severity in ("warn", "block")
        and evaluation.status in ("failed", "unresolved")
        for evaluation in ordered
    )

    applicable = len(ordered)
    verification: VerificationKind = (
        "evaluated" if applicable > 0 else "no_applicable_obligations"
    )

    agent_policy = AgentPolicy(
        can_mark_done=can_mark_done,
        requires_ack=requires_ack,
        blocked_obligations=tuple(sorted(blocked)),
        unresolved_obligations=tuple(sorted(unresolved_warn)),
    )

    return CompletionResult(
        status=status,
        can_mark_done=can_mark_done,
        requires_ack=requires_ack,
        obligations=ordered,
        agent_policy=agent_policy,
        applicable_obligations=applicable,
        verification=verification,
    )
