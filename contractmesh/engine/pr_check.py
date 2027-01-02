"""Evaluate a PR with the destination's contracts and an isolated index."""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import NamedTuple

from .change_bindings import ChangeBindingsError, load_binding_registry, resolve_change_bindings
from .change_specs import identify
from .check_coverage import CheckCoverage
from .documentation_impact import compute_documentation_impact
from .git_workspace_tools import GitCommandError
from .index_policy import load_index_policy
from .limit_enforcement import changed_return_reads, check_inline, check_return, enforcement_changes
from .limit_renames import infer_rename
from .limit_values import inlined_java_limit, python_module_limits, resolved_assignments
from .obligations import CompletionCheckError, WorkspaceState, completion_check, load_workspace_state
from .obligations.registry_loader import load_obligation_registry
from .pr_anchors import local_anchors
from .pr_diagnostics import DecisionIndex
from .pr_fields import field_links
from .pr_snapshot import Snapshot, build_snapshot
from .pr_semantic import review_packet, validate_feedback
from .referenced_anchors import masked_lines
from .spec_conflicts import decision_lines, decision_scopes, is_authority, violates_bound
from .spec_validation import validate_change_spec
from .workspace_manifest import load_workspace_manifest, repo_specs
from .workspace_search import load_index


class _Skipped(NamedTuple):
    reason: str
    line: int
    expressions: tuple[str, ...]


def _literals(path: str, text: str, *, skipped: dict[str, _Skipped] | None = None,
              dependencies: dict | None = None) -> dict:
    """Read complete integer limits and retain gaps for ambiguous values."""
    values = defaultdict(list)
    lines = masked_lines(path, text)
    for entry in resolved_assignments(path, lines, source=text):
        values[entry.name].append(entry)
    # A single function-local const can replace a removed module name in
    # the file-wide list without ever reaching the original return.
    local_lines = set()
    if values and path.endswith(".ts"):
        depth = 0
        for number, code in enumerate(lines, 1):
            if depth and re.match(r"\s*const\s+", code):
                local_lines.add(number)
            depth += code.count("{") - code.count("}")
    literals = python_module_limits(text, values) if path.endswith(".py") else {}
    for name, entries in values.items():
        if name in literals:
            continue
        value, line = entries[0].value, entries[0].lines[0]
        if len(entries) == 1 and line in local_lines:
            if skipped is not None:
                skipped[name] = _Skipped("unsupported_scope", line, (entries[0].expression,))
        elif len(entries) == 1 and value is not None:
            literals[name] = (value, line)
            if dependencies is not None and entries[0].dependencies:
                dependencies[name] = [{"name": ref, "line": n} for ref, n in entries[0].dependencies]
        elif skipped is not None:
            reason = "multiple_assignments" if len(entries) > 1 else "unsupported_expression"
            skipped[name] = _Skipped(reason, line, tuple(e.expression for e in entries))
    return literals


_INPUT_DOMAIN = re.compile(r"\b(?:inputs|requests)\s+(?:range|are\s+integers)\s+from\b")
_ENDPOINTS = re.compile(r"\s+([0-9]{1,9})\s+to\s+([0-9]{1,9})\.?")


def _input_ranges(text: str) -> dict:
    """Keep an unreadable domain distinct from a section with no declared range."""
    sections = {}
    ranges = defaultdict(dict)
    for line, source, section in decision_lines(text):
        sections[source["line"]] = section
        for sentence in re.split(r"(?<=\.)\s+", line):
            prefix = _INPUT_DOMAIN.search(sentence)
            if not prefix:
                continue
            match = _ENDPOINTS.fullmatch(sentence, prefix.end()) if prefix.start() == 0 else None
            bounds = (int(match[1]), int(match[2])) if match else None
            if bounds and bounds[0] > bounds[1]:
                bounds = None
            ranges[section].setdefault(bounds, source["line"])
    return {line: ranges[section] for line, section in sections.items() if section in ranges}


