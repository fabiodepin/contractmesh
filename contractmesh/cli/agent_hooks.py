"""Local agent hooks. Read one event and emit only the client response."""
from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

from contractmesh.cli import client_hooks
from contractmesh.cli.mcp_config import cli_executable
from contractmesh.engine import hook_feedback
from contractmesh.engine.agent_hooks import REFRESH, Guidance, HookTurn, _limited
from contractmesh.engine.shell_writes import shell_writes
from contractmesh.engine.workspace_paths import require_workspace

REVIEW_TOOL = "^mcp__.+__review_intent$"


def register_agent_hooks(sub):
    parser = sub.add_parser("agent-hooks", help="supply local decisions to coding agents before edits")
    commands = parser.add_subparsers(required=True)
    for client in hook_feedback.CLIENTS:
        hook = commands.add_parser(client, allow_abbrev=False)
        hook.add_argument("--print-config", action="store_true", help="print settings without installing them")
        hook.add_argument("--guard", action="store_true", help="pause recognized writes for decision review")
        hook.add_argument("--record", action="store_true", help="record local counters and anonymous pause IDs")
        hook.set_defaults(client=client, func=run_hook)
    stats = commands.add_parser("stats")
    stats.add_argument("--days", type=int, default=7)
    stats.add_argument("--json", action="store_true")
    stats.set_defaults(func=show_stats)
    label = commands.add_parser("feedback")
    label.add_argument("id")
    label.add_argument("label", choices=hook_feedback.LABELS)
    label.set_defaults(func=feedback)


def show_stats(args):
    try:
        report = hook_feedback.statistics(require_workspace(), args.days)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report))
        return 0
    print(f"Local hook activity | {args.days} days (UTC)")
    for key in ("tasks", "matched", "unavailable", "interruptions"):
        print(f"{key:16}{report[key]}")
    for key, count in report["feedback"].items():
        print(f"  {key:14}{count}")
    for pause in report["pauses"]:
        print("{day}  {client}  {id}  {label}".format(**pause))
    return 0


def feedback(args):
    try:
        hook_feedback.annotate(require_workspace(), args.id, args.label)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print("Local feedback saved.")
    return 0


def hook_config(workspace, executable, client, guard=False, record=False):
    if os.name == "nt":
        raise ValueError("Automatic command quoting requires a POSIX shell")
    argv = [str(executable), "--workspace", str(workspace), "agent-hooks", client]
    if guard:
        argv.append("--guard")
    if record:
        argv.append("--record")
    command = shlex.join(argv)
    if client == "cursor":
        return {"version": 1, "hooks": {name: [{"command": command, "timeout": 10}]
                for name in ("sessionStart", "beforeSubmitPrompt", "preToolUse", "postToolUse")}}
    hook = {"type": "command", "command": command, "timeout": 10}
    writes = "apply_patch" if client == "codex" else "Edit|Write|MultiEdit|NotebookEdit"
    return {"hooks": {
        "UserPromptSubmit": [{"hooks": [hook]}],
        "PreToolUse": [{"matcher": f"^({writes}|Bash|mcp__.*)$", "hooks": [hook]}],
        "PostToolUse": [{"matcher": REVIEW_TOOL, "hooks": [hook]}],
    }}


def codex_config(workspace, executable, guard):
    return hook_config(workspace, executable, "codex", guard)


def _patch_paths(workspace, cwd, command):
    if not isinstance(command, str):
        raise ValueError("Missing patch")
    paths = set()
    for line in command.splitlines():
        if line.startswith(("*** Add File: ", "*** Update File: ", "*** Delete File: ", "*** Move to: ")):
            name = line.split(": ", 1)[1]
            if not name or name != name.strip() or "\\" in name or ".." in Path(name).parts:
                raise ValueError("Ambiguous patch path")
            path = (cwd / name).relative_to(workspace).as_posix()
            paths.add(path)
    if not paths or len(paths) > 100:
        raise ValueError("Unknown patch scope")
    return tuple(sorted(paths))


def _record(workspace, client, kind):
    try:
        return hook_feedback.record(workspace, client, kind)
    except (OSError, ValueError):
        # Observability must never change the decision or corrupt hook stdout.
        return None


def handle_codex(workspace: Path, event: dict, guard=False):
    return handle_hook(workspace, "codex", event, guard)


