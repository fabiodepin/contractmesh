#!/usr/bin/env python3
"""Cross-link CROSSLINK_SOURCE_KINDS docs to code_anchor entries in the search index."""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from .symbol_resolution import Candidate
from .symbol_context import (
    MENTION_PREFIX_LIMIT, MENTION_SUFFIX_LIMIT, context_issue, context_only, display_mentions,
    has_host_route, mention_category,
)

CROSSLINK_SOURCE_KINDS = frozenset({"contract", "architecture", "integrations", "adr"})

RELATED_ANCHORS_SEARCH_LIMIT = 12

# Prefer behavioral entrypoints over data-model types in retrieval surfaces.
ANCHOR_TYPE_PRIORITY: dict[str, int] = {
    "controller": 100,
    "ts_page": 96,
    "service": 92,
    "service_impl": 90,
    "filter": 84,
    "ts_store": 82,
    "client": 78,
    "support": 72,
    "multitenancy": 58,
    "java_type": 40,
    "config": 36,
    "entity": 20,
    "yaml_block": 18,
}

EXCLUDED_SYMBOL_SUFFIXES = ("Payload", "Dto", "DTO")
TOKEN_STOPWORDS = frozenset(
    {
        "GET",
        "POST",
        "PUT",
        "DELETE",
        "PATCH",
        "HEAD",
        "JSON",
        "URL",
        "HTTP",
        "HTTPS",
        "API",
        "JWT",
        "SQL",
        "Authorization",
        "Bearer",
    }
)

GO_METHOD = r"[A-Za-z_]\w*\.[A-Z]\w*"
GO_METHOD_RE = re.compile(GO_METHOD)
# A lower-case receiver in prose often denotes a variable field (e.g. cmd.Env).
BACKTICK_METHOD_RE = re.compile(r"`([A-Z]\w*\.[A-Z]\w*)`")
BACKTICK_SYMBOL_RE = re.compile(r"`([A-Z][A-Za-z0-9]{2,})`")
PROSE_SYMBOL_RE = re.compile(
    r"\b([A-Z][a-zA-Z0-9]*(?:ServiceImpl|Service|Controller|Client|Filter|Config|Configuration|Utils|Resolver|Limiter|Guard))\b"
)
PASCAL_RE = re.compile(r"^[A-Z][a-zA-Z0-9]+$")


@dataclass
class CrosslinkStats:
    contracts_with_code_anchors: int = 0
    anchors_with_related_doc_ids: int = 0
    contract_symbols_unresolved_total: int = 0
    contract_symbols_unresolved_unique: int = 0
    # "repo:Symbol" keys that failed same-repo and any-repo lookup
    unresolved_symbols: list[str] = field(default_factory=list)
    explicit_unresolved: list[str] = field(default_factory=list)
    inferred_unresolved: list[str] = field(default_factory=list)
    ambiguous: list[str] = field(default_factory=list)
    test_links: int = 0


def should_link_symbol(name: str, *, from_prose: bool = False) -> bool:
    if GO_METHOD_RE.fullmatch(name):
        return not name.split(".")[1].isupper()
    if not PASCAL_RE.match(name) or len(name) < 3:
        return False
    # Skip ALL_CAPS tokens (enums/HTTP verbs already covered, plus ACTIVE/BLOCKED/…)
    if name.isupper():
        return False
    if name in TOKEN_STOPWORDS:
        return False
    if any(name.endswith(suffix) for suffix in EXCLUDED_SYMBOL_SUFFIXES):
        return False
    if from_prose:
        return bool(PROSE_SYMBOL_RE.fullmatch(name))
    return True


def _mentions(text: str) -> Iterator[tuple[str, int, int]]:
    """Preserve extraction priority. Quoted services also match the prose pattern."""
    seen = set()
    for pattern in (BACKTICK_SYMBOL_RE, BACKTICK_METHOD_RE, PROSE_SYMBOL_RE):
        for match in pattern.finditer(text):
            name = match[1]
            key = (name, match.start(1))
            if key not in seen and should_link_symbol(name, from_prose=pattern is PROSE_SYMBOL_RE):
                seen.add(key)
                yield name, match.start(), match.end()


