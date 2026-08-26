#!/usr/bin/env python3
"""Models for explicit change-to-contract bindings (v0)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

BindingType = Literal["explicit_path", "symbol"]
BindingAction = Literal["required_review"]
BindingConfidence = Literal["high"]

# v0 only — structural / semantic must not appear.
V0_BINDING_TYPES = frozenset({"explicit_path", "symbol"})
V0_ACTIONS = frozenset({"required_review"})


@dataclass(frozen=True)
class SectionAppliesTo:
    paths: tuple[str, ...] = ()
    symbols: tuple[str, ...] = ()


@dataclass(frozen=True)
class BindingSection:
    id: str
    title: str = ""
    applies_to: SectionAppliesTo = SectionAppliesTo()


@dataclass(frozen=True)
class BindingContract:
    """One contract's declared governance scope for change bindings."""

    contract_id: str
    trust_level: str = "confirmed"
    repo: str | None = None
    scope_paths: tuple[str, ...] = ()
    scope_symbols: tuple[str, ...] = ()
    sections: tuple[BindingSection, ...] = ()
    source_path: str | None = None


@dataclass(frozen=True)
class Binding:
    contract_id: str
    section: str
    confidence: BindingConfidence
    binding_type: BindingType
    action: BindingAction
    evidence: dict[str, Any]
    repo: str | None = None
    section_title: str = ""

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "contract_id": self.contract_id,
            "section": self.section,
            "confidence": self.confidence,
            "binding_type": self.binding_type,
            "action": self.action,
            "evidence": dict(self.evidence),
        }
        if self.repo:
            payload["repo"] = self.repo
        if self.section_title:
            payload["section_title"] = self.section_title
        return payload


@dataclass(frozen=True)
class ChangeBindingsResult:
    """Deterministic binding resolution result (v0 explicit-only)."""

    bindings: tuple[Binding, ...]
    version: str = "v0"
    paths_changed: tuple[str, ...] = ()
    symbols_changed: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "paths_changed": list(self.paths_changed),
            "symbols_changed": list(self.symbols_changed),
            "bindings": [b.to_dict() for b in self.bindings],
        }