def handle_hook(workspace, client, event, guard=False, record=False):
    cursor = client == "cursor"
    if cursor and event.get("hook_event_name") == "sessionStart":
        return {"additional_context": "Before planning a change, consult ContractMesh preflight_change "
                "with the original request. Verify the cited rules and tests before editing."}
    try:
        event = client_hooks.normalize(client, workspace, event)
    except (TypeError, ValueError, OSError):
        return {}
    name = event.get("hook_event_name")
    tool = event.get("tool_name")
    review = isinstance(tool, str) and re.fullmatch(REVIEW_TOOL, tool)
    post = name == "PostToolUse"
    if name not in ("UserPromptSubmit", "PreToolUse") and not (post and (review or cursor)):
        return {}
    writing = tool in ("apply_patch", "Write", "Edit", "Delete", "MultiEdit", "NotebookEdit", "StrReplace")
    args = event.get("tool_input") or {}
    try:
        cwd = Path(event["cwd"])
        if not cwd.is_absolute() or not cwd.resolve().is_relative_to(workspace):
            return client_hooks.render(client, name)
        cwd = cwd.resolve()
        if tool == "Bash" and (name == "PreToolUse" or cursor):
            writing = True
            try:
                paths = shell_writes(workspace, cwd, args)
                writing = bool(paths)
            except (ValueError, RecursionError):
                paths = ()
        turn = HookTurn(workspace, client, event["session_id"], event["turn_id"])
        if name == "UserPromptSubmit":
            result = turn.submit(event.get("prompt"))
        elif cursor and name == "PreToolUse" and not guard and writing:
            # Cursor has no advisory preToolUse context channel. Evaluate after the tool.
            return client_hooks.render(client, name)
        elif post and not (cursor and writing and not guard):
            if review:
                response = client_hooks.review_response(event.get("tool_response"))
                turn.finish_review(event.get("tool_use_id"), args, response)
            if not cursor:
                return {}
            result = turn.deferred_context()
        elif tool == "apply_patch":
            try:
                paths = _patch_paths(workspace, cwd, args["command"])
            except (KeyError, TypeError, ValueError):
                result = Guidance("ContractMesh: cannot determine patch scope. Use up to 100 unambiguous "
                                  "file paths inside the workspace.", True)
            else:
                result = turn.before_tool(paths)
        elif writing:
            if tool != "Bash":
                paths = client_hooks.file_paths(workspace, cwd, args)
            result = turn.before_tool(paths) if paths else Guidance(
                "ContractMesh: ambiguous shell write. Use apply_patch or literal paths in the workspace.", True)
        else:
            if review:
                turn.begin_review(event.get("tool_use_id"), args)
            result = turn.before_tool()
        if cursor and writing and ((guard and not post) or (post and not guard)):
            # Combine task and path evidence in a single delivery. No interruption
            # just for a generic reminder when neither one matched a rule.
            pending = turn.deferred_context()
            if pending.text and result.text != pending.text:
                result = Guidance(_limited((result.text + "\n" + pending.text).strip()),
                                  result.pause or pending.pause)
    except (KeyError, ValueError, TypeError, OSError, RuntimeError, AttributeError):
        if post:
            return {}
        result = Guidance(REFRESH, True)
    denied = name == "PreToolUse" and writing and guard and result.pause
    text = result.text
    if record and name == "UserPromptSubmit":
        kind = "matched" if "\nRequired " in text else "task"
        _record(workspace, client, "unavailable" if result.pause else kind)
    elif record and denied:
        key = _record(workspace, client, "pause")
        if key:
            text += f"\nLocal pause ID {key}"
    return client_hooks.render(client, name, text, denied)


def run_hook(args):
    workspace = require_workspace()
    if args.print_config:
        try:
            config = hook_config(workspace, cli_executable(), args.client, args.guard, args.record)
            print(json.dumps(config, indent=2))
            return 0
        except (OSError, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
    try:
        event = json.load(sys.stdin)
        if not isinstance(event, dict):
            raise ValueError("Expected an event object")
    except (ValueError, RecursionError):
        print(json.dumps({"systemMessage": "ContractMesh: invalid Codex hook event."}
                         if args.client == "codex" else {}))
        return 0
    print(json.dumps(handle_hook(workspace, args.client, event, args.guard, args.record)))
    return 0
