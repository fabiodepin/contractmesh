#!/usr/bin/env python3
"""Resolve explicit path/symbol change bindings (v0 — no structural/semantic)."""

from __future__ import annotations

import posixpath
import re
from pathlib import Path
from typing import Any, Iterable

from contractmesh.engine.index_policy import IndexPolicy, load_index_policy
from contractmesh.engine.obligations.applicability import path_matches_glob

from .errors import ChangeBindingsError
from .models import Binding, BindingContract, BindingSection, ChangeBindingsResult
from .registry import BindingRegistry
from .registry_loader import load_binding_registry

# Same shape as preflight: Class.method → also bind on Class.
_METHOD_SUFFIX_RE = re.compile(r"^([A-Z][A-Za-z0-9]+)\.([a-z][A-Za-z0-9_]*)$")


def normalize_relative_path(path: str) -> str:
    text = path.replace("\\", "/").strip()
    if not text:
        raise ChangeBindingsError(
            code="invalid_path",
            message="path must be a non-empty workspace-relative path",
            path=path,
        )
    if text.startswith("/") or text.startswith("~"):
        raise ChangeBindingsError(
            code="invalid_path",
            message="path must be workspace-relative, not absolute",
            path=path,
        )
    if "\0" in text:
        raise ChangeBindingsError(
            code="invalid_path",
            message="path contains invalid characters",
            path=path,
        )
    normalized = posixpath.normpath(text)
    if normalized in (".", ""):
        raise ChangeBindingsError(
            code="invalid_path",
            message="path must refer to a file, not the workspace root",
            path=path,
        )
    if normalized.startswith("../") or normalized == "..":
        raise ChangeBindingsError(
            code="invalid_path",
            message="path must not escape the workspace root",
            path=path,
        )
    return normalized


def normalize_paths_changed(paths_changed: Iterable[str] | None) -> tuple[str, ...]:
    if not paths_changed:
        return ()
    return tuple(sorted({normalize_relative_path(path) for path in paths_changed}))


def normalize_symbols_changed(symbols_changed: Iterable[str] | None) -> tuple[str, ...]:
    if not symbols_changed:
        return ()
    cleaned: set[str] = set()
    for raw in symbols_changed:
        symbol = str(raw).strip()
        if not symbol:
            raise ChangeBindingsError(
                code="invalid_symbol",
                message="symbol must be a non-empty string",
            )
        cleaned.add(symbol)
        # Preflight/agents often pass Class.method; sidecars declare the class.
        match = _METHOD_SUFFIX_RE.match(symbol)
        if match:
            cleaned.add(match.group(1))
    return tuple(sorted(cleaned))


def validate_paths_allowed(
    paths_changed: Iterable[str],
    policy: IndexPolicy,
) -> tuple[str, ...]:
    normalized = normalize_paths_changed(paths_changed)
    for path in normalized:
        decision = policy.explain(path)
        if not decision.allowed:
            raise ChangeBindingsError(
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


def resolve_change_bindings(
    *,
    registry: BindingRegistry,
    paths_changed: Iterable[str] | None = None,
    symbols_changed: Iterable[str] | None = None,
    policy: IndexPolicy | None = None,
) -> ChangeBindingsResult:
    """Map changed paths/symbols to explicit contract section bindings (v0).

    Only ``explicit_path`` and ``symbol`` bindings are produced. Every binding
    has ``action=required_review``, a non-empty ``section``, and evidence that
    names the matched path/symbol and rule. No structural or semantic inference.
    """
    paths = (
        validate_paths_allowed(paths_changed or (), policy)
        if policy is not None
        else normalize_paths_changed(paths_changed)
    )
    symbols = normalize_symbols_changed(symbols_changed)

    bindings: list[Binding] = []
    for contract in registry.contracts:
        for section in contract.sections:
            bindings.extend(
                _bindings_for_section(
                    contract=contract,
                    section=section,
                    paths=paths,
                    symbols=symbols,
                    policy=policy,
                )
            )

    bindings.sort(key=_binding_sort_key)
    # Deterministic dedupe: same contract/section/type/evidence once.
    unique: list[Binding] = []
    seen: set[tuple[Any, ...]] = set()
    for binding in bindings:
        key = _binding_identity(binding)
        if key in seen:
            continue
        seen.add(key)
        unique.append(binding)

    return ChangeBindingsResult(
        bindings=tuple(unique),
        version="v0",
        paths_changed=paths,
        symbols_changed=symbols,
    )


def compute_change_bindings(
    workspace: Path,
    *,
    paths_changed: Iterable[str] | None = None,
    symbols_changed: Iterable[str] | None = None,
    manifest: dict[str, Any] | None = None,
    policy: IndexPolicy | None = None,
) -> ChangeBindingsResult:
    """Load workspace binding sidecars and resolve (IndexPolicy-aware)."""
    root = workspace.resolve()
    if policy is None:
        policy = load_index_policy(root)
    registry = load_binding_registry(root, manifest=manifest)
    return resolve_change_bindings(
        registry=registry,
        paths_changed=paths_changed,
        symbols_changed=symbols_changed,
        policy=policy,
    )


def _bindings_for_section(
    *,
    contract: BindingContract,
    section: BindingSection,
    paths: tuple[str, ...],
    symbols: tuple[str, ...],
    policy: IndexPolicy | None,
) -> list[Binding]:
    out: list[Binding] = []
    trust = contract.trust_level or "confirmed"

    for rule in section.applies_to.paths:
        for path in paths:
            if not path_matches_glob(path, rule):
                continue
            repo = _resolve_repo(path, contract=contract, policy=policy)
            out.append(
                Binding(
                    contract_id=contract.contract_id,
                    section=section.id,
                    confidence="high",
                    binding_type="explicit_path",
                    action="required_review",
                    evidence={
                        "path": path,
                        "rule": rule,
                        "trust_level": trust,
                    },
                    repo=repo,
                    section_title=section.title,
                )
            )

    # Evidence stores the matched rule (class). Class.method inputs expand in
    # normalize_symbols_changed so they hit the same rules.
    for rule in section.applies_to.symbols:
        for symbol in symbols:
            if symbol != rule:
                continue
            out.append(
                Binding(
                    contract_id=contract.contract_id,
                    section=section.id,
                    confidence="high",
                    binding_type="symbol",
                    action="required_review",
                    evidence={
                        "symbol": symbol,
                        "rule": rule,
                        "trust_level": trust,
                    },
                    repo=contract.repo,
                    section_title=section.title,
                )
            )

    return out


def _resolve_repo(
    path: str,
    *,
    contract: BindingContract,
    policy: IndexPolicy | None,
) -> str | None:
    if contract.repo:
        return contract.repo
    if policy is None:
        return None
    repo_name, _repo_path = policy.resolve_repo(path)
    return repo_name or None


def _binding_sort_key(binding: Binding) -> tuple[Any, ...]:
    section_key: tuple[int, str | int]
    if binding.section.isdigit():
        section_key = (0, int(binding.section))
    else:
        section_key = (1, binding.section)
    evidence = binding.evidence
    matched = evidence.get("path") or evidence.get("symbol") or ""
    rule = evidence.get("rule") or ""
    return (
        binding.contract_id,
        section_key,
        binding.binding_type,
        matched,
        rule,
        binding.repo or "",
    )


def _binding_identity(binding: Binding) -> tuple[Any, ...]:
    evidence = binding.evidence
    return (
        binding.contract_id,
        binding.section,
        binding.binding_type,
        evidence.get("path"),
        evidence.get("symbol"),
        evidence.get("rule"),
        binding.action,
    )
