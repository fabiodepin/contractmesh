"""Pull request checks for local use, GitHub Actions and Bitbucket Pipelines."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from contractmesh.engine.pr_check import check_pull_request


def register_pr(sub) -> None:
    pr = sub.add_parser("pr", help="validate a pull request against the destination branch")
    check = pr.add_subparsers(dest="pr_command", required=True).add_parser(
        "check", help="evaluate contracts, obligations and changed proposals in an isolated index",
    )
    check.add_argument("--base", required=True, metavar="REF", help="destination commit or ref")
    check.add_argument("--head", default="HEAD", metavar="REF", help="PR checkout or merge preview (default HEAD)")
    check.add_argument("--repo", help="declared service with independent Git history under a trusted workspace")
    check.add_argument("--fail-on-conflict", action="store_true", help="also fail on potential quantitative conflicts")
    check.add_argument("--json", action="store_true", help="emit the full machine-readable report")
    check.set_defaults(func=cmd_pr_check)


def coverage_lines(coverage: dict):
    yield (f"Coverage  {coverage['status']}  {coverage['checked_paths']}/{coverage['total_paths']} "
           "in-scope paths with at least one check")
    for row in coverage["paths"]:
        path = row["path"]
        for gap in row["gaps"]:
            location = f"{path}:{gap['line']}" if gap.get("line") else path
            subject = gap.get("name") or gap.get("unit") or gap.get("obligation_id")
            evidence = gap.get("evidence")
            source = f"  {evidence['path']}:{evidence['line']}" if evidence else ""
            detail = f"{subject}  " if subject else ""
            yield f"  Not assessed  {location}  {detail}{gap['reason']}{source}"


def _lines(report: dict):
    if "error" in report:
        yield "Error  " + report["error"]["message"]
        return
    git = report["git"]
    yield f"ContractMesh PR  {report['status']}  {git['base'][:12]}...{git['head'][:12]}"
    yield f"Paths  {len(report['paths'])} in scope, {report['excluded_count']} excluded"
    yield from coverage_lines(report["coverage"])
    completion = report["completion"]
    yield f"Obligations  {completion['applicable_obligations']}  {completion['verification']}"
    for item in completion["obligations"]:
        if item["status"] != "passed":
            yield f"  {item['id']}  {item['status']} ({item['severity']})"
            for source in item["evidence"]:
                if source["type"] != "reference_found":
                    yield f"    {source['path']}  {source['type']}  {source.get('expected', '')}"
    for path in report["decision_changes"]:
        yield f"Review changes against the destination version of {path}"
    for doc in report["documentation_impact"]["documents"]:
        if doc.get("path"):
            yield f"Review linked document  {doc['path']}"
    for binding in report["documentation_impact"]["required_reviews"]:
        yield f"Required review  {binding['contract_id']}  {binding['section']}"
    yield f"Quantitative checks  {report['comparisons']} comparisons, {report['potential_conflicts']} potential conflicts"
    for path in report["unindexed_proposals"]:
        yield f"  Proposal outside the index (removed or disabled)  {path}"
    for spec in report["proposals"]:
        yield (f"  {spec['scope']}  {spec['conflict_check']['status']}  "
               f"risk {spec['risk'] or 'unassessed'}  pending references {spec['pending_references']}")
        for item in spec["potential_conflicts"]:
            loc = item["proposal"][0]
            yield (f"    {loc['path']}:{loc['line']}  {item['rule']}  "
                   f"{item['proposed']} {item['operator']} {item['limit']} ({item['unit']})")
            for source in item["evidence"]:
                yield f"    Destination  {source['path']}:{source['line']}"
    for item in report["code_limits"]:
        source = item["evidence"]
        state = "Potential conflict" if item["potential_conflict"] else "Compared"
        yield (f"  {state}  {item['path']}:{item['line']}  {item['name']}  "
               f"{item['previous']} -> {item['value']}  {source['path']}:{source['line']}")
    if report["coverage"]["status"] == "not_assessed":
        yield "No applicable checks established compliance. Review coverage manually."


def cmd_pr_check(args: argparse.Namespace) -> int:
    # Resolve the checkout independently of any configuration removed by the PR.
    from contractmesh.engine.workspace_paths import find_workspace

    root = Path(args.workspace).resolve() if args.workspace else find_workspace() or Path.cwd()
    result = check_pull_request(root, args.base, head=args.head, repo=args.repo,
                                fail_on_conflict=args.fail_on_conflict)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for line in _lines(result):
            # Paths and document IDs are data, never CI runner commands.
            printable = "".join(ch if ch.isprintable() else " " for ch in line)
            print("  " + printable.replace("::", ": :").replace("##[", "# ["))
    return {"blocked": 1, "error": 2}.get(result["status"], 0)
