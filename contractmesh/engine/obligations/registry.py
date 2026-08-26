#!/usr/bin/env python3
"""Load and hold obligation definitions for a workspace."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .models import Obligation, ReferenceCheck

_LIST_ITEM_RE = re.compile(r"^\s*-\s+(.+)$")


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
        items = data.get("obligations") or []
        obligations: list[Obligation] = []
        for raw in items:
            obligations.append(_obligation_from_dict(raw, contract_id=contract_id))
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
    oid = str(raw["id"])
    if contract_id and "." not in oid:
        oid = f"{contract_id}.{oid}"
    applies = raw.get("applies_when") or {}
    paths = applies.get("paths") or []
    if isinstance(paths, str):
        paths = [paths]
    check_raw = raw.get("check") or {}
    check_type = check_raw.get("type", "reference")
    if check_type != "reference":
        raise ValueError(f"unsupported check type in v0: {check_type!r}")
    return Obligation(
        id=oid,
        revision=int(raw.get("revision", 1)),
        contract_id=contract_id or raw.get("contract_id"),
        applies_when_paths=tuple(str(p).replace("\\", "/") for p in paths),
        check=ReferenceCheck.from_dict(check_raw),
        severity=str(raw.get("severity", "warn")),  # type: ignore[arg-type]
        evidence_mode=str(raw.get("evidence_mode", "structural")),  # type: ignore[arg-type]
        summary=str(raw.get("summary", "")),
    )


def _parse_obligations_yaml(text: str) -> dict[str, Any]:
    """Parse obligation sidecars using indentation-scoped key paths."""
    root: dict[str, Any] = {}
    stack: list[tuple[int, Any]] = [(-1, root)]
    current_list_item: dict[str, Any] | None = None

    for line_no, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue

        indent = len(raw) - len(raw.lstrip(" "))
        content = raw.strip()

        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
            if isinstance(stack[-1][1], dict):
                current_list_item = None

        parent = stack[-1][1]

        if content.startswith("- "):
            if not isinstance(parent, list):
                raise ValueError(f"line {line_no}: list item outside of a list")
            item_text = content[2:].strip()
            if ":" in item_text and not item_text.endswith(":"):
                key, value = item_text.split(":", 1)
                current_list_item = {key.strip(): _scalar(value.strip())}
                parent.append(current_list_item)
                stack.append((indent, current_list_item))
            else:
                current_list_item = {}
                parent.append(current_list_item)
                stack.append((indent, current_list_item))
                if item_text.endswith(":"):
                    key = item_text[:-1].strip()
                    current_list_item[key] = {}
                    stack.append((indent + 2, current_list_item[key]))
                else:
                    parent[-1] = _scalar(item_text)
            continue

        if content.endswith(":"):
            key = content[:-1].strip()
            if isinstance(parent, dict):
                if key in {"obligations", "paths", "requires"}:
                    parent[key] = []
                    stack.append((indent, parent[key]))
                else:
                    parent[key] = {}
                    stack.append((indent, parent[key]))
            continue

        if ":" not in content:
            raise ValueError(f"line {line_no}: unsupported syntax: {content!r}")

        key, value = content.split(":", 1)
        key = key.strip()
        value = _scalar(value.strip())
        if isinstance(parent, dict):
            parent[key] = value
        else:
            raise ValueError(f"line {line_no}: key outside of mapping")

    return root


def _scalar(value: str) -> Any:
    if not value:
        return ""
    if value.lower() == "true":
        return True
    if value.lower() == "false":
        return False
    if value.isdigit():
        return int(value)
    if (value.startswith('"') and value.endswith('"')) or (
        value.startswith("'") and value.endswith("'")
    ):
        return value[1:-1]
    return value
