#!/usr/bin/env python3
"""Evaluate individual obligations against workspace facts."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Iterable
import posixpath

from .models import (
    COLLECTOR_TYPESCRIPT_IMPORT,
    TRUST_LEVEL_IMPLEMENTATION,
    Evidence,
    Obligation,
    ObligationEvaluation,
    ObligationStatus,
    ReferenceCheck,
    WorkspaceState,
)

IMPORT_FROM_TS = re.compile(
    r"""^\s*import\s+(?:type\s+)?(?:[\w*{}\s,]+)\s+from\s+['"]([^'"]+)['"]""",
    re.MULTILINE,
)
IMPORT_SIDE_EFFECT_TS = re.compile(
    r"""^\s*import\s+['"]([^'"]+)['"]\s*;?\s*$""",
    re.MULTILINE,
)
EXPORT_FROM_TS = re.compile(
    r"""^\s*export\s+(?:type\s+)?(?:[\w*{}\s,]+)\s+from\s+['"]([^'"]+)['"]""",
    re.MULTILINE,
)

_TS_EXTENSIONS = (".tsx", ".ts", ".jsx", ".js")


def evaluate_obligation(
    obligation: Obligation,
    applicable_paths: Iterable[str],
    workspace: WorkspaceState,
) -> ObligationEvaluation:
    paths = tuple(sorted({_normalize_path(p) for p in applicable_paths}))
    oid = obligation.normalized_id()

    if obligation.evidence_mode == "human":
        return ObligationEvaluation(
            id=oid,
            revision=obligation.revision,
            contract_id=obligation.contract_id,
            severity=obligation.severity,
            status="unresolved",
            evidence_mode=obligation.evidence_mode,
            reason="human evidence_mode cannot be auto-evaluated",
        )

    if obligation.evidence_mode == "semantic":
        return ObligationEvaluation(
            id=oid,
            revision=obligation.revision,
            contract_id=obligation.contract_id,
            severity=obligation.severity,
            status="unresolved",
            evidence_mode=obligation.evidence_mode,
            reason="semantic evidence_mode is not supported in v0",
        )

    if obligation.check.type == "reference":
        return _evaluate_reference(obligation, paths, workspace)

    return ObligationEvaluation(
        id=oid,
        revision=obligation.revision,
        contract_id=obligation.contract_id,
        severity=obligation.severity,
        status="unresolved",
        evidence_mode=obligation.evidence_mode,
        reason=f"unsupported check type: {obligation.check.type}",
    )


def _evaluate_reference(
    obligation: Obligation,
    paths: tuple[str, ...],
    workspace: WorkspaceState,
) -> ObligationEvaluation:
    check = obligation.check
    assert isinstance(check, ReferenceCheck)
    oid = obligation.normalized_id()
    evidence: list[Evidence] = []
    failures = 0
    unresolved = 0

    for path in paths:
        content = workspace.files.get(path)
        if content is None:
            unresolved += 1
            evidence.append(
                Evidence(
                    type="unresolved",
                    obligation_id=oid,
                    revision=obligation.revision,
                    check_type="reference",
                    path=path,
                    collector=COLLECTOR_TYPESCRIPT_IMPORT,
                    trust_level=TRUST_LEVEL_IMPLEMENTATION,
                    reason="file not present in workspace snapshot",
                )
            )
            continue

        for required in check.requires:
            resolved = _resolve_reference(path, content, required, workspace)
            if resolved is None:
                failures += 1
                evidence.append(
                    Evidence(
                        type="missing_reference",
                        obligation_id=oid,
                        revision=obligation.revision,
                        check_type="reference",
                        path=path,
                        collector=COLLECTOR_TYPESCRIPT_IMPORT,
                        trust_level=TRUST_LEVEL_IMPLEMENTATION,
                        expected=required,
                    )
                )
            else:
                evidence.append(
                    Evidence(
                        type="reference_found",
                        obligation_id=oid,
                        revision=obligation.revision,
                        check_type="reference",
                        path=path,
                        collector=COLLECTOR_TYPESCRIPT_IMPORT,
                        trust_level=TRUST_LEVEL_IMPLEMENTATION,
                        expected=required,
                        resolved_import=resolved,
                    )
                )

    evidence.sort(key=lambda item: (item.path, item.expected or "", item.type))

    if failures:
        status: ObligationStatus = "failed"
    elif unresolved:
        status = "unresolved"
    else:
        status = "passed"

    return ObligationEvaluation(
        id=oid,
        revision=obligation.revision,
        contract_id=obligation.contract_id,
        severity=obligation.severity,
        status=status,
        evidence_mode=obligation.evidence_mode,
        evidence=tuple(evidence),
    )


def collect_typescript_import_specifiers(path: str, content: str) -> tuple[str, ...]:
    """Structural TS/TSX import extraction — not free-text search."""
    del path  # reserved for future per-file collector routing
    specifiers: list[str] = []
    for pattern in (IMPORT_FROM_TS, IMPORT_SIDE_EFFECT_TS, EXPORT_FROM_TS):
        specifiers.extend(pattern.findall(content))
    return tuple(sorted(set(specifiers)))


def _resolve_reference(
    source_path: str,
    content: str,
    required_path: str,
    workspace: WorkspaceState,
) -> str | None:
    required_variants = set(_path_variants(_normalize_path(required_path)))
    for spec in collect_typescript_import_specifiers(source_path, content):
        resolved = _resolve_import_specifier(source_path, spec, workspace)
        if resolved is not None and resolved in required_variants:
            return resolved
    return None


def _resolve_import_specifier(
    source_path: str,
    specifier: str,
    workspace: WorkspaceState,
) -> str | None:
    if specifier.startswith("@/"):
        candidate = "src/" + specifier[2:]
    elif specifier.startswith("./") or specifier.startswith("../"):
        base = PurePosixPath(source_path).parent
        candidate = (base / specifier).as_posix()
    else:
        return None
    return _match_workspace_path(_normalize_path(candidate), workspace)


def _match_workspace_path(candidate: str, workspace: WorkspaceState) -> str | None:
    paths = set(workspace.files)
    if candidate in paths:
        return candidate
    if not any(candidate.endswith(ext) for ext in _TS_EXTENSIONS):
        for ext in _TS_EXTENSIONS:
            variant = candidate + ext
            if variant in paths:
                return variant
    return None


def _path_variants(path: str) -> tuple[str, ...]:
    variants = {path}
    for ext in _TS_EXTENSIONS:
        if path.endswith(ext):
            variants.add(path[: -len(ext)])
            break
    else:
        for ext in _TS_EXTENSIONS:
            variants.add(path + ext)
    return tuple(sorted(variants))


def _normalize_path(path: str) -> str:
    return posixpath.normpath(path.replace("\\", "/"))