def extract_symbols_from_text(text: str) -> list[str]:
    """Symbols in document order; backticks first, then prose (deduped)."""
    return list(dict.fromkeys(name for name, _, _, _ in iter_document_mentions(text)))


def iter_document_mentions(text: str) -> Iterator[tuple[str, int, int, dict]]:
    starts = [0] + [match.end() for match in re.finditer("\n", text)]
    host_route = has_host_route(text)
    display = display_mentions(text)
    scope_offsets = set()
    mentions = []
    for name, start, end in _mentions(text):
        line = bisect_right(starts, start)
        prefix = text[max(0, start - MENTION_PREFIX_LIMIT):start]
        suffix = text[end:end + MENTION_SUFFIX_LIMIT]
        details = {}
        category = mention_category(name, prefix, suffix, host_route=host_route, details=details)
        if category == "reference":
            category = display.get(start, category)
        # The excluded filename precedes the subject and can look like a service.
        if excluded := details.get("excluded_file"):
            offset = prefix.rfind(excluded)
            if offset >= 0:
                first = start - len(prefix) + offset
                scope_offsets.update(range(first, first + len(excluded)))
        if scope := details.get("source_path") or details.get("go_package"):
            # A qualifying path or package can itself look like a symbol.
            # Exclude only that occurrence, never a later reference.
            offset = suffix.find(scope)
            if offset >= 0:
                first = offset - 1 if offset and suffix[offset - 1] == "`" else offset
                scope_offsets.update(range(end + first, end + offset + len(scope)))
        mentions.append((name, start, end, {
            "line": line, "column": start - starts[line - 1] + 1,
            "category": category, **details,
        }))
    for item in mentions:
        if item[1] not in scope_offsets:
            yield item


def _document_mentions(text: str) -> dict[str, list[dict]]:
    result = {}
    for name, _, _, mention in iter_document_mentions(text):
        result.setdefault(name, []).append(mention)
    return result


def build_anchor_registry(
    manifest_docs: list[dict],
) -> tuple[dict[tuple[str, str], list[str]], dict[str, dict]]:
    """Case-sensitive (repo, symbol) -> [anchor doc_id, ...]; doc_id -> manifest row."""
    by_repo_symbol: dict[tuple[str, str], list[str]] = {}
    by_id: dict[str, dict] = {}
    for doc in manifest_docs:
        by_id[doc["id"]] = doc
        # A document-specific selection cannot become a global alias.
        if doc.get("kind") != "code_anchor" or doc.get("resolution_only"):
            continue
        sym = doc.get("symbol")
        repo = doc.get("repo")
        if not sym or not repo:
            continue
        for name in (sym, *doc.get("symbol_aliases", [])):
            key = (repo, name)
            if doc["id"] not in by_repo_symbol.setdefault(key, []):
                by_repo_symbol[key].append(doc["id"])
    return by_repo_symbol, by_id


def resolve_anchor_ids(
    repo: str,
    sym: str,
    by_repo_symbol: dict[tuple[str, str], list[str]],
) -> list[str]:
    """Exact case-sensitive lookup; Service -> ServiceImpl fallback when missing."""
    ids = list(by_repo_symbol.get((repo, sym), []))
    if ids:
        return ids
    if sym.endswith("Service") and not sym.endswith("Impl"):
        return list(by_repo_symbol.get((repo, f"{sym}Impl"), []))
    return []


def resolve_anchor_ids_any_repo(
    sym: str,
    by_repo_symbol: dict[tuple[str, str], list[str]],
) -> list[str]:
    ids: list[str] = []
    for (_repo, candidate), anchor_ids in by_repo_symbol.items():
        if candidate == sym or (
            sym.endswith("Service")
            and not sym.endswith("Impl")
            and candidate == f"{sym}Impl"
        ):
            ids.extend(anchor_ids)
    return ids


def normalize_anchor_symbol(value: str) -> str:
    """Allow ADR front matter to reference Symbol.method while anchors use Symbol."""
    value = value.strip()
    if GO_METHOD_RE.fullmatch(value) and should_link_symbol(value):
        return value
    return value.split(".", 1)[0]


