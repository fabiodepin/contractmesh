"""Read-only review of an indexed change proposal against existing evidence."""
from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path

from .change_specs import can_enter, discover, identify, summary, validate_spec_driven
from .index_policy import IndexPolicy, load_index_policy
from .obligations.errors import CompletionCheckError
from .obligations.paths import normalize_relative_path, validate_paths_allowed
from .preflight_change import parse_symbol_target, preflight_change
from .spec_conflicts import check_conflicts, is_authority
from .spec_extraction import proposed_statements
from .workspace_manifest import load_workspace_manifest
from .workspace_search import (
    IndexNotFoundError, _dedupe_doc_refs, _doc_ref, _owners_from_refs,
    load_index, sha256_file,
)


_EVIDENCE = ("contracts", "adrs", "known_gaps", "test_anchors")
_RISK = ("LOW", "MEDIUM", "HIGH")
_MAX_PREFLIGHTS = 12


def _error(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}


def _current(workspace: Path, policy: IndexPolicy, local: dict, docs: list[dict],
             texts: dict[str, str] | None = None) -> bool:
    """Check source fingerprints without opening arbitrary paths supplied by a proposal."""
    hashes = {}
    for doc in docs:
        rel = doc["path"]
        if rel not in hashes:
            file = workspace / rel
            if (normalize_relative_path(rel) != rel or not policy.allows(rel, count=False)
                    or not can_enter(workspace, Path(rel).parent, policy)
                    or file.is_symlink() or not file.is_file()):
                return False
            if texts is not None and is_authority(doc):
                # Analyze exactly the bytes checked against the local index.
                content = file.read_bytes()
                hashes[rel] = "sha256:" + hashlib.sha256(content).hexdigest()
                texts[rel] = content.decode("utf-8", errors="replace")
            else:
                hashes[rel] = sha256_file(file)
        if hashes[rel] != local.get(doc["id"], {}).get("content_hash"):
            return False
    return True


def _citations(files: list[dict]) -> tuple[list[dict], dict]:
    references = {}
    definitions = defaultdict(list)
    for doc in files:
        data = doc["change_spec"]
        for item in data["requirements"] + data["acceptance_criteria"]:
            if item.get("id"):
                definitions[item["id"]].append({"path": doc["path"], "line": item["line"]})
        for ref in data["references"]:
            key = ref["kind"], ref["value"]
            entry = references.setdefault(key, {"kind": key[0], "value": key[1], "locations": []})
            entry["locations"].append({"path": doc["path"], "line": ref["line"]})
    return list(references.values()), definitions


def _resolve(files: list[dict], docs: list[dict], repo_root: str | None) -> tuple[list[dict], list[dict], list[str]]:
    """Only unique, indexed targets are eligible for existing preflight semantics."""
    refs, definitions = _citations(files)
    paths, symbols, ids, gaps = (defaultdict(list) for _ in range(4))
    for doc in docs:
        kind = doc["kind"]
        if kind not in {"contract", "adr", "known_gaps", "code_anchor", "test_anchor"}:
            continue
        paths[doc["path"]].append(doc)
        if kind == "code_anchor" and doc.get("symbol"):
            symbols[doc["symbol"]].append(doc)
        if kind in {"contract", "adr"} and doc.get("external_id"):
            ids[doc["external_id"]].append(doc)
        if kind == "known_gaps":
            for gap in set(doc.get("known_gap_ids") or []):
                gaps[gap].append(doc)

    selected, targets = {}, {}
    for ref in refs:
        kind, value = ref["kind"], ref["value"]
        if kind == "identifier":
            ref["status"] = "unverified"
            continue
        if kind == "requirement_id":
            matches = definitions.get(value, [])
            ref["definitions"] = matches
            ref["status"] = "local" if len(matches) == 1 else "unresolved"
            if len(matches) > 1:
                ref["status"] = "ambiguous"
            continue
        if kind == "path":
            candidates = {value}
            if repo_root:
                candidates.add(f"{repo_root}/{value}")
            found = [p for p in sorted(candidates) if p in paths]
            matches = paths[found[0]] if len(found) == 1 else []
            ambiguous = len(found) > 1
        elif kind == "symbol":
            cls, method = parse_symbol_target(value)
            matches = symbols.get(cls, [])
            ambiguous = len(matches) > 1
            if matches and not ambiguous:
                ref["match"] = "class_only" if method else "exact"
                targets[value] = matches[0]["path"]
        else:
            matches = gaps.get(value, []) if kind == "gap_id" else ids.get(value, [])
            if kind in {"contract_id", "adr_id"}:
                matches = [d for d in matches if d["kind"] == kind.removesuffix("_id")]
            ambiguous = len(matches) > 1
        if ambiguous or not matches:
            ref["status"] = "ambiguous" if ambiguous else "unresolved"
            continue
        ref.update(status="resolved", doc_ids=[d["id"] for d in matches])
        selected.update((d["id"], d) for d in matches)

    # A cited member already gives us a narrower target than every class in its file.
    cited_paths = set(targets.values())
    for doc in selected.values():
        if doc["kind"] == "code_anchor" and doc["path"] not in cited_paths:
            name = doc.get("symbol")
            if name and len(symbols[name]) == 1:
                targets[name] = doc["path"]
    return refs, list(selected.values()), list(targets)


