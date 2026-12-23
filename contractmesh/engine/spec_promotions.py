"""Read-only post-merge suggestions for durable knowledge, never automatic promotion."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from .change_specs import can_enter
from .git_workspace_tools import GitCommandError, _run_git
from .index_policy import IndexPolicy, load_index_policy
from .spec_validation import _error, validate_change_spec


def _commit(root: Path, ref: str) -> str:
    if not ref or ref.startswith("-") or any(c in ref for c in ("\0", "\n", ":", "..")):
        raise ValueError("Expected a single Git commit or ref.")
    return _run_git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()


def _integration(root: Path, merge: str | None, base: str | None) -> dict:
    """Default to a merge's first parent. Never infer a merge from an ordinary HEAD."""
    head = _commit(root, "HEAD")
    tip = _commit(root, merge) if merge is not None else head
    if tip != head and _run_git(root, "merge-base", tip, head).strip() != tip:
        return _error("not_integrated", "The selected commit is outside the checked-out branch history.")
    parents = _run_git(root, "rev-list", "--parents", "-1", tip).split()[1:]
    if base is not None:
        before = _commit(root, base)
        if before == tip or _run_git(root, "merge-base", before, tip).strip() != before:
            return _error("invalid_base", "The base must be an earlier ancestor of the selected commit.")
        mode = "explicit_range"
    elif len(parents) >= 2:
        before, mode = parents[0], "merge_commit"
    elif merge is not None and parents:
        before, mode = parents[0], "single_commit"
    else:
        return _error("merge_required", "Select a merge or squash commit with --merge, or supply --base.")
    return {"commit": tip, "base": before, "head": head, "mode": mode}


def _root(workspace: Path, policy: IndexPolicy, path: str) -> Path:
    """A declared module may share the workspace repository or have its own Git history."""
    _, prefix = policy.resolve_repo(path)
    if prefix and prefix != ".":
        directory = Path(prefix)
        if not can_enter(workspace, directory, policy):
            raise ValueError("Invalid repository directory.")
        if (workspace / directory / ".git").exists():
            return workspace / directory
    return workspace


def _blobs(root: Path, commit: str, paths: list[str]) -> dict[str, str]:
    """Only look up literal, policy-checked paths. Do not expose the rest of the merge."""
    output = _run_git(root, "--literal-pathspecs", "ls-tree", "-z", commit, "--", *paths)
    result = {}
    for record in output.split("\0"):
        if record:
            metadata, path = record.split("\t", 1)
            mode, kind, oid = metadata.split()
            if mode.startswith("100") and kind == "blob":
                result[path] = oid
    return result


def _merge_evidence(workspace: Path, review: dict, merge: str | None, base: str | None) -> dict:
    policy = load_index_policy(workspace)
    code = {d["path"] for d in review["code_anchors"]}
    roots = {_root(workspace, policy, path) for path in code}
    if len(roots) != 1:
        return _error("multiple_repositories", "Review implementation targets from one Git repository at a time.")
    root = roots.pop()
    if not (root / ".git").exists():
        return _error("git_required", "Post-merge review needs local Git history for the implementation.")
    integration = _integration(root, merge, base)
    if "error" in integration:
        return integration

    # A workspace proposal may live in a different repository from the service.
    # Pin those sources to their own HEAD and report that distinction explicitly.
    grouped = defaultdict(dict)
    for key in ("artifacts", "code_anchors", "test_anchors", "contracts", "adrs", "known_gaps"):
        for item in review[key]:
            path = item["path"]
            repo = _root(workspace, policy, path)
            grouped[repo][(workspace / path).relative_to(repo).as_posix()] = path

    external = {}
    changed = set()
    tests = {d["path"] for d in review["test_anchors"]}
    for repo, mapping in grouped.items():
        paths = sorted(mapping)
        if repo == root:
            revision = integration["commit"]
        else:
            revision = _commit(repo, "HEAD")
            external[repo.relative_to(workspace).as_posix()] = revision
        after = _blobs(repo, revision, paths)
        if repo == root:
            before = _blobs(repo, integration["base"], paths)
            changed.update(mapping[p] for p in paths if p in after and before.get(p) != after[p])
        # A test suggested by preflight may have been added after the merge.
        # Only a test actually changed by this integration is evidence here.
        paths = [p for p in paths if mapping[p] not in tests or mapping[p] in changed]
        if not paths:
            continue
        # hash-object without -w is read-only. Avoid clean filters and local staging state.
        current = _run_git(repo, "hash-object", "--no-filters", "--", *paths).splitlines()
        if len(current) != len(paths) or any(after.get(p) != oid for p, oid in zip(paths, current)):
            return _error("snapshot_mismatch", "Indexed sources differ from the selected Git snapshot. "
                          "Check out the integrated revision and run contractmesh sync.")

    return {
        **integration, "repository": root.relative_to(workspace).as_posix(), "external_heads": external,
        "changed_implementation": sorted(changed & code),
        "unchanged_implementation": sorted(code - changed),
        "changed_tests": sorted(changed & tests),
        "changed_artifacts": sorted(changed & {d["path"] for d in review["artifacts"]}),
        "changed_knowledge": sorted(changed & {
            d["path"] for group in ("contracts", "adrs", "known_gaps") for d in review[group]
        }),
    }


