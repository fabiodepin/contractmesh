#!/usr/bin/env python3
"""Data models for contract obligations and completion verification."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, get_args

from contractmesh.engine.index_policy import _glob_to_regex

from .errors import CompletionCheckError
from .paths import normalize_relative_path

Severity = Literal["info", "warn", "block"]
EvidenceMode = Literal["structural", "semantic", "human"]
CheckType = Literal[
    "reference",
    "test_exists",
    "symbol_touched",
    "file_exists",
    "route_reference",
]
ObligationStatus = Literal["passed", "failed", "unresolved"]
AggregateStatus = Literal["passed", "warning", "blocked"]
VerificationKind = Literal["evaluated", "no_applicable_obligations"]

TRUST_LEVEL_IMPLEMENTATION = "implementation"
COLLECTOR_TYPESCRIPT_IMPORT = "typescript_import"


def _paths(value: Any, field_name: str) -> tuple[str, ...]:
    """Keep the single-path shorthand, but never coerce empty or malformed scopes."""
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, (list, tuple)) or not items:
        raise ValueError(f"{field_name} must contain at least one path")
    paths = []
    for item in items:
        if not isinstance(item, str) or item.strip().startswith(("[", "{")):
            raise ValueError(f"{field_name} expects paths in a YAML block list")
        try:
            paths.append(normalize_relative_path(item))
        except CompletionCheckError as exc:
            raise ValueError(f"{field_name}: {exc.message}") from exc
    return tuple(paths)


@dataclass(frozen=True)
class ReferenceCheck:
    type: Literal["reference"] = "reference"
    requires: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.type != "reference":
            raise ValueError("check.type must be reference")
        object.__setattr__(self, "requires", _paths(self.requires, "check.requires"))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ReferenceCheck:
        if not isinstance(data, dict) or data.get("type") != "reference":
            raise ValueError("check.type must be reference")
        if set(data) - {"type", "requires"}:
            raise ValueError("check supports only type and requires")
        return cls(requires=data.get("requires", ()))


@dataclass(frozen=True)
class Obligation:
    id: str
    revision: int
    applies_when_paths: tuple[str, ...]
    check: ReferenceCheck
    severity: Severity = "warn"
    evidence_mode: EvidenceMode = "structural"
    contract_id: str | None = None
    summary: str = ""
    source: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("id must be a non-empty string")
        if type(self.revision) is not int or self.revision < 1:
            raise ValueError("revision must be a positive integer")
        if self.severity not in get_args(Severity):
            raise ValueError("severity must be info, warn or block")
        if self.evidence_mode not in get_args(EvidenceMode):
            raise ValueError("evidence_mode must be structural, human or semantic")
        if self.evidence_mode != "structural" and self.severity == "block":
            raise ValueError("severity block requires structural evidence_mode")
        paths = _paths(self.applies_when_paths, "applies_when.paths")
        for pattern in paths:
            try:
                _glob_to_regex(pattern)
            except re.error as exc:
                raise ValueError("applies_when.paths contains an invalid pattern") from exc
        object.__setattr__(self, "applies_when_paths", paths)

    @property
    def slug(self) -> str:
        if "." in self.id:
            return self.id.rsplit(".", 1)[-1]
        return self.id

    def normalized_id(self) -> str:
        if self.contract_id and "." not in self.id:
            return f"{self.contract_id}.{self.id}"
        return self.id


@dataclass(frozen=True)
class Evidence:
    type: str
    obligation_id: str
    revision: int
    check_type: CheckType
    path: str
    collector: str
    trust_level: str
    expected: str | None = None
    resolved_import: str | None = None
    reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "type": self.type,
            "obligation_id": self.obligation_id,
            "revision": self.revision,
            "check_type": self.check_type,
            "path": self.path,
            "collector": self.collector,
            "trust_level": self.trust_level,
        }
        if self.expected is not None:
            out["expected"] = self.expected
        if self.resolved_import is not None:
            out["resolved_import"] = self.resolved_import
        if self.reason is not None:
            out["reason"] = self.reason
        return out


@dataclass(frozen=True)
class ObligationEvaluation:
    id: str
    revision: int
    severity: Severity
    status: ObligationStatus
    evidence_mode: EvidenceMode
    evidence: tuple[Evidence, ...] = ()
    contract_id: str | None = None
    reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "revision": self.revision,
            "severity": self.severity,
            "status": self.status,
            "evidence_mode": self.evidence_mode,
            "evidence": [item.as_dict() for item in self.evidence],
        }
        if self.contract_id is not None:
            out["contract_id"] = self.contract_id
        if self.reason is not None:
            out["reason"] = self.reason
        return out


@dataclass(frozen=True)
class AgentPolicy:
    can_mark_done: bool
    requires_ack: bool
    blocked_obligations: tuple[str, ...] = ()
    unresolved_obligations: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "can_mark_done": self.can_mark_done,
            "requires_ack": self.requires_ack,
            "blocked_obligations": list(self.blocked_obligations),
            "unresolved_obligations": list(self.unresolved_obligations),
        }


@dataclass(frozen=True)
class CompletionResult:
    status: AggregateStatus
    can_mark_done: bool
    requires_ack: bool
    obligations: tuple[ObligationEvaluation, ...]
    agent_policy: AgentPolicy
    applicable_obligations: int = 0
    verification: VerificationKind = "no_applicable_obligations"
    coverage: dict = field(default_factory=dict, hash=False)

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "can_mark_done": self.can_mark_done,
            "requires_ack": self.requires_ack,
            "applicable_obligations": self.applicable_obligations,
            "verification": self.verification,
            "coverage": self.coverage,
            "obligations": [item.as_dict() for item in self.obligations],
            "agent_policy": self.agent_policy.as_dict(),
        }


@dataclass(frozen=True)
class WorkspaceState:
    """Snapshot of file contents used for structural collectors."""

    files: dict[str, str]

    @classmethod
    def from_directory(cls, root: Path) -> WorkspaceState:
        """Load all files under root (except ``.git/``).

    **Test-only.** Bypasses IndexPolicy. Production and MCP callers must use
    :func:`load_workspace_state` instead.

    **Invariant:** production code must never construct ``WorkspaceState`` from
    the filesystem without an :class:`~contractmesh.engine.index_policy.IndexPolicy`.
        """
        files: dict[str, str] = {}
        root = Path(root)
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            if rel.startswith(".git/"):
                continue
            files[rel] = path.read_text(encoding="utf-8", errors="replace")
        return cls(files=files)