def _gap_evidence(docs: list[dict], refs: list[dict], evidence: dict) -> dict:
    """A contract's gap-like IDs can also be ticket numbers or other citations."""
    cited = {r["value"] for r in refs if r["kind"] == "gap_id" and r["status"] == "resolved"}
    explicit_docs = {doc_id for r in refs if r["kind"] == "path" for doc_id in r.get("doc_ids", [])}
    mentions = {gap for d in evidence["contracts"] for gap in d.get("known_gap_ids", [])}
    for item in evidence["known_gaps"]:
        ids = set(item.get("known_gap_ids", []))
        if ids & cited and item["doc_id"] not in explicit_docs:
            ids &= cited
        mentions.update(ids)

    registers = defaultdict(list)
    for doc in docs:
        if doc["kind"] == "known_gaps":
            for gap in mentions.intersection(doc.get("known_gap_ids", [])):
                registers[gap].append(doc)
    matched = {}
    for gap, matches in sorted(registers.items()):
        if len(matches) == 1:
            doc = matches[0]
            entry = matched.setdefault(doc["id"], {**_doc_ref(doc), "known_gap_ids": []})
            entry["known_gap_ids"].append(gap)
    found = sorted(gap for entry in matched.values() for gap in entry["known_gap_ids"])
    return {
        "known_gaps": list(matched.values()), "known_gap_ids": found,
        "unverified_gap_ids": sorted(mentions.difference(found)),
    }


def _review(workspace: Path, index: dict, local: dict, selected: list[dict],
            targets: list[str], refs: list[dict]) -> dict:
    paths = sorted({d["path"] for d in selected if d["kind"] in {"contract", "adr", "known_gaps"}})
    evidence = {key: [] for key in _EVIDENCE}
    evidence["test_anchors"] = [_doc_ref(d) for d in selected if d["kind"] == "test_anchor"]
    reviews = []
    # Impact and related_tests follow the primary symbol of each preflight.
    # Bound work even when a proposal contains an unusually large list of references.
    inputs = targets or ([None] if paths else [])
    for symbol in inputs[:_MAX_PREFLIGHTS]:
        result, error = preflight_change(workspace, index, local, symbol=symbol, paths=paths)
        if error:
            return _error("preflight_failed", error)
        details = result["details"]
        for key in _EVIDENCE:
            evidence[key].extend(details[key])
        reviews.append({
            "symbol": symbol, "paths": paths, "risk": details["risk"],
            "why": result["card"]["why"], "agent_policy": result["agent_policy"],
            "evidence_doc_ids": list(dict.fromkeys(
                d["doc_id"] for key in _EVIDENCE for d in details[key] if d.get("doc_id")
            )),
        })
    for key in _EVIDENCE:
        evidence[key] = _dedupe_doc_refs(evidence[key])
    evidence.update(_gap_evidence(index["documents"], refs, evidence))
    return {
        "preflights": reviews, "skipped_symbols": targets[_MAX_PREFLIGHTS:],
        "risk": max((r["risk"] for r in reviews), key=_RISK.index, default=None),
        "requires_confirmation": any(r["agent_policy"]["requires_confirmation"] for r in reviews),
        "owners": _owners_from_refs(evidence["contracts"] + evidence["adrs"]),
        "code_anchors": [_doc_ref(d) for d in selected if d["kind"] == "code_anchor"],
        **evidence,
    }


