"""Pull request checks for local use, GitHub Actions and Bitbucket Pipelines."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from contractmesh.engine.pr_check import check_pull_request
from contractmesh.engine.pr_history import learn_from_reviews
from contractmesh.engine.pr_report import (
    assessment_summary, comparison_text, dependency_text, enforcement_text, markdown_report, rename_read_lines,
)
from contractmesh.engine.workspace_paths import find_workspace

from .pr_remote import PullRequests


def register_pr(sub) -> None:
    pr = sub.add_parser("pr", help="validate a pull request against the destination branch")
    commands = pr.add_subparsers(dest="pr_command", required=True)
    check = commands.add_parser(
        "check", allow_abbrev=False, help="evaluate a PR in an isolated index",
    )
    check.add_argument("--base", required=True, metavar="REF", help="destination commit or ref")
    check.add_argument("--head", default="HEAD", metavar="REF", help="PR checkout or merge preview (default HEAD)")
    check.add_argument("--repo", help="declared service with independent Git history under a trusted workspace")
    check.add_argument("--fail-on-conflict", action="store_true", help="also fail on potential quantitative conflicts")
    output = check.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="emit the full machine-readable report")
    output.add_argument("--markdown", action="store_true", help="preview a concise PR comment locally")
    agent = check.add_mutually_exclusive_group()
    agent.add_argument("--agent", action="store_true", help="include a JSON brief for your IDE agent")
    agent.add_argument("--agent-review", metavar="FILE", help="validate evidence assessments and findings (use - for stdin)")
    check.add_argument("--agent-page", type=int, metavar="N", help="select a page of the local review brief")
    check.add_argument("--publish", choices=("github", "bitbucket"), help="post or refresh a PR comment")
    check.add_argument("--repository", help="remote OWNER/REPO or WORKSPACE/SLUG")
    check.add_argument("--number", type=int, help="remote PR number")
    check.add_argument("--author", help="posting account's GitHub login or Bitbucket UUID")
    check.set_defaults(func=cmd_pr_check)

    learn = commands.add_parser("learn", help="suggest recurring rules from selected human reviews",
                                allow_abbrev=False)
    source = learn.add_mutually_exclusive_group(required=True)
    source.add_argument("--from-json", metavar="FILE", help="offline JSON export (use - for stdin)")
    source.add_argument("--provider", choices=("github", "bitbucket"), help="read reviews from this host")
    learn.add_argument("--repository", help="remote OWNER/REPO or WORKSPACE/SLUG")
    learn.add_argument("--number", type=int, action="append", help="PR number, repeat to select more")
    learn.add_argument("--reviewer", required=True, action="append", help="human login or UUID, repeatable")
    learn.add_argument("--repo", help="map service-relative paths into this workspace repository")
    learn.set_defaults(func=cmd_pr_learn)


def _root(args):
    return Path(args.workspace).resolve() if args.workspace else find_workspace() or Path.cwd()


def _input(name):
    if name == "-":
        text = sys.stdin.read(4_000_001)
    else:
        with Path(name).open(encoding="utf-8") as stream:
            text = stream.read(4_000_001)
    if len(text) > 4_000_000:
        raise ValueError("JSON input too large.")
    return json.loads(text)


def cmd_pr_learn(args: argparse.Namespace) -> int:
    try:
        if args.provider:
            remote = PullRequests(args.provider, args.repository)
            pulls = remote.history(args.number)
        else:
            if args.repository or args.number:
                raise ValueError("Use --repository and --number only with --provider.")
            pulls = _input(args.from_json)
        result = learn_from_reviews(_root(args), pulls, args.reviewer, args.repo)
        if args.provider:
            result.update(provider=args.provider, repository=args.repository)
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else "Cannot read review data."
        print(json.dumps({"error": {"code": "pr_learn_failed", "message": message}}))
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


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
            anchor = f"  {gap['anchor_reason']}" if gap.get("anchor_reason") else ""
            yield f"  Not assessed  {location}  {detail}{gap['reason']}{anchor}{source}"


def _lines(report: dict):
    if "error" in report:
        yield "Error  " + report["error"]["message"]
        return
    git = report["git"]
    yield f"ContractMesh PR  {report['status']}  {git['base'][:12]}...{git['head'][:12]}"
    yield f"Paths  {len(report['paths'])} in scope, {report['excluded_count']} excluded"
    if reasons := report.get("review_reasons"):
        yield "Review reasons  " + ", ".join(reasons)
    for reason, total in report["coverage"].get("excluded_by_reason", {}).items():
        yield f"  Excluded  {reason}  {total}"
    for reason, total in report["coverage"].get("agent_omissions", {}).items():
        yield f"  Agent omissions  {reason}  {total}"
    if anchors := report.get("local_anchors"):
        yield f"PR-local anchors (inferred)  {len(anchors)} files"
    yield from coverage_lines(report["coverage"])
    review = report.get("semantic_review", {})
    if summary := assessment_summary(review):
        yield summary
    for assessment in review.get("assessments", []):
        change, doc = assessment["change"], assessment["decision"]
        yield (f"  Evidence  {assessment['applicability']}  {change['side']} "
               f"{change['path']}:{change['line']}  destination {doc['path']}:{doc['line']}")
    for finding in review.get("findings", []):
        change, doc = finding["change"], finding["decision"]
        yield (f"Agent (advisory)  {finding['verdict']}  {change['side']} "
               f"{change['path']}:{change['line']}  destination {doc['path']}:{doc['line']}")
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
                   f"{comparison_text(item)} ({item['unit']})")
            for source in item["evidence"]:
                yield f"    Destination  {source['path']}:{source['line']}"
    for item in report.get("field_links", []):
        source = item["evidence"]
        yield (f"  Inferred field (advisory)  {item['path']}:{item['line']}  {item['field']}  {item['operation']}  "
               f"{source['path']}:{source['line']}  {source['trust_level']}")
    for item in report["code_limits"]:
        source = item["evidence"]
        state = "Potential conflict" if item["potential_conflict"] else "Compared"
        label = f"{item['clamp']} inlined {item['name']}" if "clamp" in item else item["name"]
        yield (f"  {state}  {item['path']}:{item['line']}  {label}  "
               f"{item['previous']} -> {item['value']}{dependency_text(item)}  {source['path']}:{source['line']}")
    for item in report.get("limit_enforcement", []):
        source = item["evidence"]
        state = "Potential conflict" if item["potential_conflict"] else "Compared"
        yield (f"  {state}  {item['path']}:{item['line']}  {item['name']}  "
               f"{enforcement_text(item)}  {source['path']}:{source['line']}")
    for item in report.get("inferred_renames", []):
        source = item["evidence"]
        risk = "possible conflict" if item["potential_conflict"] else "verify binding"
        lines = rename_read_lines(item)
        yield (f"  Inferred rename ({risk})  {item['path']}:{item['line']}  "
               f"{item['name']} -> {item['new_name']}  {item['previous']} -> {item['value']}  "
               f"reads at {lines}  destination {source['path']}:{source['line']}")
    if report["coverage"]["status"] == "not_assessed":
        yield "No applicable checks established compliance. Review coverage manually."


def cmd_pr_check(args: argparse.Namespace) -> int:
    try:
        if args.agent_page is not None and not args.agent and args.agent_review is None:
            raise ValueError("Use --agent-page with --agent or --agent-review.")
        if args.agent and (args.markdown or args.publish):
            raise ValueError("The agent brief is local JSON only.")
        if not args.publish and any(v is not None for v in (args.repository, args.number, args.author)):
            raise ValueError("Remote comment options require --publish.")
        feedback = _input(args.agent_review) if args.agent_review is not None else None
        if args.agent_review is not None and not isinstance(feedback, dict):
            raise ValueError("Expected a JSON review object.")
        result = check_pull_request(_root(args), args.base, head=args.head, repo=args.repo,
                                    fail_on_conflict=args.fail_on_conflict, agent=args.agent, feedback=feedback,
                                    agent_page=1 if args.agent_page is None else args.agent_page)
        if args.publish and "error" not in result:
            remote = PullRequests(args.publish, args.repository)
            result["publication"] = remote.publish(args.number, args.author, result["git"], markdown_report(result))
            print(f"ContractMesh comment {result['publication']}", file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else "Cannot read review or publish comment."
        result = {"status": "error", "error": {"code": "pr_check_failed", "message": message}}
    if args.json or args.agent:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.markdown:
        print(markdown_report(result), end="")
    else:
        for line in _lines(result):
            # Paths and document IDs are data, never CI runner commands.
            printable = "".join(ch if ch.isprintable() else " " for ch in line)
            print("  " + printable.replace("::", ": :").replace("##[", "# ["))
    return {"blocked": 1, "error": 2}.get(result["status"], 0)
