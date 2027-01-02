#!/usr/bin/env python3
"""Discover and load obligation registries from a workspace."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from contractmesh.engine.index_policy import IndexPolicy, load_index_policy

from .errors import CompletionCheckError
from .registry import ObligationRegistry


def discover_obligation_sidecars(workspace: Path, manifest: dict[str, Any]) -> list[Path]:
    workspace = workspace.resolve()
    found: set[Path] = set()
    docs = manifest.get("docs") or {}
    contract_roots = docs.get("contracts") or []
    if isinstance(contract_roots, str):
        contract_roots = [contract_roots]

    for rel in [*contract_roots, "docs/contracts"]:
        rel_text = str(rel).replace("\\", "/")
        candidate = workspace / rel_text
        if not candidate.is_relative_to(workspace) or candidate.resolve() != candidate:
            raise CompletionCheckError("registry_invalid", "Expected workspace-local contract roots without symlinks")
        if candidate.is_file() and candidate.name.endswith(".obligations.yml"):
            found.add(candidate)
            continue
        if candidate.is_dir():
            for path in sorted(candidate.rglob("*.obligations.yml")):
                found.add(path)

    return sorted(found)


def load_obligation_registry(
    workspace: Path,
    manifest: dict[str, Any] | None = None,
    *,
    policy: IndexPolicy | None = None,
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

    policy = policy or load_index_policy(root, manifest)
    obligations = []
    seen = set()
    for sidecar in discover_obligation_sidecars(root, manifest):
        rel = sidecar.relative_to(root).as_posix()
        if not policy.allows(sidecar.relative_to(policy.workspace).as_posix(), count=False):
            raise CompletionCheckError("registry_invalid", "Obligation sidecar outside the workspace IndexPolicy")
        try:
            if sidecar.is_symlink():
                raise ValueError("expected a regular file, not a symlink")
            reg = ObligationRegistry.from_sidecar(sidecar)
            for rule in reg.obligations:
                oid = rule.normalized_id()
                if oid in seen:
                    raise ValueError(f"duplicate obligation id {oid}")
                seen.add(oid)
                obligations.append(replace(rule, source=rel))
        except (ValueError, OSError) as exc:
            reason = "cannot read file as UTF-8" if isinstance(exc, (OSError, UnicodeError)) else str(exc)
            raise CompletionCheckError(
                code="registry_invalid",
                message=f"invalid obligation sidecar: {rel}: {reason}",
                path=rel,
            ) from exc

    return ObligationRegistry.from_obligations(obligations)