def preferred_symbols_from_doc(doc: dict) -> list[str]:
    """Front-matter related_anchors are explicit intent and should rank first."""
    preferred: list[str] = []
    seen: set[str] = set()
    for raw in doc.get("related_anchors") or []:
        sym = normalize_anchor_symbol(str(raw))
        if not sym or sym in seen:
            continue
        if not should_link_symbol(sym):
            continue
        seen.add(sym)
        preferred.append(sym)
    return preferred


def anchor_type_priority(anchor_type: str | None) -> int:
    if not anchor_type:
        return 10
    return ANCHOR_TYPE_PRIORITY.get(str(anchor_type), 10)


def rank_code_anchor_ids(
    anchor_ids: list[str],
    by_id: dict[str, dict],
    *,
    preferred_symbols: list[str] | None = None,
) -> list[str]:
    """Rank anchors: explicit related_anchors order, then behavioral types."""
    preferred = preferred_symbols or []
    preferred_rank = {sym: len(preferred) - idx for idx, sym in enumerate(preferred)}

    def sort_key(aid: str) -> tuple[int, int, str]:
        anchor = by_id.get(aid) or {}
        symbol = str(anchor.get("symbol") or "")
        return (
            preferred_rank.get(symbol, 0),
            anchor_type_priority(anchor.get("anchor_type")),
            symbol,
        )

    # Stable unique preserve-then-rank
    seen: set[str] = set()
    unique: list[str] = []
    for aid in anchor_ids:
        if not aid or aid in seen:
            continue
        seen.add(aid)
        unique.append(aid)
    return sorted(unique, key=sort_key, reverse=True)


def document_symbols(workspace: Path, docs: list[dict], *,
                     reference_lines: dict[tuple[str, str], list[str]] | None = None,
                     ) -> dict[str, dict[str, str]]:
    """Ordered symbol -> origin per document. Explicit intent wins within a document."""
    result = {}
    for doc in docs:
        if doc.get("kind") not in CROSSLINK_SOURCE_KINDS:
            continue
        path = workspace / doc.get("path", "")
        if not path.is_file():
            continue
        symbols = dict.fromkeys(preferred_symbols_from_doc(doc), "explicit")
        contexts = {}
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = text.split("\n") if reference_lines is not None else []
        for symbol, mentions in _document_mentions(text).items():
            symbols.setdefault(symbol, "inferred")
            if reference_lines is not None:
                # Keep the evidence in memory only. Labels and negations cannot select a target.
                reference_lines[doc["id"], symbol] = [
                    lines[m["line"] - 1] for m in mentions if m["category"] == "reference"
                ]
            if any(m["category"] != "reference" for m in mentions):
                contexts[symbol] = sorted(mentions, key=lambda m: (m["line"], m["column"]))
        doc.pop("symbol_mentions", None)
        if contexts:
            doc["symbol_mentions"] = contexts
        result[doc["id"]] = symbols
    return result


