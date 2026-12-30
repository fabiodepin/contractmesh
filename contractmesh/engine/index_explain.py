"""Explain whether a path is allowlisted and whether it becomes an index artifact."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import change_specs
from .workspace_paths import workspace_layout
from .build_code_anchors import (
    collect_go_sources,
    collect_go_tests,
    collect_java_sources,
    collect_java_tests,
    collect_python_sources,
    extra_python_files,
    collect_python_tests,
    collect_ts_sources,
    collect_ts_tests,
    collect_vue_sources,
)
from .build_search_index import OPENAPI_BASENAMES, manifest_doc_roots
from .index_policy import IndexPolicy, load_index_policy
from .workspace_manifest import load_workspace_manifest

CONFIG_BASENAMES = {
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "vite.config.ts",
    "vite.config.js",
    "tsconfig.json",
    "docker-compose.yml",
    "docker-compose.prod.yml",
    "dockerfile",
}


def _under_any(rel: str, roots: list[str]) -> bool:
    norm = rel.replace("\\", "/").lower().strip("/")
    for root in roots:
        root_n = root.strip("/").lower()
        if not root_n:
            continue
        if norm == root_n or norm.startswith(root_n + "/"):
            return True
    return False


def _markdown_would_be_indexed(
    *,
    rel: str,
    roots: dict[str, list[str]],
    policy: IndexPolicy,
) -> tuple[bool, str | None]:
    """Mirror collect_workspace_docs / collect_repo_docs eligibility for explain."""
    rel_parts = {part.lower() for part in Path(rel).parts}
    if "generated" in rel_parts:
        return False, (
            "markdown_under_generated — search-index collectors skip directories "
            "named generated"
        )

    basename = Path(rel).name
    # Only repo-root AGENTS.md files are collected (not nested package copies).
    if basename == "AGENTS.md":
        for _name, repo_path in (policy.repo_paths or {}).items():
            if repo_path in (".", ""):
                if rel == "AGENTS.md":
                    return True, None
            else:
                prefix = repo_path.rstrip("/")
                if rel == f"{prefix}/AGENTS.md":
                    return True, None
        if rel == "AGENTS.md":
            return True, None
        return False, "agents_md_not_at_repo_root"

    # Workspace-root docs tree (collect_workspace_docs walks docs/**).
    if rel.startswith("docs/") or _under_any(
        rel, roots["adrs"] + roots["contracts"] + roots["gaps"]
    ):
        return True, None

    # Repo-prefixed paths: docs/ai, AGENTS.md, and manifest roots relative to each repo.
    for _name, repo_path in (policy.repo_paths or {}).items():
        if repo_path in (".", ""):
            local = rel
        else:
            prefix = repo_path.rstrip("/")
            if rel == prefix:
                continue
            if not rel.startswith(prefix + "/"):
                continue
            local = rel[len(prefix) + 1 :]
        if local == "AGENTS.md" or local.startswith("docs/ai/"):
            return True, None
        # Match collect_repo_docs fallbacks for conventional layouts.
        local_roots = list(
            dict.fromkeys(
                [
                    *roots["adrs"],
                    *roots["contracts"],
                    *roots["gaps"],
                    "docs/adrs",
                    "docs/adr",
                    "docs/contracts",
                    "docs/contract",
                ]
            )
        )
        if _under_any(local, local_roots):
            return True, None
    return False, "markdown_outside_configured_doc_roots"


def explain_index_path(workspace: Path, path: str | Path) -> dict[str, Any]:
    """Separate current access and collector eligibility from the last manifest."""
    policy = load_index_policy(workspace)
    decision = policy.explain(path)
    payload = decision.as_dict()
    payload["note"] = (
        "IndexPolicy decides whether ContractMesh may read a path. "
        "collector_eligible describes the regular collectors. indexed_as and "
        "indexed_symbols reflect the last index, which may be stale."
    )
    if not decision.allowed:
        payload["indexed_as"] = None
        payload["why_not_indexed"] = f"blocked_by_policy:{decision.reason}"
        return payload

    rel = decision.path
    exclusion = _collector_exclusion(workspace, policy, rel)
    payload["collector_eligible"] = exclusion is None
    payload["indexed_as"] = None
    payload["why_not_indexed"] = exclusion
    index = workspace_layout(workspace).manifest_path
    try:
        manifest = json.loads(index.read_text(encoding="utf-8"))
        docs = manifest["documents"]
        if not isinstance(docs, list) or not all(
            isinstance(d, dict) and isinstance(d.get("path"), str) and isinstance(d.get("kind"), str)
            for d in docs
        ):
            raise ValueError("invalid document list")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        missing = isinstance(exc, FileNotFoundError)
        payload["index_state"] = "missing" if missing else "unreadable"
        if not missing or exclusion is None:
            payload["why_not_indexed"] = "index_missing" if missing else "index_unreadable"
        return payload

    matches = [d for d in docs if d.get("path") == rel]
    payload["index_generated_at"] = manifest.get("generated_at")
    payload["index_state"] = "present" if matches else "absent"
    payload["indexed_symbols"] = sorted({d["symbol"] for d in matches if isinstance(d.get("symbol"), str)})
    if not matches:
        if payload["collector_eligible"]:
            payload["why_not_indexed"] = "absent_from_last_index"
        return payload

    kind = matches[0].get("kind")
    if kind == "change_spec":
        payload["indexed_as"] = kind
        if exclusion is None:
            payload.update(change_spec=matches[0]["change_spec"], trust_level="proposed", source_type=kind)
    elif kind in ("code_anchor", "test_anchor", "openapi_spec"):
        payload["indexed_as"] = kind
    else:
        payload.update(indexed_as="markdown_doc", doc_kind=kind)
    payload["why_not_indexed"] = None
    symbols = sorted({d["symbol"] for d in matches if d.get("discovery") == "document_reference"
                      and isinstance(d.get("symbol"), str)})
    if symbols:
        payload.update(discovery="document_reference", referenced_symbols=symbols)
    return payload


def _collector_exclusion(workspace: Path, policy: IndexPolicy, rel: str) -> str | None:
    """Return why the path falls outside the regular collector patterns, if applicable."""
    abs_path = workspace / rel
    suffix = abs_path.suffix.lower()
    name = abs_path.name.lower()
    if suffix == ".md":
        manifest = load_workspace_manifest(workspace)
        spec = change_specs.identify(rel, policy)
        if spec:
            if spec["provider"] not in manifest["index"].get("spec_driven", []):
                return "spec_provider_disabled"
            if not change_specs.can_enter(workspace, Path(rel).parent, policy) or abs_path.is_symlink():
                return "spec_path_excluded_or_symlinked"
            return None
        if change_specs.reserved(rel, policy):
            return "outside_active_change_specs"
        roots = manifest_doc_roots(manifest)
        return _markdown_would_be_indexed(rel=rel, roots=roots, policy=policy)[1]
    if name in CONFIG_BASENAMES:
        return "config_boundary_only — allowlisted for review, not a search document or code anchor"
    if name in {b.lower() for b in OPENAPI_BASENAMES}:
        return None
    if suffix == ".sql" or "prisma/" in rel.lower():
        return "no_sql_or_prisma_collector"
    if suffix == ".php":
        return "no_documented_php_type_in_last_index"

    _, repo_path = policy.resolve_repo(rel)
    repo_path = repo_path or "."
    if suffix in {".ts", ".tsx"}:
        collected = collect_ts_sources(workspace, repo_path)
        collected += collect_ts_tests(workspace, repo_path)
        why = (
            "typescript_not_in_curated_patterns — anchors collect */src files matching "
            "patterns such as *Service.ts, *Page.tsx, *Store.ts, *-router.ts, "
            "*-repository.ts, *-middleware.ts, config.ts, src/<module>/index.ts, "
            "system/types/**, global/types/** (not every .ts file)"
        )
    elif suffix == ".vue":
        collected = collect_vue_sources(workspace, repo_path) if abs_path.stem[:1].isupper() else []
        why = (
            "vue_not_in_curated_patterns — anchors collect PascalCase SFCs under "
            "src/views/**, src/components/**, src/system/components/**, and "
            "src/global/components/**"
        )
    elif suffix == ".py":
        roots = load_workspace_manifest(workspace)["index"].get("python_roots", [])
        sources, tests = extra_python_files(workspace, repo_path, roots, policy)
        collected = collect_python_sources(workspace, repo_path) + sources + tests
        collected += collect_python_tests(workspace, repo_path)
        why = (
            "python_outside_collector_layouts — Python anchors come from "
            "src/**/*.py, top-level *.py, tests/** and configured index.python_roots"
        )
    elif suffix in {".java", ".kt"}:
        collected = collect_java_sources(workspace, repo_path, policy)
        collected += collect_java_tests(workspace, repo_path, policy)
        why = (
            "java_outside_collector_layouts — Java/Kotlin anchors come from "
            "src/main/java|kotlin and test trees with curated path/name hints"
        )
    elif suffix == ".go":
        collected = collect_go_sources(workspace, repo_path, policy)
        collected += collect_go_tests(workspace, repo_path, policy)
        why = "go_outside_collector_layouts — Go anchors come from internal/ and cmd/"
    else:
        return "no_collector_for_file_type"
    target = abs_path.resolve()
    return None if any(p.resolve() == target for p in collected) else why
