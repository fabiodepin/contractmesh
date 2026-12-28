"""Build evidence-backed drafts from indexed source and test files."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .bootstrap_history import add_history, validate_history_limit
from .bootstrap_review import KIND_ORDER, review_groups
from .bootstrap_rules import Candidate, extract
from .change_specs import can_enter
from .index_policy import IndexPolicy, load_index_policy
from .obligations.errors import CompletionCheckError
from .obligations.paths import normalize_relative_path
from .workspace_paths import workspace_layout

_EXTENSIONS = (".java", ".ts", ".tsx", ".js", ".go", ".py", ".kt")


def _controller_services(workspace: Path, edges: list[dict]) -> dict:
    services = defaultdict(set)
    for edge in edges:
        if edge.get("edge_type") != "uses_service" or not all(
            edge.get(k) for k in ("repo", "path", "source", "target")
        ):
            continue
        path = Path(edge["path"])
        if path.is_absolute():
            if not path.is_relative_to(workspace):
                continue
            path = path.relative_to(workspace)
        services[edge["repo"], path.as_posix(), edge["source"]].add(edge["target"])
    return services


def _validation_sources(workspace: Path, policy: IndexPolicy, repo_filter: str | None):
    """Java request objects often have field constraints but no indexed symbols."""
    for repo, base in policy.repo_paths.items():
        if repo_filter is not None and repo != repo_filter:
            continue
        root = Path(base) / "src/main/java"
        if not can_enter(workspace, root, policy):
            continue
        for directory, dirs, names in os.walk(workspace / root):
            policy.prune_walk_dirs(Path(directory), dirs)
            for name in names:
                if name.endswith(".java"):
                    yield repo, (Path(directory) / name).relative_to(workspace).as_posix()


def _add_candidate(drafts: dict, candidate: Candidate, repo: str, path: str,
                   symbol: str | None, docs: list[dict]) -> None:
    key = (repo, path, candidate.kind, candidate.title)
    if candidate.kind == "test" and path.endswith((".ts", ".tsx", ".js")):
        # Separate anonymous callbacks with identical assertions in the same suite.
        key += (str(candidate.evidence[0].line),)
    if key not in drafts:
        identity = hashlib.sha256("\0".join(key).encode()).hexdigest()[:16].upper()
        anchors = [symbol] if symbol else []
        if candidate.kind == "test" and len(docs) > 1:
            anchors = [d["symbol"] for d in docs if d["symbol"] == candidate.evidence[0].symbol]
        if candidate.kind == "http_surface":
            anchors.extend(sorted({e.symbol for e in candidate.evidence if e.kind == "service"}))
        drafts[key] = {
            "id": f"DRAFT-{identity}-001",
            "status": "draft", "trust_level": "draft", "repo": repo,
            "kind": candidate.kind, "title": candidate.title,
            "source": "indexed" if docs else "validation_scan",
            "related_anchors": anchors, "evidence": [],
        }
    evidence = drafts[key]["evidence"]
    for fact in candidate.evidence:
        location = {"path": path, **fact._asdict()}
        if location not in evidence:
            evidence.append(location)


def suggest_bootstrap(
    workspace: Path,
    manifest: dict,
    *,
    repo_filter: str | None = None,
    local: dict | None = None,
    history_limit: int = 0,
    source_bytes: dict[str, bytes] | None = None,
) -> dict[str, Any]:
    """Use the current policy and indexed file hashes, never stored absolute paths."""
    validate_history_limit(history_limit)
    workspace = workspace.resolve()
    files = defaultdict(list)
    for doc in manifest.get("documents", []):
        if doc.get("kind") not in ("code_anchor", "test_anchor"):
            continue
        if repo_filter is None or doc["repo"] == repo_filter:
            files[doc["repo"], doc["path"]].append(doc)
    if files or history_limit or (workspace / "contractmesh.yml").is_file():
        policy = load_index_policy(workspace)
        if files and local is None:
            from .workspace_search import load_index
            _, local = load_index(workspace)
        for key in _validation_sources(workspace, policy, repo_filter):
            files.setdefault(key, [])
    controllers = _controller_services(workspace, manifest.get("structural_edges") or [])
    skipped = Counter()
    scanned = Counter()
    drafts = {}
    test_sources = {}
    for (repo, path), docs in sorted(files.items()):
        if not path.endswith(_EXTENSIONS):
            skipped["unsupported"] += 1
            continue
        source = workspace / path
        try:
            if (normalize_relative_path(path) != path or policy.resolve_repo(path)[0] != repo
                    or not policy.allows(path, count=False)
                    or not can_enter(workspace, Path(path).parent, policy) or source.is_symlink()):
                skipped["outside_policy"] += 1
                continue
            if not source.is_file():
                skipped["missing"] += 1
                continue
            content = source.read_bytes()
        except CompletionCheckError:
            skipped["outside_policy"] += 1
            continue
        except OSError:
            skipped["unavailable"] += 1
            continue
        if docs:
            fingerprint = "sha256:" + hashlib.sha256(content).hexdigest()
            if any(local.get(d["id"], {}).get("content_hash") != fingerprint for d in docs):
                skipped["stale"] += 1
                continue

        scanned["indexed" if docs else "validation_scan"] += 1
        symbol = min(docs, key=lambda d: (d.get("line_start", 1), d["symbol"]))["symbol"] if docs else None
        is_test = any(d["kind"] == "test_anchor" for d in docs)
        services = controllers.get((repo, path, symbol), set())
        text = content.decode("utf-8", errors="replace")
        for candidate in extract(path, text, symbol, is_test, services):
            if source_bytes is not None:
                # Keep the exact policy-checked snapshot for draft citations, never in JSON.
                source_bytes[path] = content
            if history_limit and is_test:
                test_sources[path] = text
            _add_candidate(drafts, candidate, repo, path, symbol, docs)

    contracts = sorted(drafts.values(), key=lambda d: (
        KIND_ORDER.index(d["kind"]), -len({e["kind"] for e in d["evidence"]}),
        d["repo"], d["evidence"][0]["path"],
        d["evidence"][0]["line"], d["id"],
    ))
    groups = review_groups(contracts, policy.repo_paths if contracts else {}, indexed_paths=files.keys())
    history = None
    if history_limit:
        history = add_history(workspace, policy, contracts, groups, history_limit, test_sources)
    payload = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repo_filter": repo_filter,
        "contracts": contracts, "adrs": [], "gaps": [],
        "review_groups": groups,
        "summary": {
            "candidates": len(contracts), "groups": len(groups),
            "by_relevance": dict(Counter(g["relevance"]["level"] for g in groups)),
            "files_scanned": sum(scanned.values()), "files_by_source": dict(scanned),
            "files_skipped": dict(sorted(skipped.items())),
            "by_kind": dict(Counter(d["kind"] for d in contracts)),
        },
        "note": "Draft observations only. Review evidence before documenting a decision. Tests were not executed.",
    }
    if history:
        roots = history["repositories"]
        payload["git_history"] = history
        payload["summary"]["git_history"] = {
            **{k: v for k, v in history.items() if k != "repositories"},
            "roots": len(roots), "unavailable": sum(r["status"] != "ok" for r in roots),
            "shallow": sum(bool(r.get("shallow")) for r in roots),
            "skipped_snapshot": sum(r.get("skipped_snapshot", 0) for r in roots),
        }
    return payload


def write_bootstrap_suggestions(workspace: Path, payload: dict[str, Any]) -> Path:
    layout = workspace_layout(workspace)
    out_dir = layout.bootstrap_suggestions_dir
    out_path = out_dir / "suggestions.json"
    for path in (workspace / ".contractmesh", layout.generated_dir, out_dir, out_path):
        if path.is_symlink():
            raise ValueError(f"Refusing symlink in bootstrap output: {path}")
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=out_dir, delete=False) as temp:
        tmp = Path(temp.name)
    try:
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, out_path)
    finally:
        tmp.unlink(missing_ok=True)
    return out_path
