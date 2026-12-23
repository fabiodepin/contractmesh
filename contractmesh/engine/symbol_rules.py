"""Validate exact, document-scoped classifications and bindings from contractmesh.yml."""
from __future__ import annotations

import re
from datetime import date
from pathlib import PurePosixPath

_CATEGORIES = {
    "external", "field", "model", "literal", "translation", "design_reference",
    "label", "configuration", "header", "absence", "unclassified",
}
_COMMON = {"document", "symbol", "evidence"}
_SYMBOL = re.compile(r"[A-Za-z_]\w*(?:\.\w+)?")


def _exact_path(value: str) -> bool:
    path = PurePosixPath(value)
    return (bool(path.name) and not path.is_absolute() and ".." not in path.parts
            and str(path) == value and not any(c in value for c in "*?[]\\:"))


def _entries(section, rows, required, optional, errors, seen):
    if not isinstance(rows, list):
        errors.append(f"{section} must be a list of mappings")
        return
    for index, rule in enumerate(rows):
        where = f"{section}[{index}]"
        if not isinstance(rule, dict) or not required.issubset(rule):
            errors.append(f"{where} requires {', '.join(sorted(required))}")
            continue
        if rule.keys() - required - optional:
            errors.append(f"{where} has unknown, repeated or malformed fields")
        if any(not isinstance(v, str) or not v.strip() or not v.isprintable() for v in rule.values()):
            errors.append(f"{where} requires non-empty single-line strings")
            continue
        path = rule["document"]
        if not _exact_path(path) or not path.endswith(".md"):
            errors.append(f"{where}.document must be an exact workspace-relative Markdown path")
        if not _SYMBOL.fullmatch(rule["symbol"]):
            errors.append(f"{where}.symbol must be a single name")
        key = (path, rule["symbol"])
        if key in seen:
            errors.append(f"{where} duplicates a document and symbol pair")
        seen.add(key)
        yield where, rule


def validate_symbol_rules(rules: object, bindings: object = None) -> list[str]:
    errors = []
    seen = set()
    for where, rule in _entries("symbol_rules", rules, _COMMON | {"category"},
                                {"provider", "reviewed_by", "reviewed_on"}, errors, seen):
        if rule["category"] not in _CATEGORIES:
            errors.append(f"{where}.category must be one of {', '.join(sorted(_CATEGORIES))}")
        if rule["category"] == "external" and not rule.get("provider"):
            errors.append(f"{where} requires provider for external references")
        if ("reviewed_by" in rule) != ("reviewed_on" in rule):
            errors.append(f"{where} requires both reviewed_by and reviewed_on for a review")
        if rule.get("reviewed_by", "").strip().lower() in {"true", "false", "null", "none", "~"}:
            errors.append(f"{where}.reviewed_by requires a reviewer identifier")
        if "reviewed_on" in rule:
            value = rule["reviewed_on"]
            try:
                if date.fromisoformat(value).isoformat() != value:
                    raise ValueError
            except ValueError:
                errors.append(f"{where}.reviewed_on must be a valid YYYY-MM-DD date")
    if bindings is not None:
        for where, binding in _entries("symbol_bindings", bindings, _COMMON | {"target"},
                                       {"qualified"}, errors, seen):
            if not _exact_path(binding["target"]):
                errors.append(f"{where}.target must be an exact workspace-relative file path")
            if "qualified" in binding:
                name = binding["qualified"]
                if not _SYMBOL.fullmatch(name) or not name.endswith("." + binding["symbol"]):
                    errors.append(f"{where}.qualified must match the referenced method")
    return errors
