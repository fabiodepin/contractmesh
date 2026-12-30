#!/usr/bin/env python3
"""Load change-binding declarations from workspace sidecars."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .models import BindingContract, BindingSection, SectionAppliesTo

_LIST_KEYS = frozenset({"paths", "symbols", "categories", "tasks", "lead_terms"})


@dataclass(frozen=True)
class BindingRegistry:
    contracts: tuple[BindingContract, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.contracts, tuple):
            object.__setattr__(self, "contracts", tuple(self.contracts))

    @classmethod
    def from_contracts(cls, contracts: Iterable[BindingContract]) -> BindingRegistry:
        ordered = tuple(
            sorted(contracts, key=lambda item: (item.contract_id, item.source_path or ""))
        )
        return cls(contracts=ordered)

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        *,
        contract_id: str | None = None,
        source_path: str | None = None,
    ) -> BindingRegistry:
        return cls.from_contracts(
            [
                binding_contract_from_dict(
                    data, contract_id=contract_id, source_path=source_path
                )
            ]
        )

    @classmethod
    def from_sidecar(cls, path: Path, *, contract_id: str | None = None) -> BindingRegistry:
        if contract_id is None:
            stem = path.stem
            if stem.endswith(".bindings"):
                contract_id = stem[: -len(".bindings")]
        return cls.from_dict(
            parse_bindings_yaml(path.read_text(encoding="utf-8")),
            contract_id=contract_id,
            source_path=path.as_posix(),
        )


def binding_contract_from_dict(
    data: dict[str, Any],
    *,
    contract_id: str | None = None,
    source_path: str | None = None,
) -> BindingContract:
    cid = str(data.get("id") or data.get("contract_id") or contract_id or "").strip()
    if not cid:
        raise ValueError("bindings sidecar requires id or contract_id")

    scope = data.get("scope") or {}
    if not isinstance(scope, dict):
        raise ValueError("scope must be a mapping")
    scope_paths = _as_str_tuple(scope.get("paths"))
    scope_symbols = _as_str_tuple(scope.get("symbols"))

    sections_raw = data.get("sections") or {}
    if not isinstance(sections_raw, dict):
        raise ValueError("sections must be a mapping keyed by section id")

    sections: list[BindingSection] = []
    for key, raw in sections_raw.items():
        section_id = str(key).strip()
        if not section_id:
            raise ValueError("section id must be non-empty")
        if not isinstance(raw, dict):
            raise ValueError(f"section {section_id!r} must be a mapping")
        applies = raw.get("applies_to") or {}
        if not isinstance(applies, dict):
            raise ValueError(f"section {section_id!r} applies_to must be a mapping")
        sections.append(
            BindingSection(
                id=section_id,
                title=str(raw.get("title") or ""),
                applies_to=SectionAppliesTo(
                    paths=_as_str_tuple(applies.get("paths")),
                    symbols=_as_str_tuple(applies.get("symbols")),
                ),
            )
        )

    # Stable section order by id (string sort keeps "11" before "4"; numeric-aware below).
    sections.sort(key=lambda s: _section_sort_key(s.id))

    repo = data.get("repo")
    return BindingContract(
        contract_id=cid,
        trust_level=str(data.get("trust_level") or "confirmed"),
        repo=str(repo) if repo else None,
        scope_paths=scope_paths,
        scope_symbols=scope_symbols,
        sections=tuple(sections),
        source_path=source_path,
    )


def _section_sort_key(section_id: str) -> tuple[int, str | int]:
    if section_id.isdigit():
        return (0, int(section_id))
    return (1, section_id)


def _as_str_tuple(value: Any) -> tuple[str, ...]:
    if value is None or value is False or value == "":
        return ()
    if isinstance(value, str):
        return (value.replace("\\", "/"),)
    if isinstance(value, list):
        return tuple(str(item).replace("\\", "/") for item in value)
    raise ValueError(f"expected string or list of strings, got {type(value).__name__}")


def parse_bindings_yaml(text: str) -> dict[str, Any]:
    """Parse change-binding sidecars (minimal YAML; no PyYAML dependency)."""
    root: dict[str, Any] = {}
    stack: list[tuple[int, Any]] = [(-1, root)]

    for line_no, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue

        indent = len(raw) - len(raw.lstrip(" "))
        content = raw.strip()

        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()

        parent = stack[-1][1]

        if content.startswith("- "):
            if not isinstance(parent, list):
                raise ValueError(f"line {line_no}: list item outside of a list")
            item_text = content[2:].strip()
            parent.append(_scalar(item_text))
            continue

        if content.endswith(":"):
            key = _strip_quotes(content[:-1].strip())
            if not isinstance(parent, dict):
                raise ValueError(f"line {line_no}: mapping key outside of a mapping")
            if key in parent:
                raise ValueError(f"line {line_no}: duplicate binding key")
            if key in _LIST_KEYS:
                parent[key] = []
                stack.append((indent, parent[key]))
            else:
                parent[key] = {}
                stack.append((indent, parent[key]))
            continue

        if ":" not in content:
            raise ValueError(f"line {line_no}: unsupported syntax: {content!r}")

        key, value = content.split(":", 1)
        key = _strip_quotes(key.strip())
        if not isinstance(parent, dict):
            raise ValueError(f"line {line_no}: key outside of mapping")
        if key in parent:
            raise ValueError(f"line {line_no}: duplicate binding key")
        parent[key] = _scalar(value.strip())

    return root


def _strip_quotes(value: str) -> str:
    if (value.startswith('"') and value.endswith('"')) or (
        value.startswith("'") and value.endswith("'")
    ):
        return value[1:-1]
    return value


def _scalar(value: str) -> Any:
    if not value:
        return ""
    if value.lower() == "true":
        return True
    if value.lower() == "false":
        return False
    # Keep section-like tokens as strings (do not coerce "4" → 4 at leaf values
    # that are not section keys — section keys are mapping keys, already strings).
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    if (value.startswith('"') and value.endswith('"')) or (
        value.startswith("'") and value.endswith("'")
    ):
        return value[1:-1]
    return value
