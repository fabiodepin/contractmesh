"""Translate native Claude Code and Cursor events without granting tool permissions."""
from __future__ import annotations

import json
from pathlib import Path


def normalize(client, workspace, event):
    if client == "codex":
        return event
    if client == "claude-code":
        # These Claude hooks share session_id. A submission replaces all prior state.
        return {**event, "turn_id": event.get("turn_id") or "current-prompt"}
    roots = event.get("workspace_roots")
    if not isinstance(roots, list) or len(roots) != 1 or Path(roots[0]).resolve() != workspace:
        raise ValueError("Expected a single matching workspace")
    name = {"beforeSubmitPrompt": "UserPromptSubmit", "preToolUse": "PreToolUse",
            "postToolUse": "PostToolUse"}.get(event.get("hook_event_name"))
    tool = event.get("tool_name")
    args = event.get("tool_input") or {}
    if tool == "Shell":
        tool = "Bash"
        args = {**args, "workdir": args.get("working_directory") or args.get("workdir")}
    if isinstance(tool, str) and tool.startswith("MCP:") and tool.split(":")[-1] == "review_intent":
        tool = "mcp__cursor__review_intent"
    return dict(hook_event_name=name, cwd=event.get("cwd") or str(workspace),
                session_id=event.get("conversation_id"), turn_id=event.get("generation_id"),
                tool_name=tool, tool_input=args, tool_use_id=event.get("tool_use_id"),
                prompt=event.get("prompt"), tool_response=event.get("tool_output"))


def review_response(response):
    if isinstance(response, str):
        response = json.loads(response)
    if not isinstance(response, dict) or response.get("isError") or response.get("is_error"):
        return {}
    if response.get("stage") == "plan":
        return response  # Still recomputed locally and compared before reuse.
    blocks = response.get("content", [])
    if len(blocks) != 1 or blocks[0].get("type") != "text":
        return {}
    result = json.loads(blocks[0]["text"])
    return result if isinstance(result, dict) else {}


def file_paths(workspace, cwd, args):
    target = args.get("file_path") or args.get("path") or args.get("notebook_path")
    if not isinstance(target, str) or not target.strip() or ".." in Path(target).parts:
        raise ValueError("Unknown write destination")
    return ((cwd / target).relative_to(workspace).as_posix(),)


def render(client, name, text="", denied=False):
    if client == "cursor":
        if name == "UserPromptSubmit":
            return {"continue": True}
        if name == "PreToolUse":
            if denied:
                return {"permission": "deny", "agent_message": text, "user_message": text}
            return {"permission": "allow"}
        return {"additional_context": text} if text else {}
    if not text:
        return {}
    output = {"hookEventName": name}
    if denied:
        output.update(permissionDecision="deny", permissionDecisionReason=text)
    else:
        output["additionalContext"] = text
    return {"hookSpecificOutput": output}
