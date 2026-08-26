#!/usr/bin/env python3
"""Integration: documentation_impact consumes change-bindings engine."""

from __future__ import annotations

import unittest
from pathlib import Path

from contractmesh.engine.documentation_impact import (
    CONFIDENCE_HIGH,
    EVIDENCE_ANCHOR_UNRESOLVED,
    EVIDENCE_EXPLICIT_BINDING,
    STATE_NONE,
    STATE_POSSIBLE,
    compute_documentation_impact,
    format_documentation_impact,
)

FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "tests"
    / "fixtures"
    / "change-bindings-workspace"
)

SALES = "frontend/src/views/SalesReportView.vue"
UNRELATED = "frontend/src/views/UnrelatedView.vue"
SIBLING = "sibling/src/views/SalesReportView.vue"


class TestDocumentationImpactBindingsIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not (FIXTURE / "contractmesh.yml").is_file():
            raise unittest.SkipTest("change-bindings fixture missing")
        cls.workspace = FIXTURE
        # Empty index manifest — bindings come only from sidecars via the engine.
        cls.manifest = {"documents": []}

    def test_sales_report_requires_sections_4_11_15(self) -> None:
        result = compute_documentation_impact(
            changed_paths=[SALES],
            manifest=self.manifest,
            workspace=self.workspace,
        )
        self.assertEqual(result["state"], STATE_POSSIBLE)
        self.assertEqual(result["confidence"], CONFIDENCE_HIGH)
        self.assertEqual(result["enforcement"], "soft_block")
        self.assertIsNone(result["confirmation_kind"])
        sections = [item["section"] for item in result["required_reviews"]]
        self.assertEqual(sections, ["4", "11", "15"])
        for item in result["required_reviews"]:
            self.assertEqual(item["contract_id"], "FE-UI-SHELL-001")
            self.assertEqual(item["action"], "required_review")
            self.assertEqual(item["binding_type"], "explicit_path")
            self.assertEqual(item["evidence"]["path"], SALES)
            self.assertTrue(item["section"])
        kinds = {
            reason["kind"]
            for doc in result["documents"]
            for reason in doc["reasons"]
        }
        self.assertEqual(kinds, {EVIDENCE_EXPLICIT_BINDING})
        text = format_documentation_impact(result) or ""
        self.assertIn("FE-UI-SHELL-001 §4", text)
        self.assertIn("FE-UI-SHELL-001 §11", text)
        self.assertIn("FE-UI-SHELL-001 §15", text)
        self.assertIn("Action: review required", text)

    def test_unrelated_view_has_no_explicit_impact(self) -> None:
        result = compute_documentation_impact(
            changed_paths=[UNRELATED],
            manifest=self.manifest,
            workspace=self.workspace,
        )
        self.assertEqual(result["state"], STATE_NONE)
        self.assertEqual(result["required_reviews"], [])
        self.assertEqual(result["documents"], [])
        self.assertIsNone(format_documentation_impact(result))

    def test_sibling_repo_does_not_bind(self) -> None:
        result = compute_documentation_impact(
            changed_paths=[SIBLING],
            manifest=self.manifest,
            workspace=self.workspace,
        )
        self.assertEqual(result["required_reviews"], [])
        self.assertEqual(result["state"], STATE_NONE)

    def test_anchor_unresolved_alone_still_does_not_create_bindings(self) -> None:
        """Bindings integration must not promote unresolved anchors to required_review."""
        result = compute_documentation_impact(
            changed_paths=[UNRELATED],
            manifest=self.manifest,
            workspace=self.workspace,
            confirmed_findings=[
                {
                    "drift_type": "anchor_unresolved",
                    "summary": "Contract references anchor 'MissingThing' not found",
                }
            ],
        )
        self.assertEqual(result["required_reviews"], [])
        # No touched docs → unresolved finding stays out (existing noise control).
        self.assertEqual(result["state"], STATE_NONE)
        kinds = {
            reason["kind"]
            for doc in result["documents"]
            for reason in doc["reasons"]
        }
        self.assertNotIn(EVIDENCE_ANCHOR_UNRESOLVED, kinds)
        self.assertNotIn(EVIDENCE_EXPLICIT_BINDING, kinds)

    def test_without_workspace_bindings_are_skipped(self) -> None:
        result = compute_documentation_impact(
            changed_paths=[SALES],
            manifest=self.manifest,
        )
        self.assertEqual(result["required_reviews"], [])
        self.assertEqual(result["state"], STATE_NONE)

    def test_class_method_symbol_produces_required_review(self) -> None:
        result = compute_documentation_impact(
            symbols_changed=["SalesReportView.render"],
            manifest=self.manifest,
            workspace=self.workspace,
        )
        sections = [item["section"] for item in result["required_reviews"]]
        self.assertEqual(sections, ["11"])
        self.assertEqual(result["required_reviews"][0]["binding_type"], "symbol")
        self.assertEqual(result["confidence"], CONFIDENCE_HIGH)
        self.assertEqual(result["enforcement"], "soft_block")

    def test_git_wrapper_passes_filename_symbols(self) -> None:
        from contractmesh.engine.git_workspace_tools import documentation_impact

        result, err = documentation_impact(
            self.workspace,
            self.manifest,
            changed_paths=[SALES],
        )
        self.assertIsNone(err)
        path_sections = [
            item["section"]
            for item in result.get("required_reviews") or []
            if item.get("binding_type") == "explicit_path"
        ]
        self.assertEqual(path_sections, ["4", "11", "15"])
        symbol_hits = [
            item
            for item in result["required_reviews"]
            if item.get("binding_type") == "symbol"
        ]
        self.assertEqual(len(symbol_hits), 1)
        self.assertEqual(symbol_hits[0]["section"], "11")
        self.assertEqual(symbol_hits[0]["evidence"]["symbol"], "SalesReportView")


if __name__ == "__main__":
    unittest.main()
