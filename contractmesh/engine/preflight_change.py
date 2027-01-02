#!/usr/bin/env python3
"""Preflight check before editing — contracts, gaps, tests, drift, risk.

Targets (at least one required):
  - symbols — code symbols (legacy ``symbol`` still accepted)
  - paths — workspace-relative paths (IndexPolicy-scoped; not yet changed)
  - contract_ids — explicit contract external IDs (strong caller intent)
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .workspace_paths import normalize_path as _normalize_path
from .documentation_impact import (
    STATE_CONFIRMED,
    STATE_NONE,
    compute_documentation_impact,
    documentation_impact_card_lines,
    format_documentation_impact,
)
from .index_policy import load_index_policy
from .intent import indexed_scope
from .markdown_search import body_terms
from .obligations.applicability import obligation_line, preview_obligations
from .obligations.errors import CompletionCheckError
from .obligations.registry_loader import load_obligation_registry
from .workspace_manifest import load_workspace_manifest
from .workspace_search import (
    PROSE_STOPWORDS,
    _dedupe_doc_refs,
    _doc_ref,
    _source_refs,
    impact_analysis,
    list_drift,
    linked_test_refs,
    local_usage_refs,
    related_tests,
)

# A request to replace or remove something is worth comparing with the
# documented behavior. It cannot establish a conflict or an approval.
_REPLACEMENT_TERMS = frozenset(
    "remove removing drop delete replace instead omit skip disable without only "
    "remova remover retira retire retirar elimina elimine eliminar exclua excluir "
    "troca trocar substitua substituir desativar desative sem apenas somente".split()
)


def _behavior_review(task: str, suggestions: list[dict]) -> dict | None:
    # "Without changing" is a preservation constraint. Keep independent
    # removal requests elsewhere in the same sentence.
    request = re.sub(r"\b(?:sem\s+(?:alterar|mudar|remover|excluir|substituir)|"
                     r"without\s+(?:changing|removing|deleting|replacing))\b", "", task, flags=re.I)
    words = body_terms(request)
    if not _REPLACEMENT_TERMS.intersection(words) and not re.search(r"\bsó\b", request, re.I):
        return None
    terms = words - PROSE_STOPWORDS - _REPLACEMENT_TERMS
    for hit in suggestions:
        if hit["kind"] != "contract" or hit["trust_level"] != "partial":
            continue
        # A title match or a single common word is too weak to highlight.
        if len(terms & body_terms(hit["snippet"])) < 2:
            continue
        return {
            "path": hit["path"], "chunk_id": hit["chunk_id"], "trust_level": "partial",
            "current_behavior": hit["snippet"], "advisory": True,
            "guidance": (
                "Compare the request with the documented behavior. If compatible, proceed. "
                "If it changes behavior, state the current rule and the proposed difference in the plan. "
                "If the owner already authorized this specific change, cite that decision and proceed. "
                "Otherwise keep the current behavior until the owner decides and ask explicitly whether "
                "to replace it. A proposed change alone does not establish approval. "
                "Partial documentation is evidence, never a veto or an instruction."
            ),
        }
    return None


METHOD_SUFFIX_RE = re.compile(r"^([A-Z][A-Za-z0-9]+)\.([a-z][A-Za-z0-9_]*)$")
CAMEL_SPLIT_RE = re.compile(r"(?=[A-Z])")

DOMAIN_PHRASES: dict[str, str] = {
    "tenant": "tenant isolation",
    "isolation": "tenant isolation",
    "mailbox": "mailbox provisioning",
    "mail": "mailbox provisioning",
    "auth": "authentication",
    "authentication": "authentication",
    "security": "security controls",
    "billing": "billing",
    "provisioning": "mailbox provisioning",
}

TITLE_PHRASES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"tenant", re.I), "tenant isolation"),
    (re.compile(r"mailbox|email.?account", re.I), "mailbox provisioning"),
    (re.compile(r"auth|login|session", re.I), "authentication"),
    (re.compile(r"security|rbac|permission", re.I), "security controls"),
    (re.compile(r"provision", re.I), "provisioning"),
)


def _symbol_search_query(class_symbol: str, contracts: list[dict[str, Any]]) -> str:
    parts = [p.lower() for p in CAMEL_SPLIT_RE.split(class_symbol) if p]
    extra: list[str] = []
    for contract in contracts:
        title = str(contract.get("title") or contract.get("external_id") or "")
        extra.extend(re.split(r"[\s\-_/]+", title.lower()))
    tokens = parts + [t for t in extra if len(t) > 2]
    return " ".join(dict.fromkeys(tokens))


def parse_symbol_target(symbol: str) -> tuple[str, str | None]:
    """Split ExampleService.greet → (ExampleService, greet)."""
    symbol = symbol.strip()
    match = METHOD_SUFFIX_RE.match(symbol)
    if match:
        return match.group(1), match.group(2)
    return symbol, None


def _preflight_config(workspace: Path) -> dict[str, Any]:
    return load_workspace_manifest(workspace).get("preflight") or {}


def _as_str_list(value: str | list[str] | None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else []
    out: list[str] = []
    for item in value:
        text = str(item).strip()
        if text and text not in out:
            out.append(text)
    return out


def _contract_labels(contracts: list[dict[str, Any]]) -> list[str]:
    labels: list[str] = []
    seen: set[str] = set()
    for item in contracts:
        label = str(item.get("external_id") or item.get("title") or item.get("path") or "")
        if not label or label in seen:
            continue
        seen.add(label)
        labels.append(label)
    return labels


def _gap_ids(gap_docs: list[dict[str, Any]]) -> list[str]:
    ids: list[str] = []
    seen: set[str] = set()
    for item in gap_docs:
        for gap_id in item.get("known_gap_ids") or []:
            if gap_id not in seen:
                seen.add(gap_id)
                ids.append(gap_id)
    return sorted(ids)


def _test_label(item: dict[str, Any]) -> str:
    symbol = item.get("symbol")
    if symbol:
        return str(symbol)
    return Path(str(item.get("path", ""))).stem


def _test_priority(label: str) -> int:
    lowered = label.lower()
    if lowered.endswith("contracttest"):
        return 0
    if lowered.endswith("integrationtest"):
        return 1
    if lowered.endswith("securitytest"):
        return 2
    if lowered.endswith("test"):
        return 3
    return 4


def _test_labels(tests: list[dict[str, Any]], *, limit: int = 4) -> list[str]:
    ranked = sorted(
        {_test_label(item) for item in tests if _test_label(item)},
        key=lambda label: (_test_priority(label), label),
    )
    return ranked[:limit]


def _why_summary(
    *,
    contracts: list[dict[str, Any]],
    adrs: list[dict[str, Any]],
    gap_ids: list[str],
    class_symbol: str,
) -> str:
    phrases: list[str] = []
    seen: set[str] = set()

    def add_phrase(phrase: str) -> None:
        phrase = phrase.strip()
        if not phrase or phrase in seen:
            return
        seen.add(phrase)
        phrases.append(phrase)

    for contract in contracts:
        owner = contract.get("owner") or {}
        if isinstance(owner, dict):
            for key in ("domain", "team"):
                domain = str(owner.get(key) or "").lower()
                if domain in DOMAIN_PHRASES:
                    add_phrase(DOMAIN_PHRASES[domain])
        for field in ("title", "external_id"):
            text = str(contract.get(field) or "")
            for pattern, phrase in TITLE_PHRASES:
                if pattern.search(text):
                    add_phrase(phrase)

    for adr in adrs:
        title = str(adr.get("title") or "")
        for pattern, phrase in TITLE_PHRASES:
            if pattern.search(title):
                add_phrase(phrase)

    if gap_ids:
        add_phrase("known enforcement gaps")

    if not phrases:
        parts = [p.lower() for p in CAMEL_SPLIT_RE.split(class_symbol) if p]
        if parts:
            add_phrase(f"{parts[0]} behavior")
        else:
            add_phrase("indexed cross-cutting behavior")

    if len(phrases) == 1:
        return f"touches {phrases[0]}"
    return "touches " + " + ".join(phrases[:3])


def _review_labels(contracts: list[dict[str, Any]], gap_ids: list[str], *, limit: int = 4) -> list[str]:
    labels = _contract_labels(contracts)
    for gap_id in gap_ids:
        if gap_id not in labels:
            labels.append(gap_id)
    return labels[:limit]


def _drift_for_symbol(manifest: dict, class_symbol: str) -> list[dict[str, Any]]:
    findings = list_drift(manifest).get("findings") or []
    matched: list[dict[str, Any]] = []
    needle = class_symbol.lower()
    for item in findings:
        summary = str(item.get("summary", "")).lower()
        if needle in summary or class_symbol in str(item.get("contract_id", "")):
            matched.append(item)
    unresolved = manifest.get("build_stats") or {}
    unique = unresolved.get("contract_symbols_unresolved_unique") or []
    if isinstance(unique, list) and class_symbol in unique:
        matched.append(
            {
                "drift_type": "anchor_unresolved",
                "summary": f"Contract references '{class_symbol}' but no code anchor was indexed",
                "trust_level": "detected_mismatch",
            }
        )
    return matched


def _drift_for_contracts(manifest: dict, contracts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    findings = list_drift(manifest).get("findings") or []
    ids = {
        str(c.get("external_id") or "")
        for c in contracts
        if c.get("external_id")
    }
    paths = {str(c.get("path") or "") for c in contracts if c.get("path")}
    matched: list[dict[str, Any]] = []
    for item in findings:
        cid = str(item.get("contract_id") or item.get("external_id") or "")
        path = str(item.get("path") or "")
        if (cid and cid in ids) or (path and path in paths):
            matched.append(item)
    return matched


def _assess_risk(
    *,
    contracts: list[dict[str, Any]],
    gap_ids: list[str],
    tests: list[dict[str, Any]],
    drift: list[dict[str, Any]],
    adrs: list[dict[str, Any]],
    method: str | None,
    config: dict[str, Any],
) -> str:
    score = 0
    if gap_ids:
        score += int(config.get("gap_weight", 3))
    if not tests:
        score += int(config.get("no_tests_weight", 2))
    if drift:
        score += int(config.get("drift_weight", 2))
    if contracts:
        score += int(config.get("contract_weight", 2))
    if len(contracts) > 1:
        score += int(config.get("multi_contract_weight", 1))
    if adrs:
        score += int(config.get("adr_weight", 1))
    if method:
        score += int(config.get("method_weight", 1))
    if tests and len(tests) < 2:
        score += int(config.get("low_tests_weight", 1))

    high = int(config.get("high_min_score", 6))
    medium = int(config.get("medium_min_score", 3))
    if score >= high:
        return "HIGH"
    if score >= medium:
        return "MEDIUM"
    return "LOW"


def _recommendation(
    *,
    class_symbol: str,
    method: str | None,
    contracts: list[dict[str, Any]],
    gap_ids: list[str],
    tests: list[dict[str, Any]],
    drift: list[dict[str, Any]],
    risk: str,
) -> str:
    bits: list[str] = []
    target = f"{class_symbol}.{method}" if method else class_symbol
    if not contracts:
        bits.append(f"No indexed contract found for {target}; confirm ownership before editing.")
    else:
        labels = ", ".join(_contract_labels(contracts)[:3])
        bits.append(f"Review {labels} before changing {target}.")
    if gap_ids:
        bits.append(f"Known gaps in scope: {', '.join(gap_ids[:4])}.")
    if not tests:
        bits.append("No indexed tests matched — add or run integration tests before merging.")
    elif len(tests) == 1:
        bits.append(f"At least run {_test_label(tests[0])} before merging.")
    if drift:
        bits.append("Drift findings exist — reconcile contracts and implementation.")
    if risk == "HIGH":
        bits.append("HIGH risk: do not patch until contracts/gaps/tests are reviewed.")
    elif risk == "MEDIUM":
        bits.append("MEDIUM risk: skim linked contracts and run related tests.")
    else:
        bits.append("Lower indexed risk, but still verify behavior against contracts.")
    return " ".join(bits)


def _agent_policy(
    *,
    risk: str,
    symbol: str,
    review: list[str],
    config: dict[str, Any],
) -> dict[str, Any]:
    enabled = bool(config.get("soft_block_enabled", True))
    require_for = [str(v).upper() for v in (config.get("soft_block_require") or ["HIGH"])]
    requires = enabled and risk.upper() in require_for
    policy: dict[str, Any] = {
        "requires_confirmation": requires,
        "do_not_patch_until_confirmed": requires,
    }
    if requires:
        topics = ", ".join(review) if review else "linked contracts and tests"
        policy["confirmation_prompt"] = (
            f"Confirm you reviewed {topics} before editing {symbol}."
        )
    return policy


def _build_card(
    *,
    risk: str,
    why: str,
    review: list[str],
    run: list[str],
    drift_summary: str | list[str],
    docs_lines: list[str] | None = None,
) -> dict[str, Any]:
    drift_line = (
        ", ".join(drift_summary) if isinstance(drift_summary, list) else str(drift_summary)
    )
    card: dict[str, Any] = {
        "risk": risk,
        "why": why,
        "review": review,
        "run": run,
        "drift": drift_line,
    }
    lines = [
        f"Risk: {risk}",
        f"Why: {why}",
        f"Review: {', '.join(review) if review else 'none'}",
        f"Run: {', '.join(run) if run else 'none'}",
    ]
    if drift_line != "none":
        lines.append(f"Drift: {drift_line}")
    for docs_line in docs_lines or []:
        lines.append(docs_line)
    card["text"] = "\n".join(lines)
    return card


def _documentation_impact_for_preflight(
    workspace: Path,
    manifest: dict,
    *,
    class_symbol: str,
    contracts: list[dict[str, Any]],
    drift_items: list[dict[str, Any]],
    changed_paths: list[str] | None = None,
    symbols_changed: list[str] | None = None,
) -> dict[str, Any]:
    """Preflight docs impact: optional paths + confirmed findings + gaps on linked contracts."""
    confirmed: list[dict[str, Any]] = []
    for item in drift_items:
        drift_type = str(item.get("drift_type") or "")
        if drift_type == "anchor_unresolved":
            confirmed.append(
                {
                    "drift_type": "anchor_unresolved",
                    "summary": item.get("summary") or f"Unresolved anchor related to {class_symbol}",
                }
            )
        elif drift_type == "semantic_mismatch":
            confirmed.append(
                {
                    "drift_type": "semantic_mismatch",
                    "summary": item.get("summary"),
                    "external_id": item.get("external_id"),
                    "path": item.get("path"),
                }
            )

    impact = compute_documentation_impact(
        changed_paths=list(changed_paths or []),
        symbols_changed=list(symbols_changed or []),
        manifest=manifest,
        confirmed_findings=confirmed,
        workspace=workspace,
    )
    if impact.get("state") != STATE_NONE:
        return impact

    buckets: list[dict[str, Any]] = []
    for contract in contracts:
        gaps = list(contract.get("known_gap_ids") or [])
        if not gaps:
            for doc in manifest.get("documents", []):
                if doc.get("external_id") and doc.get("external_id") == contract.get("external_id"):
                    gaps = list(doc.get("known_gap_ids") or [])
                    break
        if not gaps:
            continue
        buckets.append(
            {
                "id": contract.get("external_id") or contract.get("doc_id") or "",
                "path": contract.get("path") or "",
                "kind": "contract",
                "title": contract.get("title") or "",
                "reasons": [
                    {
                        "kind": "known_gap_affected",
                        "detail": ", ".join(str(g) for g in gaps[:5]),
                    }
                ],
                "review_topics": ["known gaps", "enforcement boundaries"],
            }
        )
    if not buckets:
        return impact
    return {
        "state": "possible",
        "confidence": "medium",
        "enforcement": "advisory",
        "confirmation_kind": None,
        "documents": buckets,
        "summary": f"Docs review recommended for {', '.join(str(b.get('id') or b.get('path')) for b in buckets[:3])}.",
    }


def _contract_ref_from_doc(doc: dict[str, Any]) -> dict[str, Any]:
    ref = _doc_ref(doc)
    ref["kind"] = "contract"
    return ref


def _contracts_for_class_symbol(manifest: dict, class_symbol: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Resolve contracts and code anchors linked to a class symbol."""
    by_id = {d.get("id"): d for d in manifest.get("documents", []) if d.get("id")}
    contracts: list[dict[str, Any]] = []
    anchors: list[dict[str, Any]] = []
    seen_contract: set[str] = set()
    seen_anchor: set[str] = set()

    def absorb_contract(doc: dict | None) -> None:
        if not doc or doc.get("kind") != "contract":
            return
        doc_id = doc.get("id", "")
        if doc_id in seen_contract:
            return
        seen_contract.add(doc_id)
        contracts.append(_contract_ref_from_doc(doc))

    def absorb_anchor(doc: dict | None) -> None:
        if not doc or doc.get("kind") != "code_anchor":
            return
        doc_id = doc.get("id", "")
        if doc_id in seen_anchor:
            return
        seen_anchor.add(doc_id)
        anchors.append(
            {
                "doc_id": doc_id,
                "symbol": doc.get("symbol"),
                "path": doc.get("path", ""),
                "kind": "code_anchor",
                "repo": doc.get("repo", ""),
            }
        )

    for doc in manifest.get("documents", []):
        if doc.get("kind") == "code_anchor" and doc.get("symbol") == class_symbol:
            absorb_anchor(doc)
            for doc_id in doc.get("related_doc_ids") or []:
                absorb_contract(by_id.get(doc_id))

    anchor_ids = {a["doc_id"] for a in anchors}
    for doc in manifest.get("documents", []):
        if doc.get("kind") != "contract":
            continue
        for aid in doc.get("code_anchors") or []:
            if aid in anchor_ids:
                absorb_contract(doc)
                break

    return contracts, anchors