def _code_limits(workspace: Path, documents: list[dict], previous: dict[str, str],
                 coverage: CheckCoverage, index: DecisionIndex | None = None) -> tuple[list[dict], list[dict], list[dict]]:
    """Compare declarations and changes to their enforcement independently."""
    index = index or DecisionIndex(workspace, documents)
    by_id = index.documents
    links = defaultdict(lambda: defaultdict(set))
    for doc in documents:
        if doc["kind"] == "code_anchor" and doc["path"] in previous:
            for doc_id in doc.get("related_doc_ids", []):
                links[doc["path"]][doc_id].add(doc.get("symbol"))
    comparisons = []
    enforcement = []
    renames = []
    for path in sorted(links):
        baseline_gaps = {}
        baseline_deps, deps = {}, {}
        old = _literals(path, previous[path], skipped=baseline_gaps, dependencies=baseline_deps)
        skipped = {}
        current = (workspace / path).read_text(encoding="utf-8", errors="replace")
        new = _literals(path, current, skipped=skipped, dependencies=deps)
        changed = {k for k in old if k not in new or old[k][0] != new[k][0]}
        changed.update(k for k, gap in baseline_gaps.items()
                       if k not in skipped or gap.expressions != skipped[k].expressions)
        inline = inlined_java_limit(path, previous[path], current, old)
        if inline and changed and changed != {inline["name"]}:
            inline = None
        if inline:
            changed.add(inline["name"])
        uses = enforcement_changes(path, previous[path], current, old, new)
        # A proven local shadow changes the return, not the module declaration.
        changed.difference_update(name for name, use in uses.items() if use.get("binding_scope") == "local")
        if inline:
            # The literal replacement already has a comparison and an exact return line.
            uses.pop(inline["name"], None)
        # An unchanged constant can still have a changed, unsupported return.
        unchecked = old.keys() - changed - uses.keys()
        uses.update(changed_return_reads(path, previous[path], current, unchecked))
        index.changed_limits[path] = changed | uses.keys()
        if not changed and not uses:
            continue
        rename = None
        rename_checked = False
        for doc_id in sorted(links[path]):
            doc = by_id.get(doc_id)
            if not doc or not is_authority(doc):
                continue
            ranges = _input_ranges(index.text(doc_id)) if uses or inline else {}
            for rule, source, names in index.bounds(doc_id):
                if len(names) != 1:
                    continue
                name = names[0]
                use = uses.get(name)
                if use and (rule.rule != "upper_bound" or use["owner"] not in links[path][doc_id]):
                    use = None
                if name not in changed and not use:
                    continue
                if inline and (inline["name"] != name or inline["rule"] != rule.rule
                               or inline["owner"] not in links[path][doc_id]):
                    continue
                evidence = {"path": doc["path"], "line": source["line"],
                            "doc_id": doc_id, "trust_level": doc["trust_level"]}
                if name in baseline_gaps:
                    gap = baseline_gaps[name]
                    coverage.skipped(path, "unsupported_baseline", name=name, baseline_reason=gap.reason,
                                     baseline_line=gap.line, evidence=evidence)
                    continue
                if old[name][0] != rule.value:
                    coverage.skipped(path, "baseline_mismatch", name=name, evidence=evidence)
                    continue
                if inline:
                    result = check_inline(inline, rule.value, ranges.get(source["line"], {}))
                    if "potential_conflict" not in result:
                        coverage.skipped(path, "unsupported_enforcement", evidence=evidence, **result)
                    else:
                        coverage.checked(path, "code_limit")
                        comparisons.append({"path": path, "previous": old[name][0], "limit": rule.value,
                                            "unit": rule.unit, "evidence": evidence, **result})
                    continue
                if use:
                    if "return_check" in use:
                        use = check_return(use, rule.value, ranges.get(source["line"], {}))
                    details = {"name": name, "evidence": evidence, **use}
                    if "potential_conflict" not in use:
                        coverage.skipped(path, "unsupported_enforcement", **details)
                    else:
                        coverage.checked(path, "limit_enforcement")
                        enforcement.append({"path": path, "rule": rule.rule, "limit": rule.value,
                                            "unit": rule.unit, **details})
                if name not in changed:
                    continue
                if name not in new and name not in skipped and not rename_checked:
                    rename = infer_rename(path, previous[path], current, old, new, baseline_gaps, skipped)
                    rename_checked = True
                if (rename and rename["name"] == name
                        and ("owner" not in rename or
                             (rule.rule == "upper_bound" and rename["owner"] in links[path][doc_id]))):
                    renames.append({
                        **rename, "rule": rule.rule, "limit": rule.value, "unit": rule.unit,
                        "potential_conflict": violates_bound(rule.rule, rename["value"], rule.value),
                        "evidence": evidence,
                    })
                    coverage.skipped(path, "inferred_rename", name=name, line=rename["line"], evidence=evidence)
                    continue
                if name not in new:
                    gap = skipped.get(name)
                    coverage.skipped(path, gap.reason if gap else "removed_or_renamed", name=name,
                                     line=gap.line if gap else None, evidence=evidence)
                    continue
                value, line = new[name]
                coverage.checked(path, "code_limit")
                comparisons.append({
                    "path": path, "line": line, "name": name, "previous": old[name][0], "value": value,
                    **({"baseline_dependencies": baseline_deps[name]} if name in baseline_deps else {}),
                    **({"dependencies": deps[name]} if name in deps else {}),
                    "rule": rule.rule, "limit": rule.value, "unit": rule.unit,
                    "potential_conflict": violates_bound(rule.rule, value, rule.value),
                    "evidence": evidence,
                })
    return comparisons, renames, enforcement


