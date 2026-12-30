"""Task context, agent review packets and explicit offline decision records."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from contractmesh.engine.decisions import import_reference, record_decision
from contractmesh.engine.intent_review import review_intent
from contractmesh.engine.preflight_change import preflight_change
from contractmesh.engine.workspace_paths import require_workspace
from contractmesh.engine.workspace_search import load_index


def register_intent(sub):
    parser = sub.add_parser("intent", allow_abbrev=False, help="recover decision context before planning or review an edit")
    parser.add_argument("--task", default="", help="describe the request before files are known")
    parser.add_argument("--category", default="", help="configured category such as positioning")
    parser.add_argument("--path", action="append", default=[], help="workspace-relative file, repeatable")
    parser.add_argument("--symbol", action="append", default=[], help="target symbol, repeatable")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", help="proposed plan text, or - for stdin")
    mode.add_argument("--plan-review", help="JSON with preflight, plan and cited assessments, or - for stdin")
    mode.add_argument("--draft", help="standalone text to assess, or - for stdin (does not read a path)")
    mode.add_argument("--after", action="store_true", help="read actual files from the working tree")
    parser.add_argument("--baseline", help="compare decisions with a plan packet's baseline")
    parser.add_argument("--feedback", help="agent assessment JSON file, or - for stdin")
    parser.add_argument("--fail-on-review", action="store_true", help="exit 1 for unresolved or conflicting reviews")
    parser.set_defaults(func=run_intent)

    record = sub.add_parser("decision", allow_abbrev=False, help="preview a human approval record (offline)")
    record.add_argument("--contract", required=True)
    record.add_argument("--approver", required=True)
    record.add_argument("--date", required=True, help="date of human approval, YYYY-MM-DD")
    record.add_argument("--reason", required=True)
    record.add_argument("--adr", action="append", default=[], help="linked accepted ADR ID")
    record.add_argument("--reference", action="append", default=[], help="HTTPS ticket, review or decision URL")
    record.add_argument("--from-json", action="append", default=[], help="GitHub issue/PR, Bitbucket PR or Jira issue export")
    record.add_argument("--write", action="store_true", help="append the declaration to the versioned log")
    record.set_defaults(func=run_decision)


def _read(name):
    return sys.stdin.read() if name == "-" else Path(name).read_text(encoding="utf-8")


def run_intent(args):
    root = require_workspace()
    try:
        index = load_index(root)
        options = dict(task=args.task, category=args.category, paths=args.path, symbols=args.symbol)
        if args.after or args.plan is not None or args.draft is not None or args.plan_review is not None:
            if args.plan_review is not None and args.feedback is not None:
                raise ValueError("Use --plan-review without --feedback")
            if args.feedback == "-" and "-" in (args.plan, args.draft):
                raise ValueError("Cannot read plan and feedback from the same stdin")
            plan = sys.stdin.read() if args.plan == "-" else args.plan
            draft = sys.stdin.read() if args.draft == "-" else args.draft
            feedback = json.loads(_read(args.feedback)) if args.feedback else None
            inline = json.loads(_read(args.plan_review)) if args.plan_review is not None else None
            if args.plan_review is not None and not isinstance(inline, dict):
                raise ValueError("Expected a JSON object for --plan-review")
            result = review_intent(root, *index, **options, plan=plan, draft=draft, baseline=args.baseline,
                                   feedback=feedback, plan_review=inline)
        else:
            if args.feedback or args.baseline or args.fail_on_review:
                raise ValueError("Select --plan, --draft or --after for review options")
            result, error = preflight_change(root, *index, **options)
            if error:
                raise ValueError(error)
    except (OSError, ValueError) as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(args.fail_on_review and (result["status"] != "agent_aligned" or bool(result["unassessed_paths"])))


def run_decision(args):
    root = require_workspace()
    try:
        links = [import_reference(json.loads(_read(name))) for name in args.from_json]
        record = record_decision(root, *load_index(root), cid=args.contract, approver=args.approver,
                                 approved_on=args.date, reason=args.reason, references=args.reference + links,
                                 adr_ids=args.adr, write=args.write)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 2
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0