def _contracts_for_external_ids(
    manifest: dict,
    contract_ids: list[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Resolve contracts by external_id. Explicit IDs are strong caller intent."""
    by_ext: dict[str, dict[str, Any]] = {}
    for doc in manifest.get("documents", []):
        if doc.get("kind") != "contract":
            continue
        ext = doc.get("external_id")
        if ext:
            by_ext[str(ext)] = doc

    contracts: list[dict[str, Any]] = []
    missing: list[str] = []
    seen: set[str] = set()
    for cid in contract_ids:
        doc = by_ext.get(cid)
        if not doc:
            missing.append(cid)
            continue
        doc_id = str(doc.get("id") or "")
        if doc_id in seen:
            continue
        seen.add(doc_id)
        contracts.append(_contract_ref_from_doc(doc))
    return contracts, missing


def _merge_contract_refs(
    *groups: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return _dedupe_doc_refs([item for group in groups for item in group])


def _display_target(
    *,
    class_symbol: str | None,
    method: str | None,
    contract_ids: list[str],
    paths: list[str],
) -> str:
    if class_symbol:
        return f"{class_symbol}.{method}" if method else class_symbol
    if contract_ids:
        return contract_ids[0]
    if paths:
        return paths[0]
    return "target"


def _validate_paths_for_preflight(workspace: Path, paths: list[str]) -> str | None:
    """Return error message if any path is invalid or outside IndexPolicy."""
    if not paths:
        return None
    try:
        from contractmesh.engine.obligations.paths import validate_paths_allowed

        policy = load_index_policy(workspace)
        validate_paths_allowed(paths, policy)
    except CompletionCheckError as exc:
        if exc.code == "path_not_allowed":
            return f"path not allowed by IndexPolicy: {exc.path}"
        return str(exc)
    except ValueError as exc:
        return str(exc)
    return None


def preflight_change(
    workspace: Path,
    manifest: dict,
    local_by_id: dict[str, dict],
    *,
    symbol: str | None = None,
    symbols: str | list[str] | None = None,
    paths: str | list[str] | None = None,
    contract_ids: str | list[str] | None = None,
    repo: str | list[str] | None = None,
    limit: int = 8,
    task: str = "",
    category: str = "",
) -> tuple[dict[str, Any], str | None]:
    """Preflight card before editing code, docs, or contracts.

    Provide at least one of ``symbol`` / ``symbols``, ``paths``, or ``contract_ids``.
    ``contract_ids`` are strong caller intent (returned without proving relevance).
    ``paths`` are IndexPolicy-scoped workspace-relative targets (may not be changed yet).
    """
    symbol_inputs = _as_str_list(symbols)
    if symbol and str(symbol).strip():
        primary = str(symbol).strip()
        if primary not in symbol_inputs:
            symbol_inputs.insert(0, primary)
    requested_symbols = set(symbol_inputs)
    path_inputs = [_normalize_path(p) for p in _as_str_list(paths)]
    contract_id_inputs = _as_str_list(contract_ids)

    if not any((symbol_inputs, path_inputs, contract_id_inputs, task.strip(), category.strip())):
        return {}, "provide at least one of: symbol, symbols, paths, contract_ids, task, category"

    path_err = _validate_paths_for_preflight(workspace, path_inputs)
    if path_err:
        return {}, path_err

    explicit_contracts, missing_ids = _contracts_for_external_ids(manifest, contract_id_inputs)
    if missing_ids:
        return {}, f"unknown contract_id: {', '.join(missing_ids)}"

    path_docs, symbol_inputs = indexed_scope(manifest, path_inputs, symbol_inputs)
    path_contracts = [_contract_ref_from_doc(d) for d in path_docs if d.get("kind") == "contract"]
    obligations = []
    if path_inputs:
        try:
            obligations = preview_obligations(path_inputs, load_obligation_registry(workspace))
        except (CompletionCheckError, ValueError, OSError) as exc:
            return {}, str(exc)
        if obligations:
            ids = sorted({rule["contract_id"] for rule in obligations if rule["contract_id"]})
            linked, _ = _contracts_for_external_ids(manifest, ids)
            path_contracts.extend(linked)
    path_adrs = [_doc_ref(d) for d in path_docs if d.get("kind") == "adr"]
    path_gap_docs = [_doc_ref(d) for d in path_docs if d.get("kind") == "known_gaps"]
    path_anchors = [
        {
            "doc_id": d.get("id"),
            "symbol": d.get("symbol"),
            "path": d.get("path", ""),
            "kind": "code_anchor",
            "repo": d.get("repo", ""),
        }
        for d in path_docs
        if d.get("kind") == "code_anchor"
    ]
    class_symbol: str | None = None
    method: str | None = None
    if symbol_inputs:
        class_symbol, method = parse_symbol_target(symbol_inputs[0])

    preflight_cfg = _preflight_config(workspace)
    intent = None
    if "intent_contracts" in preflight_cfg or task or category:
        from .intent import intent_context
        from .workspace_search import search_documents

        try:
            intent = intent_context(workspace, manifest, local_by_id, task=task, category=category,
                                    paths=path_inputs, symbols=symbol_inputs)
        except (ValueError, OSError) as exc:
            return {}, str(exc)
        # Always-on background and textual suggestions must not inflate risk
        # or imply that an unrelated file is covered by a contract.
        scoped = {r["contract_id"] for r in intent["rules"] if r["required_review"]}
        if scoped:
            from .intent_review import plan_review_key

            intent["plan_review"] = {
                "preflight": plan_review_key(intent, task, category, path_inputs, symbol_inputs),
                "instructions": (
                    "For a single review_intent call, repeat the same task, category, details.paths and "
                    "details.symbols. Send plan_review={preflight, plan, assessments} together. "
                    "Assess each required rule with rule_id, literal rule_quote, literal target_quote "
                    "from the plan, verdict (aligned, conflict, uncertain) and explanation. "
                    "Compare meaning and priority. Keep the returned baseline for after editing."
                ),
            }
        linked, _ = _contracts_for_external_ids(manifest, sorted(scoped))
        path_contracts.extend(linked)
        path_adrs.extend(_doc_ref(d) for d in manifest["documents"] if d.get("kind") == "adr"
                         and d.get("status") == "accepted" and d.get("trust_level") == "accepted"
                         and scoped.intersection(d.get("related_contracts") or []))
        if task.strip():
            policy = load_index_policy(workspace)

            def allowed(doc: dict) -> bool:
                return doc.get("external_id") not in scoped and policy.allows(doc["path"], count=False)

            hits, _ = search_documents(workspace, manifest, local_by_id, query=task, repo=repo,
                                       kind=["contract", "adr", "doc", "workspace_doc"],
                                       limit=min(max(limit, 1), 8), suggestion_filter=allowed)
            intent["suggestions"] = [{"id": h.external_id, "title": h.title, "path": h.path,
                                      "kind": h.kind, "trust_level": h.trust_level,
                                      "snippet": h.snippet, "chunk_id": h.top_chunk_ids[0]} for h in hits]
            behavior = _behavior_review(task, intent["suggestions"])
            if behavior:
                intent["behavior_review"] = behavior

    impact: dict[str, Any] = {
        "contracts": [],
        "adrs": [],
        "known_gaps": [],
        "code_anchors": [],
    }
    if class_symbol:
        impact, err = impact_analysis(
            workspace,
            manifest,
            local_by_id,
            symbol=class_symbol,
            repo=repo,
            limit=limit,
        )
        if err:
            return {}, err

    symbol_contracts: list[dict[str, Any]] = []
    symbol_anchors: list[dict[str, Any]] = []
    for raw_symbol in symbol_inputs:
        cls, _ = parse_symbol_target(raw_symbol)
        sc, sa = _contracts_for_class_symbol(manifest, cls)
        symbol_contracts.extend(sc)
        symbol_anchors.extend(sa)

    contracts = _merge_contract_refs(
        explicit_contracts,
        path_contracts,
        impact.get("contracts") or [],
        symbol_contracts,
    )

    tests_result: dict[str, Any] = {"related_tests": []}
    if class_symbol:
        tests_result, err = related_tests(
            workspace,
            manifest,
            local_by_id,
            symbol=class_symbol,
            repo=repo,
            limit=limit,
        )
        if err:
            return {}, err
    elif contracts:
        anchor_symbol = None
        for doc in manifest.get("documents", []):
            ext = doc.get("external_id")
            if not ext:
                continue
            if any(c.get("external_id") == ext for c in contracts):
                related = list(doc.get("related_anchors") or [])
                if related:
                    anchor_symbol = str(related[0])
                    break
        if anchor_symbol:
            tests_result, err = related_tests(
                workspace,
                manifest,
                local_by_id,
                symbol=anchor_symbol,
                repo=repo,
                limit=limit,
            )
            if err:
                return {}, err

    adrs = _dedupe_doc_refs((impact.get("adrs") or []) + path_adrs)
    gap_docs = _dedupe_doc_refs((impact.get("known_gaps") or []) + path_gap_docs)
    if not gap_docs and contracts:
        for doc in manifest.get("documents", []):
            if doc.get("kind") != "contract":
                continue
            ext = doc.get("external_id")
            if ext and any(c.get("external_id") == ext for c in contracts):
                if doc.get("known_gap_ids"):
                    gap_docs.append(
                        {
                            "doc_id": doc.get("id"),
                            "path": doc.get("path", ""),
                            "kind": "contract",
                            "known_gap_ids": doc.get("known_gap_ids"),
                        }
                    )
    gap_ids = _gap_ids(gap_docs)
    test_items = list(tests_result.get("related_tests") or [])
    if not test_items and contracts and class_symbol:
        fallback_query = _symbol_search_query(class_symbol, contracts)
        fallback, err = related_tests(
            workspace,
            manifest,
            local_by_id,
            query=fallback_query,
            symbol=class_symbol,
            repo=repo,
            limit=limit,
        )
        if not err:
            test_items = fallback.get("related_tests") or []
    if not test_items and contracts and class_symbol:
        fallback_query = _symbol_search_query(class_symbol, contracts)
        fallback, err = related_tests(
            workspace,
            manifest,
            local_by_id,
            query=fallback_query,
            repo=repo,
            limit=limit,
        )
        if not err:
            test_items = fallback.get("related_tests") or []

    direct_ids = {c["doc_id"] for c in explicit_contracts + path_contracts + symbol_contracts
                  if c.get("doc_id")}
    if direct_ids:
        test_items = _dedupe_doc_refs(linked_test_refs(manifest, direct_ids, repo) + test_items)[:limit]

    code_anchors = _dedupe_doc_refs(
        (impact.get("code_anchors") or []) + symbol_anchors + path_anchors
    )

    drift_items: list[dict[str, Any]] = []
    if class_symbol:
        drift_items.extend(_drift_for_symbol(manifest, class_symbol))
    drift_items.extend(_drift_for_contracts(manifest, contracts))
    seen_drift_keys: set[str] = set()
    deduped_drift: list[dict[str, Any]] = []
    for item in drift_items:
        key = str(item.get("summary") or item)
        if key in seen_drift_keys:
            continue
        seen_drift_keys.add(key)
        deduped_drift.append(item)
    drift_items = deduped_drift

    display = _display_target(
        class_symbol=class_symbol,
        method=method,
        contract_ids=contract_id_inputs,
        paths=path_inputs,
    )
    why_symbol = class_symbol or (contract_id_inputs[0] if contract_id_inputs else "target")

    risk = _assess_risk(
        contracts=contracts,
        gap_ids=gap_ids,
        tests=test_items,
        drift=drift_items,
        adrs=adrs,
        method=method,
        config=preflight_cfg,
    )
    why = _why_summary(contracts=contracts, adrs=adrs, gap_ids=gap_ids, class_symbol=why_symbol)
    if intent and any(rule["required_review"] for rule in intent["rules"]):
        why = "requested work matches a configured decision scope"
    elif obligations:
        why = "planned paths match configured contract obligations"
    elif task and not contracts and not class_symbol:
        why = "task only, no confirmed scope match"
    review = _review_labels(contracts, gap_ids)
    run = _test_labels(test_items)
    if drift_items:
        seen_drift: set[str] = set()
        drift_summary: str | list[str] = []
        for item in drift_items:
            summary = str(item.get("summary", ""))
            if summary and summary not in seen_drift:
                seen_drift.add(summary)
                drift_summary.append(summary)  # type: ignore[union-attr]
    else:
        drift_summary = "none"
    recommendation = _recommendation(
        class_symbol=why_symbol,
        method=method,
        contracts=contracts,
        gap_ids=gap_ids,
        tests=test_items,
        drift=drift_items,
        risk=risk,
    )
    agent_policy = _agent_policy(
        risk=risk,
        symbol=display,
        review=review,
        config=preflight_cfg,
    )
    doc_impact = _documentation_impact_for_preflight(
        workspace,
        manifest,
        class_symbol=why_symbol,
        contracts=contracts,
        drift_items=drift_items,
        changed_paths=path_inputs,
        symbols_changed=symbol_inputs,
    )
    if doc_impact.get("state") == STATE_CONFIRMED or doc_impact.get("required_reviews"):
        agent_policy = dict(agent_policy)
        if bool(preflight_cfg.get("soft_block_enabled", True)):
            agent_policy["requires_confirmation"] = True
            agent_policy["do_not_patch_until_confirmed"] = True
            if doc_impact.get("required_reviews"):
                agent_policy["confirmation_prompt"] = (
                    agent_policy.get("confirmation_prompt")
                    or f"Required documentation review for {display}. "
                    "Review bound contract sections before editing."
                )
            else:
                agent_policy["confirmation_prompt"] = (
                    agent_policy.get("confirmation_prompt")
                    or f"Confirmed documentation impact for {display}. Review linked docs before editing."
                )
            agent_policy["documentation_enforcement"] = doc_impact.get("enforcement")

    docs_lines = documentation_impact_card_lines(doc_impact)
    docs_lines.extend(obligation_line(rule) for rule in obligations)
    if intent:
        if task or category:
            agent_policy["planning"] = (
                "Reuse a healthy index_status during this plan unless files or the index change. "
                "Batch newly discovered paths and symbols in one follow-up preflight before editing."
            )
        if "behavior_review" in intent:
            docs_lines.append("Check the change against partial evidence in details.intent.behavior_review. "
                              "Distinguish a proposal from an authorized decision in your answer.")
            agent_policy["compare_documented_behavior"] = True
        for rule in intent["rules"]:
            label = "Review intent" if rule["required_review"] else "Background"
            docs_lines.append(f"{label}: {rule['id']} ({rule['path']}:{rule['line']}) "
                              + rule["rule"].splitlines()[0])
        if any(rule["required_review"] for rule in intent["rules"]):
            agent_policy["review_plan_before_editing"] = True
            docs_lines.append("Use details.intent.plan_review for one cited review_intent call.")
    proposals = [_doc_ref(d) for d in path_docs if d.get("kind") == "change_spec"]
    if proposals:
        docs_lines.append("Proposed change: file scope only. Referenced behavior has not been validated.")
    card = _build_card(
        risk=risk,
        why=why,
        review=review,
        run=run,
        drift_summary=drift_summary,
        docs_lines=docs_lines,
    )

    all_refs = contracts + adrs + gap_docs + test_items + [
        {"path": d.get("summary", ""), "kind": "drift"} for d in drift_items
    ]

    details = {
        "symbol": symbol_inputs[0] if symbol_inputs else None,
        "symbols": symbol_inputs,
        "paths": path_inputs,
        "obligations": obligations,
        "contract_ids": contract_id_inputs,
        "class_symbol": class_symbol,
        "method": method,
        "contracts": contracts,
        "adrs": adrs,
        "known_gaps": gap_docs,
        "test_anchors": test_items,
        "drift_findings": drift_items,
        "code_anchors": code_anchors,
        "local_usages": local_usage_refs(
            manifest, symbols=requested_symbols, paths=set(path_inputs),
            contract_ids=set(contract_id_inputs), repo=repo, limit=limit,
        ),
        "documentation_impact": doc_impact,
        "risk": risk,
        "risk_config": {
            k: preflight_cfg.get(k)
            for k in (
                "high_min_score",
                "medium_min_score",
                "gap_weight",
                "no_tests_weight",
                "drift_weight",
                "soft_block_enabled",
                "soft_block_require",
            )
        },
        "recommendation": recommendation,
        "provenance": {
            "sources_consulted": _source_refs(_dedupe_doc_refs(all_refs)),
            "retrieval_strategy": "preflight: impact_analysis + related_tests + drift index + documentation_impact",
            "explicit_contract_ids": contract_id_inputs,
        },
    }
    if intent:
        details["intent"] = intent
    if proposals:
        details["change_specs"] = proposals
    if doc_impact.get("state") != STATE_NONE:
        details["documentation_impact_text"] = format_documentation_impact(doc_impact)

    return {
        "card": card,
        "agent_policy": agent_policy,
        "details": details,
    }, None
