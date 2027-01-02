#!/usr/bin/env python3
"""Resolve which obligations apply to a set of changed paths."""

from __future__ import annotations

import posixpath
from typing import Iterable

from contractmesh.engine.index_policy import CompiledPattern, _glob_to_regex

from .models import Obligation
from .registry import ObligationRegistry


def _normalize_path(path: str) -> str:
    return posixpath.normpath(path.replace("\\", "/"))


def path_matches_glob(path: str, pattern: str) -> bool:
    normalized = _normalize_path(path)
    compiled = CompiledPattern(
        raw=pattern,
        glob=pattern.replace("\\", "/"),
        regex=_glob_to_regex(pattern.replace("\\", "/")),
    )
    return bool(compiled.regex.match(normalized))


def paths_matching_glob(paths: Iterable[str], pattern: str) -> tuple[str, ...]:
    matched = [p for p in paths if path_matches_glob(p, pattern)]
    return tuple(sorted(_normalize_path(p) for p in matched))


def resolve_applicable_obligations(
    paths_changed: Iterable[str],
    registry: ObligationRegistry,
) -> list[tuple[Obligation, tuple[str, ...]]]:
    """Return obligations that apply, each with its matching changed paths (sorted)."""
    normalized_paths = tuple(sorted({_normalize_path(p) for p in paths_changed}))
    applicable: list[tuple[Obligation, tuple[str, ...]]] = []

    for obligation in registry.obligations:
        matched: set[str] = set()
        for pattern in obligation.applies_when_paths:
            for path in normalized_paths:
                if path_matches_glob(path, pattern):
                    matched.add(path)
        if matched:
            applicable.append((obligation, tuple(sorted(matched))))

    applicable.sort(key=lambda item: item[0].normalized_id())
    return applicable


def preview_obligations(paths: Iterable[str], registry: ObligationRegistry) -> list[dict]:
    """Describe applicable rules without reading or evaluating the proposed files."""
    return [
        {
            "id": rule.normalized_id(),
            "contract_id": rule.contract_id,
            "revision": rule.revision,
            "source": rule.source,
            "summary": rule.summary,
            "severity": rule.severity,
            "evidence_mode": rule.evidence_mode,
            "matched_paths": list(matched),
            "check": {"type": rule.check.type, "requires": list(rule.check.requires)},
        }
        for rule, matched in resolve_applicable_obligations(paths, registry)
    ]


def obligation_line(rule: dict) -> str:
    scope = ", ".join(rule["matched_paths"])
    required = ", ".join(rule["check"]["requires"])
    return (f"Obligation {rule['id']} v{rule['revision']} ({rule['severity']}, {rule['evidence_mode']}, "
            f"{rule['source']}) for {scope}: {rule['summary']} Required references: {required}")
