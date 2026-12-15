"""Validate exact, document-scoped diagnostic rules from contractmesh.yml."""
from __future__ import annotations

import re
from datetime import date
from pathlib import PurePosixPath

_CATEGORIES = {
    "external", "field", "literal", "translation", "design_reference",
    "label", "configuration", "header", "absence", "unclassified",
}
_REQUIRED = {"document", "symbol", "category", "evidence"}
_ALLOWED = _REQUIRED | {"provider", "reviewed_by", "reviewed_on"}


def validate_symbol_rules(rules: object) -> list[str]:
    if not isinstance(rules, list):
        return ["symbol_rules must be a list of mappings"]
    errors = []
    seen = set()
    for index, rule in enumerate(rules):
        where = f"symbol_rules[{index}]"
        if not isinstance(rule, dict) or not _REQUIRED.issubset(rule):
            errors.append(f"{where} requires document, symbol, category and evidence")
            continue
        if rule.keys() - _ALLOWED:
            errors.append(f"{where} has unknown, repeated or malformed fields")
        if any(not isinstance(v, str) or not v.strip() or not v.isprintable() for v in rule.values()):
            errors.append(f"{where} requires non-empty single-line strings")
            continue
        path = rule["document"]
        doc = PurePosixPath(path)
        if (doc.is_absolute() or ".." in doc.parts or str(doc) != path
                or any(c in path for c in "*?[]\\:") or doc.suffix != ".md"):
            errors.append(f"{where}.document must be an exact workspace-relative Markdown path")
        if not re.fullmatch(r"[A-Za-z_]\w*(?:\.\w+)?", rule["symbol"]):
            errors.append(f"{where}.symbol must be a single name")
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
        key = (path, rule["symbol"])
        if key in seen:
            errors.append(f"{where} duplicates a document and symbol pair")
        seen.add(key)
    return errors
