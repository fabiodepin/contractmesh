"""Proposal review uses real indexed evidence and never promotes proposed knowledge."""
from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from contractmesh.cli.main import main
from contractmesh.engine.spec_validation import validate_change_spec
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import load_index
from contractmesh.paths import templates_dir


SPEC = "specs/001-greeting/spec.md"
PLAN = "specs/001-greeting/plan.md"
KIRO = ".kiro/specs/001-greeting/requirements.md"
OPEN = "openspec/changes/001-greeting/proposal.md"
DELTA = "openspec/changes/001-greeting/specs/greetings/spec.md"
CONTRACT = "docs/contracts/example-contract.md"


class SpecValidationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "sample"
        shutil.copytree(templates_dir() / "basic", self.root)
        self.config = (self.root / "contractmesh.yml").read_text().replace(
            "  include:", """  spec_driven:
    - spec-kit
    - kiro
    - openspec
  include:
    - specs/**
    - .kiro/specs/**
    - openspec/**""")
        self.put("contractmesh.yml", self.config)
        self.put(SPEC, "# Greeting\n- FR-001: `ExampleService.greet` must accept blanks.\n")

    def put(self, rel, body):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")

    def review(self, path=SPEC):
        sync_index(self.root, quiet=True)
        result = validate_change_spec(self.root, path)
        self.assertNotIn("error", result)
        return result

    def check_error(self, path, code):
        self.assertEqual(validate_change_spec(self.root, path)["error"]["code"], code)

    def test_feature_sources_dedup_and_authority(self):
        self.put(PLAN, "FR-001 uses `ExampleService.greet` in `src/example.py`.\n"
                       "APP-CONTRACT-001, ADR-APP-001 and APP-KG-001.\n")
        self.put(KIRO, "OTHER-CONTRACT-999")
        self.put("specs/other/spec.md", "FR-001: OTHER-CONTRACT-999")
        result = self.review()
        self.assertEqual(result["trust_level"], "proposed")
        self.assertFalse(result["behavior_checked"])
        self.assertEqual(result["pending_references"], 0)
        self.assertEqual({d["path"] for d in result["artifacts"]}, {SPEC, PLAN})
        refs = {r["value"]: r for r in result["references"]}
        self.assertNotIn("OTHER-CONTRACT-999", refs)
        self.assertEqual(refs["FR-001"]["definitions"], [{"path": SPEC, "line": 2}])
        self.assertEqual(refs["FR-001"]["status"], "local")
        member = refs["ExampleService.greet"]
        self.assertEqual(member["match"], "class_only")
        self.assertEqual(member["locations"], [{"path": PLAN, "line": 1}, {"path": SPEC, "line": 2}])
        self.assertEqual(len(result["preflights"]), 1)
        self.assertEqual(result["preflights"][0]["symbol"], "ExampleService.greet")
        self.assertEqual(result["risk"], result["preflights"][0]["risk"])
        self.assertEqual([c["status"] for c in result["contracts"]], ["draft"])
        self.assertEqual(result["adrs"][0]["status"], "proposed")
        self.assertIn("APP-KG-001", result["known_gap_ids"])
        self.assertEqual(result["owners"][0]["team"], "app-team")
        self.assertIn("tests/test_example.py", {d["path"] for d in result["test_anchors"]})

    def test_openspec_proposal_includes_delta_and_excludes_history(self):
        self.put(OPEN, "# Intent")
        self.put(DELTA, "## MODIFIED Requirements\n### Requirement: Hello\n`src/example.py`\n")
        self.put("openspec/changes/archive/old/proposal.md", "ADR-OTHER-777")
        result = self.review(OPEN)
        self.assertEqual(result["preflights"][0]["symbol"], "ExampleService")
        self.assertEqual(result["references"][0]["locations"], [{"path": DELTA, "line": 3}])
        self.assertEqual(result["pending_references"], 0)
        self.check_error("openspec/changes/archive/old/proposal.md", "not_change_spec")

    def test_kiro_explicit_contract_without_symbol(self):
        self.put(KIRO, "APP-CONTRACT-001\nADR-UNKNOWN-002\n`src/missing.py`\n")
        result = self.review("./" + KIRO)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["pending_references"], 2)
        self.assertEqual(result["contracts"][0]["path"], CONTRACT)
        self.assertEqual(result["preflights"][0]["paths"], [CONTRACT])

    def test_nested_repo_path_collisions_need_review(self):
        config = self.config.replace("    name: app", "    name: app\n  - path: web\n    name: web")
        self.put("contractmesh.yml", config.replace("  include:", "  include:\n    - web:**"))
        self.put("web/" + KIRO, "`src/example.py` and `src/unique.py`")
        self.put("web/src/example.py", "class WebService:\n    pass\n")
        self.put("web/src/unique.py", "class UniqueService:\n    pass\n")
        result = self.review("web/" + KIRO)
        self.assertEqual(result["repo"], "web")
        self.assertEqual([r["status"] for r in result["references"]], ["ambiguous", "resolved"])
        self.assertEqual([p["symbol"] for p in result["preflights"]], ["UniqueService"])

    def test_no_evidence_is_not_low_risk(self):
        self.put(SPEC, "`Online` `MissingType.work` FR-999 `specs/001-greeting/plan.md`")
        self.put(PLAN, "# Plan")
        result = self.review()
        self.assertEqual(result["status"], "no_targets")
        self.assertEqual(result["pending_references"], 4)
        self.assertIsNone(result["risk"])
        self.assertFalse(result["contracts"])
        self.assertEqual(result["references"][0]["status"], "unverified")

    def test_keep_unregistered_mentions_separate_and_scope_explicit_gap(self):
        self.put(CONTRACT, (self.root / CONTRACT).read_text() + "\n- APP-ISSUE-999\n")
        self.put("docs/known-gaps.md", "# Gaps\nAPP-KG-001\nAPP-KG-002\n")
        self.put(PLAN, "APP-KG-001")
        result = self.review()
        self.assertEqual(result["known_gap_ids"], ["APP-KG-001"])
        self.assertEqual(result["known_gaps"][0]["path"], "docs/known-gaps.md")
        self.assertEqual(result["unverified_gap_ids"], ["APP-ISSUE-999"])

    def test_ambiguous_names_and_ids_do_not_select_a_winner(self):
        self.put("src/other.py", "class ExampleService:\n    pass\n")
        self.put("docs/contracts/copy.md", (self.root / CONTRACT).read_text())
        self.put(PLAN, "APP-CONTRACT-001")
        result = self.review()
        self.assertEqual([r["status"] for r in result["references"]], ["ambiguous"] * 2)
        self.assertFalse(result["preflights"])

    def test_every_symbol_gets_a_preflight_and_limits_are_explicit(self):
        self.put("src/other.py", "class OtherService:\n    pass\n")
        self.put(SPEC, "`ExampleService.greet` `OtherService.run`")
        result = self.review()
        self.assertEqual([p["symbol"] for p in result["preflights"]],
                         ["ExampleService.greet", "OtherService.run"])
        with patch("contractmesh.engine.spec_validation._MAX_PREFLIGHTS", 1):
            limited = validate_change_spec(self.root, SPEC)
        self.assertEqual(limited["skipped_symbols"], ["OtherService.run"])
        self.assertEqual(limited["status"], "partial")

    def test_reject_invalid_paths_and_missing_index(self):
        for path in ("", "/tmp/spec.md", "../" + SPEC, "C:\\spec.md"):
            self.check_error(path, "invalid_path")
        self.check_error("private/spec.md", "path_not_allowed")
        self.check_error(CONTRACT, "not_change_spec")
        self.check_error(SPEC, "index_missing")
        self.assertFalse((self.root / ".contractmesh/index").exists())
        self.review()
        self.check_error(PLAN, "not_indexed")

    def test_after_policy_change_old_index_cannot_disclose_evidence(self):
        self.review()
        self.put(".contractmeshignore", CONTRACT + "\n")
        self.check_error(SPEC, "stale_policy")
        self.put("contractmesh.yml", self.config.replace("    - spec-kit\n", ""))
        self.check_error(SPEC, "provider_disabled")

    def test_added_changed_removed_and_symlinked_siblings_require_sync(self):
        self.review()
        self.put(PLAN, "# Plan")
        self.check_error(SPEC, "stale_proposal")
        self.review()
        self.put(PLAN, "# New plan")
        self.check_error(SPEC, "stale_proposal")
        (self.root / PLAN).unlink()
        self.check_error(SPEC, "stale_proposal")
        (self.root / PLAN).symlink_to(self.root / SPEC)
        self.check_error(PLAN, "stale_proposal")

    def test_stale_contract_blocks_review(self):
        self.put(PLAN, "APP-CONTRACT-001")
        self.review()
        self.put(CONTRACT, "# Replaced")
        self.check_error(SPEC, "stale_evidence")

    def test_conflict_sources_and_transport_parity(self):
        self.put(SPEC, "FR-001: Permit 90 messages.\nAPP-CONTRACT-001")
        rule = (self.root / CONTRACT).read_text() + "\n## Delivery\nMaximum 60 messages.\n"
        self.put(CONTRACT, rule)
        self.assertFalse(self.review()["behavior_checked"])  # draft
        self.put(CONTRACT, rule.replace("status: draft", "status: accepted"))
        result = self.review()
        conflict, = result["potential_conflicts"]
        self.assertEqual(conflict["evidence"][0]["path"], CONTRACT)
        self.assertEqual(conflict["evidence"][0]["trust_level"], "confirmed")
        self.assertEqual(conflict["proposal"][0]["path"], SPEC)
        self.assertEqual(result["trust_level"], "proposed")
        before = load_index(self.root)
        args = ["--workspace", str(self.root), "spec", "validate", SPEC]
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(args), 0)
        for text in ("Potential conflict", "90 > 60", SPEC + ":1", CONTRACT + ":"):
            self.assertIn(text, output.getvalue())
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(args + ["--json"]), 0)
        self.assertEqual(json.loads(output.getvalue()), result)
        if find_spec("mcp"):
            from contractmesh.mcp import server
            with patch.object(server, "_workspace", return_value=self.root):
                self.assertEqual(json.loads(server.validate_change_spec(SPEC)), result)
        self.assertEqual(load_index(self.root), before)
        self.put(CONTRACT, rule.replace("60", "120"))
        self.check_error(SPEC, "stale_evidence")

    def test_conditional_dozen_conversion_in_cli_and_mcp(self):
        self.put(SPEC, "FR-009: If clients send 8 messages, return 2 dozen messages.\nAPP-CONTRACT-001")
        self.put(CONTRACT, (self.root / CONTRACT).read_text().replace("status: draft", "status: accepted")
                 + "\n## Delivery\nMaximum 20 messages.\n")
        result = self.review()
        conflict, = result["potential_conflicts"]
        self.assertEqual(conflict["proposal"][0]["conversion"], {"count": 2, "multiplier": 12})
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["--workspace", str(self.root), "spec", "validate", SPEC]), 0)
        self.assertIn("2 × 12 = 24 > 20 (messages)", output.getvalue())
        if find_spec("mcp"):
            from contractmesh.mcp import server
            with patch.object(server, "_workspace", return_value=self.root):
                self.assertEqual(json.loads(server.validate_change_spec(SPEC)), result)

    def test_two_capabilities_use_the_decisions_they_cite(self):
        adr = "docs/adrs/example-adr.md"
        self.put(adr, (self.root / adr).read_text().replace("status: proposed", "status: accepted")
                 + "\nMaximum 10 messages.\n")
        self.put(CONTRACT, (self.root / CONTRACT).read_text().replace("status: draft", "status: accepted")
                 + "\n## Export\nMaximum 40 messages.\n")
        self.put(OPEN, "Review both features.")
        delta = "## ADDED Requirements\n### Requirement: Delivery\nThe service MUST return 20 messages.\n"
        self.put(DELTA, delta + "ADR-APP-001")
        self.put(DELTA.replace("/greetings/", "/exports/"), delta + "APP-CONTRACT-001")
        self.put(DELTA.replace("/greetings/", "/uncited/"), delta.replace("20", "99"))
        result = self.review(OPEN)
        self.assertEqual(result["conflict_check"]["comparisons"], 2)
        conflict, = result["potential_conflicts"]
        self.assertEqual(conflict["proposal"][0]["path"], DELTA)
        self.assertEqual(conflict["evidence"][0]["trust_level"], "accepted")
        self.assertEqual(conflict["evidence"][0]["path"], adr)

    def test_cli_parity_errors_and_no_mutation(self):
        result = self.review()
        before = load_index(self.root)
        for path, code in ((SPEC, 0), ("../bad", 1)):
            args = ["--workspace", str(self.root), "spec", "validate", path]
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(main(args + ["--json"]), code)
            self.assertEqual(json.loads(output.getvalue()), validate_change_spec(self.root, path))
            output = io.StringIO()
            with redirect_stdout(output), redirect_stderr(output):
                self.assertEqual(main(args), code)
            self.assertIn("invalid_path" if code else result["risk"], output.getvalue())
        self.assertEqual(before, load_index(self.root))

    @unittest.skipUnless(find_spec("mcp"), "MCP extra unavailable")
    def test_mcp_parity(self):
        from contractmesh.mcp import server

        self.review()
        with patch.object(server, "_workspace", return_value=self.root):
            for path in (SPEC, "../bad"):
                self.assertEqual(json.loads(server.validate_change_spec(path)),
                                 validate_change_spec(self.root, path))
