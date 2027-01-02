"""Codex command hooks. Read one event on stdin and emit only Codex JSON."""
from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

from contractmesh.cli.mcp_config import cli_executable
from contractmesh.engine.agent_hooks import REFRESH, Guidance, HookTurn
from contractmesh.engine.shell_writes import shell_writes
from contractmesh.engine.workspace_paths import require_workspace

REVIEW_TOOL = "^mcp__.+__review_intent$"


def register_agent_hooks(sub):
    parser = sub.add_parser("agent-hooks", help="supply local decisions to coding agents before edits")
    codex = parser.add_subparsers(required=True).add_parser("codex", allow_abbrev=False)
    codex.add_argument("--print-config", action="store_true", help="print project hooks.json without installing it")
    codex.add_argument("--guard", action="store_true", help="pause patches and recognized shell writes for decision review")
    codex.set_defaults(func=run_codex)


def codex_config(workspace, executable, guard):
    if os.name == "nt":
        raise ValueError("Automatic command quoting requires a POSIX shell")
    command = shlex.join([str(executable), "--workspace", str(workspace), "agent-hooks", "codex"])
    hook = {"type": "command", "command": command + (" --guard" if guard else ""), "timeout": 10}
    return {"hooks": {
        "UserPromptSubmit": [{"hooks": [hook]}],
        "PreToolUse": [{"matcher": "^(apply_patch|Bash|mcp__.*)$", "hooks": [hook]}],
        "PostToolUse": [{"matcher": REVIEW_TOOL, "hooks": [hook]}],
    }}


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


def _review_result(response):
    if not isinstance(response, dict) or response.get("isError") or response.get("is_error"):
        return {}
    blocks = response.get("content", [])
    if len(blocks) != 1 or blocks[0].get("type") != "text":
        return {}
    result = json.loads(blocks[0]["text"])
    return result if isinstance(result, dict) else {}


def handle_codex(workspace: Path, event: dict, guard=False):
    name = event.get("hook_event_name")
    tool = event.get("tool_name")
    review = isinstance(tool, str) and re.fullmatch(REVIEW_TOOL, tool)
    post = name == "PostToolUse"
    if name not in ("UserPromptSubmit", "PreToolUse") and not (post and review):
        return {}
    writing = tool == "apply_patch"
    args = event.get("tool_input") or {}
    try:
        cwd = Path(event["cwd"])
        if not cwd.is_absolute() or not cwd.resolve().is_relative_to(workspace):
            return {}
        if tool == "Bash" and name == "PreToolUse":
            try:
                paths = shell_writes(workspace, cwd.resolve(), args)
                writing = bool(paths)
            except (ValueError, RecursionError):
                paths = ()
                writing = True
        turn = HookTurn(workspace, "codex", event["session_id"], event["turn_id"])
        if name == "UserPromptSubmit":
            result = turn.submit(event.get("prompt"))
        elif post:
            turn.finish_review(event.get("tool_use_id"), args, _review_result(event.get("tool_response")))
            return {}
        elif tool == "apply_patch":
            try:
                paths = _patch_paths(workspace, cwd.resolve(), event["tool_input"]["command"])
            except (KeyError, TypeError, ValueError):
                result = Guidance("ContractMesh: cannot determine patch scope. Use up to 100 unambiguous "
                                  "file paths inside the workspace.", True)
            else:
                result = turn.before_tool(paths)
        elif tool == "Bash" and writing:
            result = turn.before_tool(paths) if paths else Guidance(
                "ContractMesh: ambiguous shell write. Use apply_patch or literal paths in the workspace.", True)
        else:
            if review:
                turn.begin_review(event.get("tool_use_id"), args)
            result = turn.before_tool()
    except (KeyError, ValueError, TypeError, OSError, RuntimeError, AttributeError):
        if post:
            return {}
        # Never echo raw prompts, patch bodies, exception data or paths into Codex.
        result = Guidance(REFRESH, True)
    if not result.text:
        return {}
    output = {"hookEventName": name}
    if name == "PreToolUse" and writing and guard and result.pause:
        output.update(permissionDecision="deny", permissionDecisionReason=result.text)
    else:
        output["additionalContext"] = result.text
    return {"hookSpecificOutput": output}


def run_codex(args):
    workspace = require_workspace()
    if args.print_config:
        try:
            print(json.dumps(codex_config(workspace, cli_executable(), args.guard), indent=2))
            return 0
        except (OSError, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
    try:
        event = json.load(sys.stdin)
        if not isinstance(event, dict):
            raise ValueError("Expected an event object")
    except (ValueError, RecursionError):
        print(json.dumps({"systemMessage": "ContractMesh: invalid Codex hook event."}))
        return 0
    print(json.dumps(handle_codex(workspace, event, args.guard)))
    return 0
