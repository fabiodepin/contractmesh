import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from contractmesh.cli.agent_hooks import handle_hook
from contractmesh.cli.demo import TASK, create_catalog
from contractmesh.engine import hook_feedback as activity
from scripts.lib.test_cli import cli


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        create_catalog(self.root)
        self.event = dict(cwd=str(self.root), session_id="private-session", turn_id="private-turn",
                          hook_event_name="UserPromptSubmit", prompt=TASK)
        self.edit = dict(self.event, hook_event_name="PreToolUse", tool_name="Bash",
                         tool_input={"command": "echo private > .env"})
        self.directory = self.root / ".contractmesh/cache/agent-hooks/activity"

    def test_disabled_until_configured_and_private_when_enabled(self):
        handle_hook(self.root, "codex", self.event)
        handle_hook(self.root, "codex", self.edit, guard=True)
        self.assertFalse(self.directory.exists())
        handle_hook(self.root, "codex", self.event, record=True)
        handle_hook(self.root, "codex", dict(self.event, prompt="Other"), record=True)
        event = handle_hook(self.root, "codex", self.edit, guard=True, record=True)
        key = event["hookSpecificOutput"]["permissionDecisionReason"].split()[-1]
        for path in self.directory.iterdir():
            self.assertEqual(set(json.loads(path.read_text())), {"day", "client", "kind"})
            self.assertNotIn("private", path.read_text())
        report = activity.statistics(self.root, 7)
        self.assertEqual((report["tasks"], report["matched"], report["interruptions"]), (2, 1, 1))
        self.assertEqual(report["feedback"]["unrated"], 1)
        self.assertEqual(report["pauses"][0]["id"], key)
        for label in ("useful", "unnecessary"):
            result = cli("--workspace", str(self.root), "agent-hooks", "feedback", key, label)
            self.assertEqual(result.returncode, 0, result.stderr)
        stats = cli("--workspace", str(self.root), "agent-hooks", "stats", "--json")
        self.assertEqual(json.loads(stats.stdout)["feedback"],
                         {"useful": 0, "unnecessary": 1, "neutral": 0, "unrated": 0})

    def test_date_scope_bad_ids_and_symlinks(self):
        key = activity.record(self.root, "cursor", "matched")
        with self.assertRaises(ValueError):
            activity.annotate(self.root, key, "useful")
        with self.assertRaises(ValueError):
            activity.annotate(self.root, "../other", "neutral")
        path = self.directory / (key + ".json")
        path.write_text(json.dumps(dict(day="2001-01-01", kind="task", client="cursor")))
        self.assertEqual(activity.statistics(self.root, 7)["tasks"], 0)
        with self.assertRaises(ValueError):
            activity.statistics(self.root, 0)
        (self.directory / ("a"*16 + ".json")).symlink_to(path)
        with self.assertRaises(ValueError):
            activity.annotate(self.root, "a"*16, "useful")

    def test_storage_failure_cannot_release_a_denial(self):
        with patch.object(activity, "record", side_effect=OSError("private")):
            result = handle_hook(self.root, "codex", self.edit, guard=True, record=True)
        self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertNotIn("private", str(result))
