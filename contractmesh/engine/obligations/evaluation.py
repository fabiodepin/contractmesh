#!/usr/bin/env python3
"""Evaluate individual obligations against workspace facts."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Iterable
import posixpath

from contractmesh.engine.source_mask import TS_NON_CODE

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

# Only quoted module tokens in code can contribute evidence. The mask below
# preserves offsets so that the module name can be read from the original token.
_STATIC_IMPORT = re.compile(
    r"^[^\S\n]*(?:(?:import|export)\s+[\w*{}\s,]+\bfrom\s+|import\s+)(?P<module>\x00)",
    re.MULTILINE,
)
# Consume a template as a unit, including nested templates in interpolations.
_JS_TOKEN = re.compile(r"`|" + TS_NON_CODE.pattern, re.DOTALL)
_EXPRESSION_TOKEN = re.compile(r"[{}]|" + _JS_TOKEN.pattern, re.DOTALL)
_TEMPLATE_TOKEN = re.compile(r"\\.|`|\$\{", re.DOTALL)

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
        imports = collect_typescript_import_specifiers(path, content) if content is not None else None
        if imports is None:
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
                    reason=("file not present in workspace snapshot" if content is None
                            else "incomplete template or block comment"),
                )
            )
            continue

        for required in check.requires:
            resolved = _resolve_reference(path, imports, required, workspace)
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


def _template_end(content: str, pos: int) -> int | None:
    # Zero denotes template text. Positive depths count braces in an expression.
    depths = [0]
    while depths:
        pattern = _EXPRESSION_TOKEN if depths[-1] else _TEMPLATE_TOKEN
        token = pattern.search(content, pos)
        if not token:
            return None
        pos = token.end()
        if token[0] == "`":
            if depths[-1]:
                depths.append(0)
            else:
                depths.pop()
        elif token[0] in ("${", "{"):
            depths[-1] += 1
        elif token[0] == "}":
            depths[-1] -= 1
    return pos


def collect_typescript_import_specifiers(path: str, content: str) -> tuple[str, ...] | None:
    """Read static module tokens, returning None for incomplete multiline text."""
    literals: dict[int, str] = {}
    parts = []
    pos = 0
    while match := _JS_TOKEN.search(content, pos):
        start = match.start()
        parts.append(content[pos:start])
        raw = match[0]
        end = _template_end(content, match.end()) if raw == "`" else match.end()
        if end is None or (raw.startswith("/*") and not raw.endswith("*/")):
            return None
        pos = end
        if raw.startswith("/"):
            parts.append(re.sub(r"[^\n]", " ", raw))
        else:
            if raw[0] in ("'", '"'):
                literals[start] = raw[1:-1]
            parts.append("\x00" + " " * (end - start - 1))

    parts.append(content[pos:])
    code = "".join(parts)
    return tuple(sorted({literals[m.start("module")] for m in _STATIC_IMPORT.finditer(code)
                         if m.start("module") in literals}))


def _resolve_reference(
    source_path: str,
    imports: tuple[str, ...],
    required_path: str,
    workspace: WorkspaceState,
) -> str | None:
    required_variants = set(_path_variants(_normalize_path(required_path)))
    for spec in imports:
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
