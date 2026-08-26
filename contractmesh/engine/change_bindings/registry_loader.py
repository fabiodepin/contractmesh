#!/usr/bin/env python3
"""Discover and load change-binding sidecars from a workspace."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .errors import ChangeBindingsError
from .registry import BindingRegistry


def discover_binding_sidecars(workspace: Path, manifest: dict[str, Any]) -> list[Path]:
    workspace = workspace.resolve()
    found: set[Path] = set()
    docs = manifest.get("docs") or {}
    contract_roots = docs.get("contracts") or []
    if isinstance(contract_roots, str):
        contract_roots = [contract_roots]

    for rel in contract_roots:
        rel_text = str(rel).replace("\\", "/")
        candidate = workspace / rel_text
        if candidate.is_file() and candidate.name.endswith(".bindings.yml"):
            found.add(candidate)
            continue
        if candidate.is_dir():
            for path in sorted(candidate.rglob("*.bindings.yml")):
                found.add(path)

    fallback = workspace / "docs" / "contracts"
    if fallback.is_dir():
        for path in sorted(fallback.rglob("*.bindings.yml")):
            found.add(path)

    return sorted(found)


def load_binding_registry(
    workspace: Path,
    manifest: dict[str, Any] | None = None,
) -> BindingRegistry:
    """Load all ``*.bindings.yml`` sidecars under manifest contract roots."""
    from contractmesh.engine.workspace_manifest import load_workspace_manifest

    root = workspace.resolve()
    if manifest is None:
        try:
            manifest = load_workspace_manifest(root)
        except FileNotFoundError as exc:
            raise ChangeBindingsError(
                code="workspace_not_found",
                message="contractmesh.yml not found; run contractmesh init --here",
            ) from exc

    contracts = []
    for sidecar in discover_binding_sidecars(root, manifest):
        try:
            reg = BindingRegistry.from_sidecar(sidecar)
            contracts.extend(reg.contracts)
        except (ValueError, KeyError, TypeError) as exc:
            try:
                rel = sidecar.relative_to(root).as_posix()
            except ValueError:
                rel = sidecar.as_posix()
            raise ChangeBindingsError(
                code="registry_invalid",
                message=f"invalid bindings sidecar: {rel}",
                path=rel,
                details={"error": str(exc)},
            ) from exc

    return BindingRegistry.from_contracts(contracts)
