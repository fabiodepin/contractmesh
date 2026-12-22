"""Review is a projection of indexed evidence, independent of symbol resolution."""
from __future__ import annotations

import contextlib
import io
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from contractmesh.cli.main import main
from contractmesh.cli.symbols import symbol_report
from contractmesh.engine.symbol_review import REASONS, ReviewUnavailable, review_summary, symbol_diagnostics
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import index_status, load_index

CONFIG = """name: demo
repos:
  - path: .
    name: app
docs:
  contracts:
    - docs/contracts
index:
  mode: allowlist
  include:
    - docs/**
    - src/**
  drift: true
"""
RULE = """symbol_rules:
  - document: docs/contracts/a.md
    symbol: Result
    category: external
    provider: Upstream
    evidence: Result is defined in the upstream client.
"""


class TestSymbolReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.write("contractmesh.yml", CONFIG)

    def write(self, path, body):
        target = self.root / path
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_text(body, encoding="utf-8")

    def build(self, body, config=CONFIG):
        self.write("docs/contracts/a.md", body)
        self.write("contractmesh.yml", config)
        sync_index(self.root, force=True, quiet=True)
        self.manifest, _ = load_index(self.root)
        report = symbol_report(self.root)
        self.assertEqual(index_status(self.root)["symbol_review"], report["symbol_review"])
        return report

    def cli(self, *args, code=0):
        output, errors = io.StringIO(), io.StringIO()
        with patch.dict(os.environ), contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            result = main(["--workspace", str(self.root), *args])
        self.assertEqual(result, code, errors.getvalue())
        return errors.getvalue() if code else output.getvalue()

    def test_explained_with_sources_and_unchanged_raw_counts(self):
        self.write("src/Icons.tsx", "import { Clock } from 'icons'")
        self.write("src/Time.java", "import java.time.Clock;")
        report = self.build("Use `Clock` and `Result`.\nUI label `Login`.", CONFIG + RULE)
        review = report["symbol_review"]
        self.assertEqual((report["unique"], report["occurrences"], report["matched"]), (3, 3, 3))
        self.assertEqual((review["pending"], review["explained"]), (0, 3))
        self.assertEqual(review["explained_by_source"], {"configured": 1, "inferred": 2, "reviewed": 0})
        self.assertTrue(all(i["review_status"] == "explained" for i in report["issues"]))
        self.assertFalse(any(review["by_reason"].values()))
        self.assertEqual(len(report["unresolved_symbols"]["inferred_only"]), 3)
        self.assertEqual(json.loads(self.cli("doctor", "--symbols", "--json")), report)
        self.assertIn("0 pending, 3 explained", self.cli("status"))
        self.assertFalse(symbol_report(self.root, status="pending")["issues"])
        self.assertNotIn("Login", self.cli("doctor", "--symbols", "--pending"))

    def test_pending_name_cannot_hide_behind_an_explained_reference(self):
        self.write("docs/contracts/b.md", "UI label `Login`.")
        report = self.build("Use `Login`.\nUI label `Cancel`.")
        review = report["symbol_review"]
        self.assertEqual((report["unique"], report["occurrences"]), (2, 3))
        self.assertEqual((review["pending"], review["explained"]), (1, 2))
        self.assertEqual((review["pending_unique"], review["explained_only_unique"]), (1, 1))
        self.assertEqual(review["by_reason"]["mixed_context"], 0)
        pending = json.loads(self.cli("doctor", "--symbols", "--pending", "--json"))
        self.assertEqual(pending["matched"], 1)
        self.assertEqual(pending["occurrences"], 3)
        self.assertEqual(pending["symbol_review"], review)
        self.assertEqual(pending["issues"][0]["document"], "docs/contracts/a.md")
        self.assertEqual(pending["contexts"], [])
        self.assertEqual(pending["issues"][0]["review_reasons"], ["unclassified"])
        text = self.cli("doctor", "--symbols")
        self.assertLess(text.index("Needs review"), text.index("Explained (2)"))

    def test_reviewed_classification_does_not_resolve_explicit_link(self):
        rule = RULE + "    reviewed_by: maintainer\n    reviewed_on: 2026-01-31\n"
        report = self.build("---\nrelated_anchors:\n  - Result\n---\n# Result", CONFIG + rule)
        item, = report["issues"]
        self.assertEqual(item["classification_source"], "reviewed")
        self.assertEqual(item["review_reasons"], ["explicit_unresolved"])
        self.assertEqual(report["symbol_review"]["pending"], 1)
        self.assertEqual(self.manifest["drift_findings"][0]["drift_type"], "anchor_unresolved")
        report = self.build("Use `Result`.", CONFIG + rule)
        self.assertEqual(report["symbol_review"]["explained_by_source"]["reviewed"], 1)
        report = self.build("Use `Result`.", CONFIG + rule.replace("category: external", "category: unclassified"))
        self.assertEqual(report["issues"][0]["review_reasons"], ["unclassified"])

    def test_overlapping_reasons_count_once_even_with_a_stale_binding(self):
        for folder in ("one", "two"):
            self.write(f"src/{folder}/Widget.tsx", "export function Widget() {}")
        config = CONFIG + """symbol_bindings:
  - document: docs/contracts/a.md
    symbol: Widget
    target: src/deleted.tsx
    evidence: Previous location.
"""
        report = self.build("---\nrelated_anchors:\n  - Widget\n---\n", config)
        review = report["symbol_review"]
        self.assertEqual(review["pending"], 1)
        item, = report["issues"]
        self.assertEqual(item["reason"], "invalid_binding")
        self.assertEqual(item["review_reasons"], ["explicit_unresolved", "ambiguous", "invalid_binding"])
        for reason in item["review_reasons"]:
            self.assertEqual(review["by_reason"][reason], 1)
            self.assertEqual(symbol_report(self.root, reason=reason)["issues"], [item])
        self.assertEqual(report["unresolved_symbols"]["ambiguous"], ["app:Widget"])

    def test_capacity_and_unclassified_are_distinct(self):
        self.write("src/HomePage.tsx", "export function HomePage() {}")
        self.write("src/other.tsx", "export function ExtraWidget() {}")
        report = self.build("`ExtraWidget` and `Unknown`.", CONFIG + "  code_anchor_cap_per_repo: 1\n")
        reasons = report["symbol_review"]["by_reason"]
        self.assertEqual((reasons["capacity"], reasons["unclassified"]), (1, 1))
        selected = json.loads(self.cli("doctor", "--symbols", "--reason", "capacity", "--source", "structural",
                                       "--origin", "inferred", "--json"))
        self.assertEqual([i["symbol"] for i in selected["issues"]], ["ExtraWidget"])
        self.assertEqual(selected["issues"][0]["candidates"], ["src/other.tsx"])

    def test_contradictions_and_mixed_context_require_review(self):
        self.write("src/Old.tsx", "export function OldPage() {}")
        report = self.build("There is no `OldPage`.\nUI label `Something`. There is no `Something`.")
        flags = report["symbol_review"]["by_reason"]
        self.assertEqual((flags["possible_contradiction"], flags["mixed_context"]), (1, 1))
        self.assertEqual(report["symbol_review"]["pending"], 2)
        self.assertIn("Review the matching declaration", self.cli("doctor", "--symbols", "--pending"))
        self.assertEqual(self.cli("doctor", "--symbols", "--explained").count("OldPage"), 0)

    def test_empty_and_unavailable_are_different(self):
        report = self.build("# No references here")
        self.assertEqual(report["symbol_review"]["pending"], 0)
        self.assertEqual(report["symbol_review"]["explained"], 0)
        self.assertEqual(list(report["symbol_review"]["by_reason"]), list(REASONS))
        self.manifest["build_stats"]["contract_symbols_unresolved_total"] = 1
        self.assertIsNone(review_summary(self.manifest))
        with self.assertRaises(ReviewUnavailable):
            symbol_diagnostics(self.manifest)
        self.manifest["build_stats"].pop("symbol_categories")
        self.assertIsNone(review_summary(self.manifest))

    def test_pagination_filters_and_read_only_projection(self):
        report = self.build("`Zulu`, `Bravo`, `Alpha`.\nUI label `Start`.")
        before = json.dumps(self.manifest)
        first = symbol_diagnostics(self.manifest, status="pending", limit=2)
        second = symbol_diagnostics(self.manifest, status="pending", limit=2, offset=first["next_offset"])
        self.assertEqual((first["matched"], first["returned"], second["returned"]), (3, 2, 1))
        self.assertIsNone(second["next_offset"])
        self.assertEqual(first["issues"] + second["issues"], symbol_report(self.root, status="pending")["issues"])
        self.assertEqual(report["symbol_review"], second["symbol_review"])
        self.assertEqual(json.dumps(self.manifest), before)
        self.assertFalse(sync_index(self.root, quiet=True))

    def test_tied_examples_are_not_ambiguous_declarations(self):
        self.write("src/A.java", "import java.time.Clock;")
        self.write("src/B.java", "import java.time.Clock;")
        report = self.build("Use `Clock`.")
        item, = report["issues"]
        self.assertEqual(item["evidence_selection"]["status"], "tied")
        self.assertEqual(item["review_status"], "explained")
        self.assertFalse(report["symbol_review"]["by_reason"]["ambiguous"])

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "requires the optional MCP runtime")
    def test_mcp_parity_and_errors(self):
        from contractmesh.mcp import server
        with patch.object(server, "_workspace", return_value=self.root):
            self.assertEqual(json.loads(server.symbol_diagnostics())["error"], "index_not_found")
            report = self.build("`Result` and `Unknown`.", CONFIG + RULE)
            result = json.loads(server.symbol_diagnostics())
            self.assertEqual(result["issues"], symbol_report(self.root, status="pending")["issues"])
            self.assertEqual(result["symbol_review"], report["symbol_review"])
            self.assertEqual(json.loads(server.index_status())["symbol_review"], report["symbol_review"])
            result = json.loads(server.symbol_diagnostics(status="explained", source="configured"))
            self.assertEqual(result["issues"], symbol_report(self.root, source="configured")["issues"])
            self.assertEqual(json.loads(server.symbol_diagnostics(limit=-1))["error"], "invalid_query")
            self.manifest["build_stats"].pop("symbol_categories")
            with patch.object(server, "_load_or_error", return_value=(self.manifest, {})):
                self.assertEqual(json.loads(server.symbol_diagnostics())["error"], "diagnostics_unavailable")

    def test_filters_fail_closed(self):
        self.build("`Unknown`")
        for kwargs in ({"status": "other"}, {"source": "other"}, {"reason": "wrong"},
                       {"origin": "unknown"}, {"offset": -1}, {"limit": 0}, {"limit": 101},
                       {"status": "explained", "reason": "ambiguous"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                symbol_diagnostics(self.manifest, **kwargs)
        self.assertIn("--symbols", self.cli("doctor", "--pending", code=2))
        self.assertIn("pending", self.cli("doctor", "--symbols", "--explained", "--reason", "capacity", code=2))