def _specs(workspace: Path, documents: list[dict], changed: set[str], links: dict | None) -> list[dict]:
    """Validate each affected proposal once, even if a PR edits multiple artifacts."""
    scopes = {}
    for doc in documents:
        if doc["kind"] == "change_spec" and doc["path"] in changed:
            scopes.setdefault(doc["change_spec"]["scope"], doc["path"])
    results = []
    for scope in sorted(scopes):
        review = validate_change_spec(workspace, scopes[scope])
        if "error" in review:
            raise ValueError("Could not validate an indexed proposal.")
        if links is not None:
            files = [d for d in documents if d["kind"] == "change_spec"
                     and d["change_spec"]["scope"] == scope]
            decisions = {s["doc_id"] for s in review["contracts"] + review["adrs"] if s.get("doc_id")}
            links.update(decision_scopes(files, review["references"], decisions))
        results.append({k: review[k] for k in (
            "provider", "scope", "status", "risk", "pending_references", "skipped_symbols",
            "conflict_check", "potential_conflicts", "coverage",
        )})
    return results


def _evaluate(workspace: Path, snapshot: Snapshot, fail_on_conflict: bool,
              agent_root: Path | None = None, feedback: dict | None = None, agent_page: int = 1) -> dict:
    config = load_workspace_manifest(workspace)
    policy = load_index_policy(workspace, config)
    registry = load_obligation_registry(workspace / snapshot.prefix, config, policy=policy)
    # Obligations in an independent service repository use service-relative paths.
    paths = [p.removeprefix(snapshot.prefix) for p in snapshot.changed]
    state = WorkspaceState(files={})
    if registry.obligations:
        files = load_workspace_state(workspace, policy=policy).files
        state = WorkspaceState(files={k.removeprefix(snapshot.prefix): v for k, v in files.items()
                                      if k.startswith(snapshot.prefix)})
    completion = completion_check(paths, registry=registry, workspace=state).as_dict()
    bindings = resolve_change_bindings(
        registry=load_binding_registry(workspace / snapshot.prefix, config),
        paths_changed=paths, policy=None if snapshot.prefix else policy,
    )

    # Never put PR files on Python's import path. Only the installed engine runs.
    subprocess.run(
        [sys.executable, "-I", "-m", "contractmesh.engine.build_search_index",
         str(workspace), ",".join(repo_specs(config))],
        cwd=workspace, capture_output=True, check=True,
    )
    index, _ = load_index(workspace)
    docs = index["documents"]
    links = {} if agent_root else None
    specs = _specs(workspace, docs, set(snapshot.changed), links)
    indexed = {d["path"] for d in docs if d["kind"] == "change_spec"}
    skipped = [p for p in snapshot.changed if p not in indexed and identify(p, policy)]
    coverage = CheckCoverage(snapshot.changed)
    coverage.merge(completion["coverage"], snapshot.prefix)
    for spec in specs:
        coverage.merge(spec["coverage"])
    for path in skipped:
        coverage.skipped(path, "unindexed_proposal")
    decisions = DecisionIndex(workspace, docs)
    limits, renames, enforcement = _code_limits(workspace, docs, snapshot.previous_code, coverage, decisions)
    assessed = coverage.report()
    local_anchors(decisions, snapshot, policy)
    decisions.annotate(snapshot, assessed)
    impact = compute_documentation_impact(manifest=index, changed_paths=snapshot.changed, bindings=bindings)
    checks = limits + enforcement
    conflicts = sum(len(s["potential_conflicts"]) for s in specs) + sum(c["potential_conflict"] for c in checks)
    comparisons = len(checks) + sum(s["conflict_check"]["comparisons"] for s in specs)
    reasons = [reason for reason, applies in (
        ("obligation", any(o["status"] != "passed" for o in completion["obligations"])),
        ("potential_conflict", conflicts), ("inferred_rename", renames),
        ("unindexed_proposal", skipped), ("required_review", impact["required_reviews"]),
        ("decision_change", snapshot.decision_changes), ("proposal", any(s["status"] != "review" for s in specs)),
        ("partial_coverage", assessed["status"] == "partial"),
    ) if applies]
    if completion["status"] == "blocked" or (fail_on_conflict and conflicts):
        status = "blocked"
    elif reasons:
        status = "review"
    elif assessed["status"] == "not_assessed":
        status = "not_assessed"
    else:
        status = "passed"
    report = {
        "status": status, "review_reasons": reasons, "git": snapshot.revisions, "paths": snapshot.changed,
        "excluded_count": snapshot.excluded, "decision_changes": snapshot.decision_changes,
        "completion": completion, "documentation_impact": impact, "proposals": specs,
        "unindexed_proposals": skipped,
        "field_links": list(field_links(decisions, snapshot.previous_code, policy)),
        "local_anchors": list(decisions.local.values()),
        "code_limits": limits, "inferred_renames": renames, "limit_enforcement": enforcement,
        "comparisons": comparisons, "potential_conflicts": conflicts,
        "coverage": assessed, "fail_on_conflict": fail_on_conflict,
    }
    if agent_root:
        packet = review_packet(agent_root, workspace, snapshot, docs, links, report,
                               edges=index.get("structural_edges", []), policy=policy, page=agent_page)
        review = packet if feedback is None else validate_feedback(packet, feedback)
        assessed["agent_omissions"] = dict(Counter(row["reason"] for row in packet["skipped"]))
        report["semantic_review"] = review
        if review["status"] == "review":
            reasons.append("agent_opinion")
            if status != "blocked":
                report["status"] = "review"
    return report


