"""Real, isolated Git histories for optional bootstrap signals."""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from contractmesh.cli.main import main
from contractmesh.engine import bootstrap_history
from contractmesh.engine.bootstrap_draft import bootstrap_draft
from contractmesh.engine.bootstrap_suggest import suggest_bootstrap
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import load_index
from scripts.lib.test_bootstrap import CONFIG, SERVICE, JAVA_TEST

CODE = "api/src/main/java/pkg/BatchService.java"
TEST = "api/src/test/java/pkg/BoundaryTest.java"
TEST_SOURCE = JAVA_TEST.replace("BatchServiceTest", "BoundaryTest")


@unittest.skipUnless(shutil.which("git"), "Git required")
class BootstrapHistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.put("contractmesh.yml", CONFIG)
        self.put(CODE, SERVICE)
        self.put(TEST, TEST_SOURCE)
        (self.root / "other").mkdir()

    def put(self, path, value):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(value, encoding="utf-8")

    def git(self, *args, base="."):
        return subprocess.check_output(
            ["git", "-c", "user.name=Private Author", "-c", "user.email=private@example.invalid",
             "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
            cwd=self.root / base, text=True,
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        ).strip()

    def commit(self, base="."):
        self.git("add", "--", ".", base=base)
        self.git("commit", "-qm", "private commit subject", base=base)
        return self.git("rev-parse", "HEAD", base=base)

    def history(self, count=3, base=".", test=TEST_SOURCE):
        self.git("init", "-q", "--template=", base=base)
        self.commit(base)
        ids = []
        for i in range(count):
            self.put(CODE, SERVICE + f"// update {i}\n")
            self.put(TEST, test + f"// update {i}\n")
            ids.append(self.commit(base))
        return ids[::-1]

    def build(self):
        sync_index(self.root, quiet=True)
        self.manifest, self.local = load_index(self.root)

    def report(self, limit=200, repo=None):
        return suggest_bootstrap(self.root, self.manifest, local=self.local,
                                 repo_filter=repo, history_limit=limit)

    def group(self, data, path=CODE):
        return next(g for g in data["review_groups"] if g["path"] == path)

    def test_default_never_runs_git_and_history_preserves_drafts(self):
        ids = self.history()
        self.build()
        with patch.object(bootstrap_history, "_git", side_effect=AssertionError):
            baseline = self.report(0)
        self.assertNotIn("git_history", baseline)
        report = self.report()
        self.assertEqual(report["contracts"], baseline["contracts"])
        self.assertEqual(report["git_history"]["repositories"][0]["commits_scanned"], 3)
        group = self.group(report)
        history = group["git_history"]
        self.assertEqual(history["commits"], ids)
        self.assertEqual(history["trust_level"], "inferred")
        self.assertEqual(group["trust_level"], "draft")
        link, = history["co_changed_tests"]
        self.assertEqual(link, {"path": TEST, "commits": ids, "count": 3,
                                "reference": {"symbol": "BatchService", "line": 6}})
        self.assertEqual(group["relevance"]["score"], self.group(baseline)["relevance"]["score"] + 15)
        self.assertTrue(all(word not in json.dumps(report) for word in
                            ("private commit", "Private Author", "private@example", str(self.root))))
        repeated = self.report()
        for generated in (report, repeated):
            generated.pop("generated_at")
        self.assertEqual(report, repeated)

    def test_window_applies_before_paths_and_ignores_uncommitted_state(self):
        ids = self.history(4)
        self.put("private/ignored.txt", "private")
        self.commit()
        self.build()
        result = self.report(2)
        self.assertTrue(result["git_history"]["repositories"][0]["truncated"])
        self.assertEqual(self.group(result)["git_history"]["commits"], ids[:1])
        self.assertFalse(self.group(result)["git_history"]["co_changed_tests"])
        self.assertNotIn("private/ignored", json.dumps(result))
        self.put(CODE, SERVICE + "// not committed")
        self.put("api/src/main/java/AnotherService.java", SERVICE.replace("BatchService", "AnotherService"))
        self.build()
        result = self.report()
        self.assertNotIn("git_history", self.group(result))
        self.assertEqual(result["summary"]["git_history"]["skipped_snapshot"], 2)

    def test_nested_repo_cannot_leak_into_workspace_or_other_repo(self):
        self.git("init", "-q", "--template=")
        self.put("other/src/test/java/pkg/BoundaryTest.java", TEST_SOURCE)
        self.commit()
        ids = self.history(2, base="api")
        self.build()
        with patch.dict(os.environ, {"GIT_DIR": str(self.root / ".git")}):
            data = self.report()
        self.assertEqual(data["summary"]["git_history"]["roots"], 2)
        history = self.group(data)["git_history"]
        self.assertEqual((history["root"], history["commits"]), ("api", ids))
        self.assertEqual(history["co_changed_tests"][0]["path"], TEST)
        scoped = self.report(repo="api")
        self.assertEqual(self.group(data), self.group(scoped))
        self.assertNotIn("other/", json.dumps(scoped))

    def test_large_changes_and_cross_repo_pairs_carry_no_bonus(self):
        self.git("init", "-q", "--template=")
        self.commit()
        for i in range(3):
            self.put(CODE, SERVICE + f"// {i}")
            self.put(TEST, TEST_SOURCE + f"// {i}")
            for j in range(7):
                self.put(f"api/src/main/java/More{j}Service.java",
                         SERVICE.replace("BatchService", f"More{j}Service") + f"// {i}")
            self.put("other/src/test/java/BoundaryTest.java", TEST_SOURCE + f"// {i}")
            self.commit()
        self.build()
        group = self.group(self.report())
        self.assertEqual(group["git_history"]["changes"], 3)
        self.assertEqual(group["git_history"]["focused_changes"], 0)
        self.assertFalse(group["git_history"]["co_changed_tests"])
        self.assertEqual(group["relevance"], self.group(self.report(0))["relevance"])

    def test_cochange_alone_does_not_count_as_test_reference(self):
        source = "import pkg.BatchService;\n" + TEST_SOURCE.replace("BatchService.MAX_SIZE +", "other.MAX_SIZE +")
        self.history(2, test=source)
        self.build()
        group = self.group(self.report())
        self.assertIsNone(group["git_history"]["co_changed_tests"][0]["reference"])
        self.assertNotIn("git_test_cochange", group["relevance"]["signals"])
        packet = bootstrap_draft(self.root, group["id"], history_limit=200)
        self.assertEqual([s["path"] for s in packet["sources_consulted"]], [CODE])

    def test_draft_must_recheck_a_history_link_before_accepting_its_test(self):
        ids = self.history()
        self.build()
        key = self.group(self.report())["id"]
        context = bootstrap_draft(self.root, key, history_limit=200)
        source, test = context["sources_consulted"]
        self.assertEqual((source["path"], test["path"]), (CODE, TEST))
        self.assertEqual(test["git_link"]["trust_level"], "inferred")
        data = {**context["proposal_template"], "title": "Batch size",
                "rules": [{"text": "Reject oversized batches", "citations": ["S1:4", "S2:7"]}]}
        result = bootstrap_draft(self.root, key, history_limit=200, proposal=data)
        self.assertIn(ids[0][:12], result["markdown"])
        self.assertIn(TEST + ":7", result["markdown"])
        with self.assertRaisesRegex(ValueError, "snapshot"):
            bootstrap_draft(self.root, key, proposal=data)

    def test_workspaces_sharing_a_git_root_still_keep_test_links_scoped(self):
        other_test = TEST.replace("api/", "other/")
        self.git("init", "-q", "--template=")
        self.commit()
        for i in range(2):
            self.put(CODE, SERVICE + f"// {i}")
            self.put(other_test, TEST_SOURCE + f"// {i}")
            self.commit()
        self.build()
        report = self.report()
        self.assertEqual(report["summary"]["git_history"]["roots"], 1)
        self.assertFalse(self.group(report)["git_history"]["co_changed_tests"])
        self.assertEqual(self.group(report), self.group(self.report(repo="api")))

    def test_merges_do_not_count_twice_and_a_declaration_does_not_gain_priority(self):
        self.put(CODE, "public class BatchService {\n static final int MAX_SIZE = 9;\n}")
        self.git("init", "-q", "--template=")
        self.commit()
        main_branch = self.git("branch", "--show-current")
        self.git("checkout", "-qb", "side")
        for i in range(3):
            self.put(CODE, "public class BatchService {\n static final int MAX_SIZE = 9;\n}" + f"// {i}")
            self.commit()
        self.git("checkout", "-q", main_branch)
        self.git("merge", "-q", "--no-ff", "-m", "private merge", "side")
        self.build()
        report = self.report()
        group = self.group(report)
        self.assertEqual(report["git_history"]["repositories"][0]["commits_scanned"], 3)
        self.assertEqual(group["git_history"]["changes"], 3)
        self.assertEqual(group["relevance"]["level"], "low")
        self.assertEqual(group["relevance"]["score"], 5)

    def test_ignored_paths_stay_out_of_git_commands_and_results(self):
        self.history()
        self.put(".contractmeshignore", "BoundaryTest.java\n")
        self.build()
        with patch.object(bootstrap_history, "_git", wraps=bootstrap_history._git) as git:
            result = self.report()
        self.assertNotIn(TEST, json.dumps(result))
        self.assertNotIn(TEST, repr(git.call_args_list))
        self.assertFalse(self.group(result)["git_history"]["co_changed_tests"])

    def test_missing_git_and_timeout_leave_static_ranking(self):
        self.build()
        baseline = self.report(0)
        result = self.report()
        self.assertEqual(result["review_groups"], baseline["review_groups"])
        self.assertEqual(result["git_history"]["repositories"][0]["status"], "no_git")
        self.git("init", "-q", "--template=")
        with patch.object(bootstrap_history, "_git", side_effect=subprocess.TimeoutExpired("git", 10)):
            result = self.report()
        self.assertEqual(result["review_groups"], baseline["review_groups"])
        self.assertEqual(result["summary"]["git_history"]["unavailable"], 1)

    def test_shallow_boundary_is_not_a_mass_addition(self):
        ids = self.history(3)
        (self.root / ".git/shallow").write_text(ids[1] + "\n")
        self.build()
        result = self.report()
        self.assertEqual(result["summary"]["git_history"]["shallow"], 1)
        self.assertEqual(self.group(result)["git_history"]["commits"], ids[:1])

    def test_cli_and_mcp_opt_in_are_bounded_and_read_only(self):
        self.history()
        self.build()
        args = ["--workspace", str(self.root), "bootstrap", "--agent", "--git-history"]
        for invalid in ("-1", "501"):
            with redirect_stderr(io.StringIO()):
                self.assertEqual(main([*args, invalid]), 2)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(args), 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result["summary"]["git_history"]["limit"], 200)
        self.assertEqual(result["groups"][0]["git_history"]["co_changed_tests"][0]["path"], TEST)
        if find_spec("mcp"):
            from contractmesh.mcp import server
            with patch.object(server, "_workspace", return_value=self.root):
                self.assertEqual(json.loads(server.bootstrap_review(history_limit=200)), result)
                self.assertNotIn("git_history", json.loads(server.bootstrap_review())["summary"])
                self.assertEqual(json.loads(server.bootstrap_review(history_limit=501))["error"], "invalid_query")
        self.assertFalse((self.root / ".contractmesh/generated/bootstrap-suggestions/suggestions.json").exists())
        self.assertFalse(self.git("status", "--porcelain", "--untracked-files=no"))