def apply_contract_crosslinks(
    workspace: Path,
    manifest_docs: list[dict],
    *,
    references: dict[str, dict[str, str]] | None = None,
    pending: dict[tuple[str, str], dict] | None = None,
    repo_paths: dict[str, str] | None = None,
) -> CrosslinkStats:
    """
    Set code_anchors on source docs and related_doc_ids on code_anchor rows.
    Mutates manifest_docs in place.
    """
    stats = CrosslinkStats()
    if references is None:
        references = document_symbols(workspace, manifest_docs)
    pending = pending or {}
    unresolved_unique: set[str] = set()
    explicit: set[str] = set()
    ambiguous: set[str] = set()

    by_repo_symbol, by_id = build_anchor_registry(manifest_docs)

    tests: dict[str, list[dict]] = {}
    for doc in manifest_docs:
        if doc.get("kind") in {"test_anchor", "code_anchor"}:
            doc["related_doc_ids"] = []
        if doc.get("kind") == "test_anchor" and doc.get("symbol"):
            tests.setdefault(doc["symbol"], []).append(doc)

    for doc in manifest_docs:
        if doc.get("kind") not in CROSSLINK_SOURCE_KINDS:
            continue
        symbols = references.get(doc["id"], {})
        preferred = [sym for sym, origin in symbols.items() if origin == "explicit"]
        doc["symbol_diagnostics"] = []
        doc["test_anchors"] = []
        doc["code_anchors"] = []
        repo = doc.get("repo", "")
        contract_id = doc["id"]
        anchor_ids: list[str] = []
        seen_anchors: set[str] = set()

        for sym in symbols:
            # Prefer same-repo anchors. Fall back across repos so monorepo / workspace-level
            # docs (repo name = workspace) can still link symbols that live in child repos.
            resolved = resolve_anchor_ids(repo, sym, by_repo_symbol)
            if not resolved:
                resolved = resolve_anchor_ids_any_repo(sym, by_repo_symbol)
            issue = pending.get((contract_id, sym))
            decision = doc.get("symbol_resolutions", {}).get(sym)
            if decision:
                resolved = [decision["anchor_id"]]
            elif not issue and (category := context_only(doc, sym, symbols[sym])):
                matches = [Candidate.from_anchor(by_id[aid]) for aid in resolved]
                root = (repo_paths or {}).get(repo, ".")
                issue = context_issue(doc, sym, category, matches, repo_root=root)
            # Test evidence is separate from implementation. Never pick between homonyms.
            if not resolved and not issue and sym in tests:
                matches = [t for t in tests[sym] if t["repo"] == repo] or tests[sym]
                if len(matches) == 1:
                    test = matches[0]
                    doc["test_anchors"].append(test["id"])
                    test["related_doc_ids"].append(contract_id)
                    stats.test_links += 1
                    continue
                issue = {"reason": "ambiguous", "candidate_kind": "test_anchor",
                         "candidates": sorted(t["path"] for t in matches)}
            # A known declaration remains navigable while its property awaits review.
            if resolved and (not issue or issue["reason"] == "unverified_claim"):
                for aid in resolved:
                    if aid not in seen_anchors:
                        seen_anchors.add(aid)
                        anchor_ids.append(aid)
            if issue or not resolved:
                stats.contract_symbols_unresolved_total += 1
                key = f"{repo}:{sym}"
                unresolved_unique.add(key)
                if symbols[sym] == "explicit":
                    explicit.add(key)
                if issue and (issue["reason"] == "ambiguous" or issue.get("ambiguous")):
                    ambiguous.add(key)
                doc["symbol_diagnostics"].append({
                    "symbol": sym, "origin": symbols[sym],
                    **(issue or {"reason": "not_found"}),
                })

        if anchor_ids:
            doc["code_anchors"] = rank_code_anchor_ids(
                anchor_ids, by_id, preferred_symbols=preferred
            )
            stats.contracts_with_code_anchors += 1
            for aid in doc["code_anchors"]:
                anchor = by_id.get(aid)
                if not anchor:
                    continue
                related = anchor.setdefault("related_doc_ids", [])
                if contract_id not in related:
                    related.append(contract_id)

    stats.unresolved_symbols = sorted(unresolved_unique)
    stats.explicit_unresolved = sorted(explicit)
    stats.inferred_unresolved = sorted(unresolved_unique - explicit)
    stats.ambiguous = sorted(ambiguous)
    stats.contract_symbols_unresolved_unique = len(unresolved_unique)
    stats.anchors_with_related_doc_ids = sum(
        1 for d in manifest_docs if d.get("kind") == "code_anchor" and d.get("related_doc_ids")
    )
    return stats


def build_related_anchors_for_hit(
    doc: dict,
    by_id: dict[str, dict],
    *,
    limit: int = RELATED_ANCHORS_SEARCH_LIMIT,
) -> tuple[int, list[dict]]:
    """Ranked related anchors for search/fetch hits; full count from manifest."""
    anchor_ids = doc.get("code_anchors") or []
    total = len(anchor_ids)
    preferred = preferred_symbols_from_doc(doc)
    ranked_ids = rank_code_anchor_ids(anchor_ids, by_id, preferred_symbols=preferred)
    items: list[dict] = []
    for aid in ranked_ids[:limit]:
        anchor = by_id.get(aid)
        if not anchor:
            continue
        item: dict = {
            "doc_id": aid,
            "path": anchor.get("path", ""),
            "symbol": anchor.get("symbol"),
            "anchor_type": anchor.get("anchor_type"),
            "top_chunk_ids": [f"{aid}#0"],
        }
        if anchor.get("line_start") is not None:
            item["line_start"] = anchor["line_start"]
        if anchor.get("line_end") is not None:
            item["line_end"] = anchor["line_end"]
        items.append(item)
    return total, items
