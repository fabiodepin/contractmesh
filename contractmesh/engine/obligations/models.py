#!/usr/bin/env python3
"""Data models for contract obligations and completion verification."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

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


@dataclass(frozen=True)
class ReferenceCheck:
    type: Literal["reference"] = "reference"
    requires: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ReferenceCheck:
        requires = data.get("requires") or []
        if isinstance(requires, str):
            requires = [requires]
        return cls(requires=tuple(str(r).replace("\\", "/") for r in requires))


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