def _actions(review: dict, git: dict) -> tuple[list[dict], list[dict]]:
    """Limit recommendations to named decisions, unique links and explicit gaps."""
    suggestions, actions = [], []
    cited = {did for r in review["references"] for did in r.get("doc_ids", [])}
    conflicts = review["potential_conflicts"]
    involved = {item["doc_id"] for finding in conflicts for item in finding["evidence"]}
    changed = set(git["changed_knowledge"])

    def add(kind: str, action: str, reason: str, target: dict | None = None) -> None:
        destination = actions if conflicts else suggestions
        destination.append({
            "kind": kind, "action": action, "reason": reason, "target": target,
            "trust_level": "suggestion", "requires_human_review": True,
        })

    contracts = [d for d in review["contracts"] if d["doc_id"] in cited | involved]
    if not contracts and len(review["contracts"]) == 1:
        contracts = review["contracts"]
    if not contracts and not conflicts:
        if review["contracts"]:
            add("contract", "select_contract", "Multiple contracts are linked. Identify the governing rule.")
        else:
            add("contract", "consider_contract", "Check whether the merged behavior needs a durable contract.")
    for doc in contracts:
        if doc["doc_id"] in involved:
            add("contract", "reconcile_contract", "Resolve the cited conflict before changing the rule.", doc)
        elif not conflicts and doc["path"] not in changed:
            add("contract", "review_contract", "Compare the proposed outcomes with the merged code and update "
                "the contract only for behavior intended to persist.", doc)
        if str((doc.get("owner") or {}).get("team") or "").strip().lower() in {"", "todo", "tbd"}:
            add("ownership", "identify_owner", "Confirm which team owns this contract.", doc)

    for doc in review["adrs"]:
        if doc["doc_id"] in involved or (doc["doc_id"] in cited and doc["path"] not in changed):
            add("adr", "review_decision", "Check whether the existing decision still applies or needs "
                "a superseding ADR.", doc)
    explicit = {r["value"] for r in review["references"] if r["kind"] == "gap_id" and r["status"] == "resolved"}
    for doc in review["known_gaps"]:
        ids = sorted(explicit.intersection(doc["known_gap_ids"]))
        if ids and doc["path"] not in changed:
            add("known_gap", "review_gap", "Verify the cited gaps before changing their status.",
                {**doc, "known_gap_ids": ids})
    if conflicts and not explicit:
        add("known_gap", "assess_gap", "If the discrepancy persists, check for an existing gap before "
            "recording the outstanding risk.")
    return suggestions, actions


def suggest_spec_promotions(workspace: Path, path: str, *, merge: str | None = None,
                            base: str | None = None) -> dict:
    """Suggest human review of durable outcomes, using only committed implementation evidence."""
    workspace = workspace.resolve()
    review = validate_change_spec(workspace, path, include_outcomes=True)
    if "error" in review:
        return review
    report = {k: review[k] for k in (
        "path", "scope", "provider", "feature", "trust_level", "outcomes", "risk",
        "pending_references", "skipped_symbols", "conflict_check", "potential_conflicts",
    )}
    report.update(suggestions=[], review_actions=[], requires_human_review=True, git=None)
    if not review["code_anchors"] or not review["outcomes"]:
        return {**report, "status": "no_targets"}
    try:
        git = _merge_evidence(workspace, review, merge, base)
    except GitCommandError:
        return _error("git_unavailable", "Check the repository, local history and commit references.")
    except (OSError, ValueError) as exc:
        return _error("invalid_input", str(exc))
    if "error" in git:
        return git
    report["git"] = git
    if not git["changed_implementation"]:
        return {**report, "status": "no_matching_changes"}
    if review["pending_references"] or review["skipped_symbols"] or git["unchanged_implementation"]:
        return {**report, "status": "incomplete_review"}
    suggestions, actions = _actions(review, git)
    status = "review_required" if suggestions else "no_suggestions"
    if actions:
        status = "needs_reconciliation"
    return {**report, "status": status, "suggestions": suggestions, "review_actions": actions}
