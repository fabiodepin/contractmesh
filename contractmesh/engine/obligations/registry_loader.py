#!/usr/bin/env python3
"""Discover and load obligation registries from a workspace."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .errors import CompletionCheckError
from .registry import ObligationRegistry


def discover_obligation_sidecars(workspace: Path, manifest: dict[str, Any]) -> list[Path]:
    workspace = workspace.resolve()
    found: set[Path] = set()
    docs = manifest.get("docs") or {}
    contract_roots = docs.get("contracts") or []
    if isinstance(contract_roots, str):
        contract_roots = [contract_roots]

    for rel in contract_roots:
        rel_text = str(rel).replace("\\", "/")
        candidate = workspace / rel_text
        if candidate.is_file() and candidate.name.endswith(".obligations.yml"):
            found.add(candidate)
            continue
        if candidate.is_dir():
            for path in sorted(candidate.rglob("*.obligations.yml")):
                found.add(path)

    fallback = workspace / "docs" / "contracts"
    if fallback.is_dir():
        for path in sorted(fallback.rglob("*.obligations.yml")):
            found.add(path)

    return sorted(found)


def load_obligation_registry(
    workspace: Path,
    manifest: dict[str, Any] | None = None,
) -> ObligationRegistry:
    """Load all obligation sidecars declared under manifest contract roots."""
    from contractmesh.engine.workspace_manifest import load_workspace_manifest

    root = workspace.resolve()
    if manifest is None:
        try:
            manifest = load_workspace_manifest(root)
        except FileNotFoundError as exc:
            raise CompletionCheckError(
                code="workspace_not_found",
                message="contractmesh.yml not found; run contractmesh init --here",
            ) from exc

    obligations = []
    for sidecar in discover_obligation_sidecars(root, manifest):
        try:
            reg = ObligationRegistry.from_sidecar(sidecar)
            obligations.extend(reg.obligations)
        except (ValueError, KeyError, TypeError) as exc:
            rel = sidecar.relative_to(root).as_posix()
            raise CompletionCheckError(
                code="registry_invalid",
                message=f"invalid obligation sidecar: {rel}",
            ) from exc

    return ObligationRegistry.from_obligations(obligations)
