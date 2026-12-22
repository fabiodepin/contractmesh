"""Read-only review of document references, independent of anchor resolution."""
from __future__ import annotations

from collections import Counter

ORIGINS = ("explicit", "inferred")
EXPLANATION_SOURCES = ("inferred", "configured", "reviewed")
SOURCES = (*EXPLANATION_SOURCES, "structural", "unknown")
REASONS = (
    "explicit_unresolved", "ambiguous", "invalid_binding", "capacity",
    "unclassified", "possible_contradiction", "mixed_context",
)


class ReviewUnavailable(ValueError):
    """There is no complete set of per-document diagnostics in this index."""


def review_reasons(issue: dict) -> list[str]:
    """Reasons can overlap. A classification cannot discharge an explicit link."""
    reasons = []
    if issue["origin"] == "explicit":
        reasons.append("explicit_unresolved")
    reason = issue["reason"]
    if reason == "ambiguous" or issue.get("ambiguous"):
        reasons.append("ambiguous")
    if reason in ("invalid_binding", "capacity"):
        reasons.append(reason)
    if issue.get("possible_contradiction"):
        reasons.append("possible_contradiction")
    if issue["category"] == "mixed":
        reasons.append("mixed_context")
    elif issue["category"] == "unclassified":
        reasons.append("unclassified")
    elif not reasons and (reason not in ("not_found", "context_only")
                          or issue.get("classification_source") not in EXPLANATION_SOURCES
                          or not issue.get("evidence")):
        # Never count an incomplete explanation as a cleared reference.
        reasons.append("unclassified")
    return reasons


def _references(manifest: dict):
    for doc in manifest.get("documents", []):
        for issue in doc.get("symbol_diagnostics", []):
            yield doc, issue


def review_summary(manifest: dict) -> dict | None:
    """Count each reference once. A name is pending if any document needs review."""
    stats = manifest.get("build_stats", {})
    if "symbol_categories" not in stats:
        return None
    names, pending_names = set(), set()
    pending = explained = 0
    reasons, sources = Counter(), Counter()
    for doc, issue in _references(manifest):
        if (not issue.get("symbol") or not issue.get("category") or not issue.get("reason")
                or issue.get("origin") not in ORIGINS or issue.get("classification_source") not in SOURCES):
            return None
        flags = review_reasons(issue)
        key = (doc.get("repo"), issue["symbol"])
        names.add(key)
        if flags:
            pending += 1
            pending_names.add(key)
            reasons.update(flags)
        else:
            explained += 1
            sources[issue["classification_source"]] += 1
    if (pending + explained != stats.get("contract_symbols_unresolved_total")
            or len(names) != stats.get("contract_symbols_unresolved_unique")):
        return None
    return {
        "pending": pending, "explained": explained,
        "pending_unique": len(pending_names), "explained_only_unique": len(names - pending_names),
        "by_reason": {reason: reasons[reason] for reason in REASONS},
        "explained_by_source": {key: sources[key] for key in EXPLANATION_SOURCES},
    }


def symbol_diagnostics(
    manifest: dict, *, status: str = "all", reason: str | None = None,
    origin: str | None = None, source: str | None = None,
    limit: int | None = None, offset: int = 0,
) -> dict:
    """Keep totals global and apply all filters to document-level references."""
    if status not in ("all", "pending", "explained"):
        raise ValueError("status must be all, pending or explained")
    for key, value, choices in (("reason", reason, REASONS), ("origin", origin, ORIGINS),
                                ("source", source, SOURCES)):
        if value is not None and value not in choices:
            raise ValueError(f"{key} must be one of {', '.join(choices)}")
    if reason and status == "explained":
        raise ValueError("review reasons only apply to pending references")
    if offset < 0 or (limit is not None and not 1 <= limit <= 100):
        raise ValueError("offset must be nonnegative and limit must be between 1 and 100")
    summary = review_summary(manifest)
    if summary is None:
        raise ReviewUnavailable("Index has missing or incomplete symbol diagnostics")
    rows = []
    for doc, issue in _references(manifest):
        flags = review_reasons(issue)
        state = "pending" if flags else "explained"
        if status != "all" and state != status:
            continue
        if reason and reason not in flags:
            continue
        if origin and issue["origin"] != origin:
            continue
        if source and issue.get("classification_source") != source:
            continue
        rows.append({"repo": doc.get("repo"), "document": doc["path"], **issue,
                     "review_status": state, "review_reasons": flags})
    # Preserve the CLI's existing order for clients that compare successive reports.
    rows.sort(key=lambda i: (i["origin"], i["category"], i["symbol"], i["document"]))
    page = rows[offset:offset + limit if limit is not None else None]
    stats = manifest["build_stats"]
    return {
        "generated_at": manifest.get("generated_at"),
        "unique": stats["contract_symbols_unresolved_unique"],
        "occurrences": stats["contract_symbols_unresolved_total"],
        "symbol_review": summary,
        "filters": {"status": status, "reason": reason, "origin": origin, "source": source},
        "matched": len(rows), "returned": len(page), "offset": offset,
        "next_offset": offset + len(page) if offset + len(page) < len(rows) else None,
        "issues": page,
        "unused_symbol_rules": stats.get("unused_symbol_rules", []),
        "unused_symbol_bindings": stats.get("unused_symbol_bindings", []),
    }