def _validate(workspace: Path, path: str, include_outcomes: bool) -> dict:
    path = normalize_relative_path(path)
    config = load_workspace_manifest(workspace)
    policy = load_index_policy(workspace, config)
    validate_paths_allowed([path], policy)
    info = identify(path, policy)
    if not info:
        return _error("not_change_spec", "Expected an active proposal artifact.")
    errors = validate_spec_driven(config)
    if errors:
        return _error("configuration_error", errors[0])
    if info["provider"] not in config["index"].get("spec_driven", []):
        return _error("provider_disabled", "Enable this provider in index.spec_driven and run contractmesh sync.")

    index, local = load_index(workspace)
    docs = index["documents"]
    files = sorted(
        (d for d in docs if d["kind"] == "change_spec" and d["trust_level"] == "proposed"
         and d["change_spec"]["scope"] == info["scope"]
         and d["change_spec"]["provider"] == info["provider"]),
        key=lambda d: d["path"],
    )
    indexed = {d["path"] for d in files}
    if path not in indexed:
        return _error("not_indexed", "Proposal is missing from the index. Run contractmesh sync.")
    current = {p for p, data in discover(workspace, policy, [info["provider"]])
               if data["scope"] == info["scope"]}
    if current != indexed or not _current(workspace, policy, local, files):
        return _error("stale_proposal", "Proposal files have changed. Run contractmesh sync.")

    # Preflight can use indirect links across repositories. Fail closed when a
    # policy edit has made any of those indexed sources inaccessible.
    if any(not policy.allows(p, count=False) for p in {d["path"] for d in docs}):
        return _error("stale_policy", "Index contains paths outside the current policy. Run contractmesh sync.")
    _, repo_root = policy.resolve_repo(path)
    refs, selected, targets = _resolve(files, docs, repo_root)
    review = _review(workspace, index, local, selected, targets, refs)
    if "error" in review:
        return review
    evidence_ids = {r["doc_id"] for key in _EVIDENCE for r in review[key] if r.get("doc_id")}
    sources = [d for d in docs if d["id"] in evidence_ids]
    texts = {}
    if not _current(workspace, policy, local, selected + sources, texts):
        return _error("stale_evidence", "Referenced evidence has changed. Run contractmesh sync.")
    conflicts = check_conflicts(files, sources, texts, refs)
    if include_outcomes:
        review["outcomes"] = [
            {"path": doc["path"], "line": statement["line"], "text": statement["text"],
             "requirement_id": req, "context": context}
            for doc in files
            for statement, req, context in proposed_statements(doc["change_spec"])
            if statement["text"].strip()
        ]
    pending = sum(ref["status"] not in {"resolved", "local"} for ref in refs)
    status = "partial" if pending or review["skipped_symbols"] else "review"
    return {
        "path": path, "repo": files[0]["repo"], "kind": "change_spec", "trust_level": "proposed", **info,
        "artifacts": [{"path": d["path"], **summary(d["change_spec"])} for d in files],
        "references": refs, "pending_references": pending,
        "status": status if review["preflights"] else "no_targets",
        **conflicts, **review,
    }


def validate_change_spec(workspace: Path, path: str, *, include_outcomes: bool = False) -> dict:
    """Return advisory evidence only. Never rebuild, approve or promote a proposal."""
    try:
        return _validate(workspace.resolve(), path, include_outcomes)
    except CompletionCheckError as exc:
        return exc.as_dict()
    except IndexNotFoundError:
        return _error("index_missing", "Index unavailable. Run contractmesh sync.")
    except (OSError, ValueError, KeyError) as exc:
        return _error("validation_error", str(exc))
