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
