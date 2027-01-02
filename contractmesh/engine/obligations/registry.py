#!/usr/bin/env python3
"""Load and hold obligation definitions for a workspace."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .models import Obligation, ReferenceCheck


@dataclass(frozen=True)
class ObligationRegistry:
    obligations: tuple[Obligation, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.obligations, tuple):
            object.__setattr__(self, "obligations", tuple(self.obligations))

    @classmethod
    def from_obligations(cls, obligations: Iterable[Obligation]) -> ObligationRegistry:
        ordered = tuple(sorted(obligations, key=lambda item: item.normalized_id()))
        return cls(obligations=ordered)

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, contract_id: str | None = None) -> ObligationRegistry:
        items = data.get("obligations") if isinstance(data, dict) else None
        if not isinstance(items, list) or not items:
            raise ValueError("obligations must be a non-empty list")
        obligations: list[Obligation] = []
        for i, raw in enumerate(items):
            try:
                obligations.append(_obligation_from_dict(raw, contract_id=contract_id))
            except ValueError as exc:
                raise ValueError(f"obligations[{i}].{exc}") from exc
        return cls.from_obligations(obligations)

    @classmethod
    def from_json_file(cls, path: Path, *, contract_id: str | None = None) -> ObligationRegistry:
        data = json.loads(path.read_text(encoding="utf-8"))
        if contract_id is None:
            contract_id = data.get("contract_id")
        return cls.from_dict(data, contract_id=contract_id)

    @classmethod
    def from_sidecar(cls, path: Path, *, contract_id: str | None = None) -> ObligationRegistry:
        """Parse a minimal YAML obligations sidecar (no PyYAML dependency)."""
        if contract_id is None:
            stem = path.stem
            if stem.endswith(".obligations"):
                contract_id = stem[: -len(".obligations")]
        return cls.from_dict(_parse_obligations_yaml(path.read_text(encoding="utf-8")), contract_id=contract_id)

    @classmethod
    def fe_ui_shell_v0(cls) -> ObligationRegistry:
        return cls.from_obligations([fe_ui_shell_use_shared_shell_v0()])


def fe_ui_shell_use_shared_shell_v0() -> Obligation:
    return Obligation(
        id="FE-UI-SHELL-001.use-shared-shell",
        revision=1,
        contract_id="FE-UI-SHELL-001",
        applies_when_paths=("src/pages/**",),
        check=ReferenceCheck(requires=("src/components/AppShell.tsx",)),
        severity="warn",
        evidence_mode="structural",
        summary="New pages must use the shared AppShell component.",
    )


def _obligation_from_dict(raw: dict[str, Any], *, contract_id: str | None) -> Obligation:
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not raw["id"].strip():
        raise ValueError("id must be a non-empty string")
    oid = raw["id"].strip()
    if contract_id and "." not in oid:
        oid = f"{contract_id}.{oid}"
    revision = raw.get("revision", 1)
    if isinstance(revision, str) and revision.isdecimal():
        revision = int(revision)
    applies = raw.get("applies_when")
    if not isinstance(applies, dict) or set(applies) != {"paths"}:
        raise ValueError("applies_when.paths is the only supported scope and is required")
    check = ReferenceCheck.from_dict(raw.get("check", {}))
    if set(raw) - {"id", "revision", "contract_id", "summary", "applies_when", "check", "severity", "evidence_mode"}:
        raise ValueError("unexpected field in obligation")
    return Obligation(
        id=oid,
        revision=revision,
        contract_id=contract_id or raw.get("contract_id"),
        applies_when_paths=applies["paths"],
        check=check,
        severity=raw.get("severity", "warn"),
        evidence_mode=raw.get("evidence_mode", "structural"),
        summary=str(raw.get("summary", "")),
    )


def _parse_obligations_yaml(text: str) -> dict[str, Any]:
    """Parse the documented block-list format. Reject ambiguous mappings."""
    root: dict[str, Any] = {}
    stack: list[tuple[int, Any]] = [(-1, root)]
    for line_no, raw in enumerate(text.splitlines(), start=1):
        content = raw.strip()
        if not content or content.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if content.startswith("- "):
            if not isinstance(parent, list):
                raise ValueError(f"line {line_no}: list item outside of a list")
            content = content[2:].strip()
            if parent is not root.get("obligations"):
                parent.append(_scalar(content))
                continue
            item: dict[str, Any] = {}
            parent.append(item)
            stack.append((indent, item))
            parent = item
            indent += 2

        key, sep, value = content.partition(":")
        key = key.strip()
        if not sep or not key or not isinstance(parent, dict):
            raise ValueError(f"line {line_no}: expected a mapping key")
        if key in parent:
            raise ValueError(f"line {line_no}: duplicate {key} key")
        value = value.strip()
        if value and not value.startswith("#"):
            parent[key] = _scalar(value)
        else:
            parent[key] = [] if key in {"obligations", "paths", "requires"} else {}
            stack.append((indent, parent[key]))
    if set(root) - {"obligations", "contract_id"}:
        raise ValueError("expected only obligations at the top level")
    return root


def _scalar(value: str) -> Any:
    if value.startswith(('"', "'")):
        # A quoted # belongs to the scalar, not the trailing YAML comment.
        quoted = re.fullmatch(r"""(["'])(.*)\1(?:\s+#.*)?""", value)
        if not quoted:
            raise ValueError("invalid quoted scalar")
        return quoted[2]
    value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
    if value.startswith("#") or value.lower() in ("null", "~"):
        return None
    if value.lower() in ("true", "false"):
        return value.lower() == "true"
    if value.isdecimal():
        return int(value)
    return value
