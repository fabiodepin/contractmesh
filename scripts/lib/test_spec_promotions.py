"""Post-merge review against disposable local Git histories."""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from contractmesh.cli.main import main
from contractmesh.engine.spec_promotions import suggest_spec_promotions
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import load_index
from contractmesh.paths import templates_dir

SPEC = "specs/001-greeting/spec.md"
CODE = "src/example.py"
TEST = "tests/test_example.py"
CONTRACT = "docs/contracts/example-contract.md"
TEXT = "FR-001: Return 10 messages from `ExampleService.greet` in `src/example.py`.\nAPP-CONTRACT-001\n"


@unittest.skipUnless(shutil.which("git"), "Git unavailable")
class PromotionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "sample"
        shutil.copytree(templates_dir() / "basic", self.root)
        config = self.root / "contractmesh.yml"
        config.write_text(config.read_text().replace(
            "  include:", "  spec_driven:\n    - spec-kit\n  include:\n    - specs/**"))
        contract = self.root / CONTRACT
        contract.write_text(contract.read_text().replace("status: draft", "status: accepted")
                            + "\n## Delivery\nMaximum 12 messages.\n")
        (self.root / SPEC).parent.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        self.git("add", "-f", ".")
        self.git("commit", "-qm", "Baseline")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args, root=None):
        return subprocess.run(
            ["git", "-c", "user.name=Example", "-c", "user.email=test@example.invalid",
             "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
            cwd=root or self.root, check=True, capture_output=True, text=True,
        ).stdout.strip()

    def integrate(self, text=TEXT, change=(CODE,), mode="merge"):
        self.git("checkout", "-qb", "feature")
        (self.root / SPEC).write_text(text)
        for rel in change:
            p = self.root / rel
            if rel == CODE:
                p.write_text(p.read_text().replace("Hello,", "Welcome,"))
            else:
                p.write_text(p.read_text() + "\n# Updated during implementation\n")
        self.git("add", "-f", "--", SPEC, *change)
        self.git("commit", "-qm", "Implement")
        if mode == "merge":
            self.git("checkout", "-q", "main")
            self.git("merge", "-q", "--no-ff", "-m", "Integrate", "feature")
        sync_index(self.root, quiet=True)
        return self.git("rev-parse", "HEAD")

    def review(self, **args):
        result = suggest_spec_promotions(self.root, SPEC, **args)
        self.assertNotIn("error", result)
        return result

    def test_merge_suggests_only_durable_reviews_without_mutation(self):
        sha = self.integrate(TEXT + "ADR-APP-001 APP-KG-001\n", change=(CODE, TEST))
        before = load_index(self.root)
        status = self.git("status", "--short")
        result = self.review()
        self.assertEqual(result["status"], "review_required")
        self.assertEqual(result["trust_level"], "proposed")
        self.assertEqual(result["git"]["base"], self.base)
        self.assertEqual(result["git"]["commit"], sha)
        self.assertEqual(result["git"]["changed_implementation"], [CODE])
        self.assertEqual(result["git"]["changed_tests"], [TEST])
        self.assertEqual(result["git"]["changed_artifacts"], [SPEC])
        self.assertEqual(result["outcomes"][0]["line"], 1)
        self.assertEqual({s["kind"] for s in result["suggestions"]}, {"contract", "adr", "known_gap"})
        self.assertTrue(all(s["requires_human_review"] and s["trust_level"] == "suggestion"
                            for s in result["suggestions"]))
        self.assertEqual(result["review_actions"], [])
        self.assertEqual(self.git("status", "--short"), status)
        self.assertEqual(before, load_index(self.root))
        self.assertEqual(self.review(), result)

    def test_conflict_requires_reconciliation_without_promotable_outputs(self):
        self.integrate(TEXT.replace("10 messages", "20 messages"))
        result = self.review()
        self.assertEqual(result["status"], "needs_reconciliation")
        self.assertFalse(result["suggestions"])
        self.assertEqual({a["action"] for a in result["review_actions"]}, {"reconcile_contract", "assess_gap"})
        self.assertEqual(result["potential_conflicts"][0]["limit"], 12)

    def test_tests_and_proposal_alone_do_not_establish_implementation(self):
        self.integrate(change=(TEST,))
        result = self.review()
        self.assertEqual(result["status"], "no_matching_changes")
        self.assertEqual(result["git"]["changed_tests"], [TEST])
        self.assertFalse(result["suggestions"])

    def test_knowledge_already_updated(self):
        self.integrate(change=(CODE, CONTRACT))
        result = self.review()
        self.assertEqual(result["git"]["changed_knowledge"], [CONTRACT])
        self.assertEqual(result["status"], "no_suggestions")

    def test_merge_in_history_when_tip_has_advanced(self):
        sha = self.integrate()
        self.git("commit", "--allow-empty", "-qm", "Later update")
        self.assertEqual(suggest_spec_promotions(self.root, SPEC)["error"]["code"], "merge_required")
        result = self.review(merge=sha[:12])
        self.assertNotEqual(result["git"]["head"], sha)
        self.assertEqual(result["git"]["mode"], "merge_commit")
        self.assertEqual(result["git"]["commit"], sha)
        self.assertEqual(result["status"], "review_required")

    def test_single_commit_and_explicit_range(self):
        sha = self.integrate(mode="single")
        self.assertEqual(self.review(merge=sha)["git"]["mode"], "single_commit")
        self.git("commit", "--allow-empty", "-qm", "Additional commit")
        result = self.review(base=self.base)
        self.assertEqual(result["git"]["mode"], "explicit_range")
        self.assertEqual(result["git"]["changed_implementation"], [CODE])
        self.assertEqual(suggest_spec_promotions(self.root, SPEC, base="HEAD")["error"]["code"], "invalid_base")

    def test_reject_unreachable_commit_and_bad_arguments(self):
        self.integrate()
        self.git("checkout", "-qb", "unrelated", self.base)
        self.git("commit", "--allow-empty", "-qm", "Other branch")
        self.git("checkout", "-q", "main")
        for ref, error in (("unrelated", "not_integrated"), ("--help", "invalid_input"),
                           ("missing", "git_unavailable"), ("HEAD:src", "invalid_input")):
            self.assertEqual(suggest_spec_promotions(self.root, SPEC, merge=ref)["error"]["code"], error)
        self.assertEqual(suggest_spec_promotions(self.root, "../bad")["error"]["code"], "invalid_path")

    def test_uncommitted_or_later_changes_cannot_be_attributed_to_merge(self):
        sha = self.integrate()
        (self.root / SPEC).write_text(TEXT.replace("10", "90"))
        self.assertEqual(suggest_spec_promotions(self.root, SPEC)["error"]["code"], "stale_proposal")
        sync_index(self.root, quiet=True)
        self.assertEqual(suggest_spec_promotions(self.root, SPEC)["error"]["code"], "snapshot_mismatch")
        self.git("commit", "-qm", "New outcome", "--", SPEC)
        self.assertEqual(suggest_spec_promotions(self.root, SPEC, merge=sha)["error"]["code"], "snapshot_mismatch")

    def test_unresolved_citations_hold_suggestions(self):
        self.integrate(TEXT + "ADR-OTHER-992")
        result = self.review()
        self.assertEqual(result["status"], "incomplete_review")
        self.assertFalse(result["suggestions"])

    def test_partially_implemented_targets_do_not_generate_suggestions(self):
        (self.root / "src/other.py").write_text("class OtherService:\n    pass\n")
        self.git("add", "--", "src/other.py")
        self.git("commit", "-qm", "Other service")
        self.integrate(TEXT + "Also update `src/other.py`.")
        result = self.review()
        self.assertEqual(result["status"], "incomplete_review")
        self.assertEqual(result["git"]["unchanged_implementation"], ["src/other.py"])
        self.assertFalse(result["suggestions"])

    def test_later_test_edits_do_not_invalidate_older_implementation_evidence(self):
        sha = self.integrate()
        test = self.root / TEST
        test.write_text(test.read_text() + "\n# Follow-up testing\n")
        self.git("commit", "-qm", "Follow-up test", "--", TEST)
        sync_index(self.root, quiet=True)
        result = self.review(merge=sha)
        self.assertEqual(result["status"], "review_required")
        self.assertFalse(result["git"]["changed_tests"])

    def test_no_outcome_no_suggestion(self):
        self.integrate("Use `src/example.py`")
        self.assertEqual(self.review()["status"], "no_targets")

    def test_cli_and_mcp_return_the_engine_result(self):
        sha = self.integrate()
        args = ["--workspace", str(self.root), "spec", "suggest-promotions", SPEC, "--merge", sha]
        result = self.review(merge=sha)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main([*args, "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue()), result)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(args), 0)
        for expected in (sha[:12], "review_contract", CODE, CONTRACT, SPEC + ":1"):
            self.assertIn(expected, out.getvalue())
        if find_spec("mcp"):
            from contractmesh.mcp import server
            with patch.object(server, "_workspace", return_value=self.root):
                self.assertEqual(json.loads(server.suggest_spec_promotions(SPEC, merge=sha)), result)
