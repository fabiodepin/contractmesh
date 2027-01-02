from pathlib import Path
import shlex
import tempfile
import unittest

from contractmesh.cli.agent_hooks import handle_hook, hook_config
from contractmesh.cli.demo import TASK, create_catalog
from contractmesh.engine.hook_feedback import statistics


class ClientTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        create_catalog(self.root)

    def cursor(self, event, guard=True, **kw):
        payload = dict(conversation_id="session", generation_id="one", workspace_roots=[str(self.root)],
                       hook_event_name=event)
        return handle_hook(self.root, "cursor", dict(payload, **kw), guard, True)

    def test_cursor_context_once_after_read(self):
        self.assertIn("additional_context", self.cursor("sessionStart"))
        self.assertEqual(self.cursor("beforeSubmitPrompt", prompt=TASK), {"continue": True})
        self.assertEqual(self.cursor("preToolUse", tool_name="Read")["permission"], "allow")
        text = self.cursor("postToolUse", tool_name="Read")["additional_context"]
        self.assertIn("APP-CATALOG-001#1", text)
        self.assertIn("cache.md", text)
        self.assertEqual(self.cursor("postToolUse", tool_name="Read"), {})
        self.assertEqual(self.cursor("preToolUse", tool_name="Write",
                                     tool_input={"path": "src/catalog.py"})["permission"], "allow")

    def test_cursor_first_write_and_generation(self):
        self.cursor("beforeSubmitPrompt", prompt=TASK)
        args = dict(tool_name="Write", tool_input={"file_path": str(self.root / "src/catalog.py")})
        denial = self.cursor("preToolUse", **args)
        self.assertEqual(denial["permission"], "deny")
        self.assertIn("APP-CATALOG-001#1", denial["agent_message"])
        self.assertEqual(self.cursor("preToolUse", **args)["permission"], "allow")
        self.assertEqual(self.cursor("preToolUse", generation_id="two", **args)["permission"], "deny")
        self.assertNotIn("APP-CATALOG-001", str(self.cursor("postToolUse", workspace_roots=["/other"])))
        self.assertEqual(statistics(self.root, 7)["interruptions"], 2)

    def test_cursor_shell_new_rule_only_one_pause_and_no_unrelated_pause(self):
        self.cursor("beforeSubmitPrompt", prompt="Other")
        def attempt(name):
            return self.cursor("preToolUse", tool_name="Shell",
                               tool_input={"command": "touch " + name,
                                           "working_directory": str(self.root / "src")})["permission"]
        self.assertEqual(attempt("catalog.py"), "deny")
        self.assertEqual(attempt("catalog.py"), "allow")
        self.cursor("beforeSubmitPrompt", prompt="Other")
        self.assertEqual(attempt("ui.py"), "allow")

    def test_advisory_cursor_delivers_path_context_after_tool(self):
        self.cursor("beforeSubmitPrompt", guard=False, prompt="Other")
        edit = dict(tool_name="Write", tool_input={"path": "src/catalog.py"})
        self.assertEqual(self.cursor("preToolUse", guard=False, **edit)["permission"], "allow")
        note = self.cursor("postToolUse", guard=False, **edit)
        self.assertIn("Required APP-CATALOG-001#1", note["additional_context"])
        self.assertEqual(statistics(self.root, 7)["interruptions"], 0)

    def test_advisory_cursor_and_stale_evidence(self):
        self.cursor("beforeSubmitPrompt", prompt=TASK)
        (self.root / "docs/adrs/cache.md").write_text("new content")
        edit = dict(tool_name="Delete", tool_input={"path": "src/catalog.py"})
        self.assertEqual(self.cursor("preToolUse", guard=False, **edit)["permission"], "allow")
        self.assertEqual(self.cursor("preToolUse", **edit)["permission"], "deny")

    def test_claude_code_session_replaces_prompt(self):
        def call(name, **kw):
            event = dict(session_id="abc", cwd=str(self.root), hook_event_name=name, **kw)
            return handle_hook(self.root, "claude-code", event, True).get("hookSpecificOutput", {})
        prompt = call("UserPromptSubmit", prompt=TASK)
        self.assertIn("Required APP-CATALOG-001#1", prompt["additionalContext"])
        for tool in ("Write", "Edit", "MultiEdit"):
            edit = dict(tool_name=tool, tool_input={"file_path": str(self.root / "src/catalog.py")})
            self.assertNotIn("permissionDecision", call("PreToolUse", **edit))
        call("UserPromptSubmit", prompt="Other")
        self.assertEqual(call("PreToolUse", **edit)["permissionDecision"], "deny")
        self.assertEqual(call("PreToolUse", tool_name="Bash",
                              tool_input={"command": "touch .env"})["permissionDecision"], "deny")

    def test_settings_are_opt_in_and_quoted(self):
        for client in ("cursor", "claude-code", "codex"):
            for opt in (True, False):
                cfg = hook_config(self.root, Path("/dir with spaces/contractmesh"), client, opt, opt)
                for values in cfg["hooks"].values():
                    spec = values[0] if client == "cursor" else values[0]["hooks"][0]
                    args = shlex.split(spec["command"])
                    self.assertEqual(args[4], client)
                    self.assertEqual("--guard" in args, opt)
                    self.assertEqual("--record" in args, opt)
                self.assertFalse((self.root / ".cursor").exists())