def check_pull_request(workspace: Path, base: str, *, head: str = "HEAD", repo: str | None = None,
                       fail_on_conflict: bool = False, agent: bool = False, feedback: dict | None = None,
                       agent_page: int = 1) -> dict:
    """Read committed Git objects, without modifying the checkout or its normal index."""
    try:
        if type(agent_page) is not int or agent_page < 1:
            raise ValueError("Agent page must be a positive integer.")
        if agent_page != 1 and not agent and feedback is None:
            raise ValueError("Use --agent-page with --agent or --agent-review.")
        with tempfile.TemporaryDirectory(prefix="contractmesh-pr-") as tmp:
            dest = Path(tmp).resolve()
            snapshot = build_snapshot(workspace.resolve(), dest, base, head, repo)
            agent_root = workspace.resolve() if agent or feedback is not None else None
            return _evaluate(dest, snapshot, fail_on_conflict, agent_root, feedback, agent_page)
    except GitCommandError:
        message = "Cannot resolve the PR range. Check both commit IDs and fetch the full history."
    except (CompletionCheckError, ChangeBindingsError) as exc:
        message = exc.message
    except subprocess.CalledProcessError:
        message = "Temporary index build failed. Check the installed package and destination configuration."
    except (ValueError, OSError, KeyError) as exc:
        message = str(exc)
    return {"status": "error", "error": {"code": "pr_check_failed", "message": message}}
