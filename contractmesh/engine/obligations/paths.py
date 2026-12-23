#!/usr/bin/env python3
"""Path normalization and IndexPolicy validation for obligations."""

from __future__ import annotations

import posixpath
from pathlib import PureWindowsPath
from typing import Iterable

from contractmesh.engine.index_policy import IndexPolicy

from .errors import CompletionCheckError


def normalize_relative_path(path: str) -> str:
    text = path.replace("\\", "/").strip()
    if not text:
        raise CompletionCheckError(
            code="invalid_path",
            message="path must be a non-empty workspace-relative path",
            path=path,
        )
    if text.startswith(("/", "~")) or PureWindowsPath(text).drive:
        raise CompletionCheckError(
            code="invalid_path",
            message="path must be workspace-relative, not absolute",
            path=path,
        )
    if "\0" in text:
        raise CompletionCheckError(
            code="invalid_path",
            message="path contains invalid characters",
            path=path,
        )
    normalized = posixpath.normpath(text)
    if normalized in (".", ""):
        raise CompletionCheckError(
            code="invalid_path",
            message="path must refer to a file, not the workspace root",
            path=path,
        )
    if normalized.startswith("../") or normalized == "..":
        raise CompletionCheckError(
            code="invalid_path",
            message="path must not escape the workspace root",
            path=path,
        )
    return normalized


def normalize_paths_changed(paths_changed: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted({normalize_relative_path(path) for path in paths_changed}))


def validate_paths_allowed(
    paths_changed: Iterable[str],
    policy: IndexPolicy,
) -> tuple[str, ...]:
    """Normalize paths and ensure IndexPolicy permits reading each one."""
    normalized = normalize_paths_changed(paths_changed)
    for path in normalized:
        decision = policy.explain(path)
        if not decision.allowed:
            raise CompletionCheckError(
                code="path_not_allowed",
                message="Path is outside the workspace IndexPolicy.",
                path=path,
                details={
                    "reason": decision.reason,
                    "mode": decision.mode,
                    "matched_exclude": decision.matched_exclude,
                    "matched_ignore": decision.matched_ignore,
                },
            )
    return normalized
