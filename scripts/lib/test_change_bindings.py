#!/usr/bin/env python3
"""Proof-bar tests for change-bindings v0 (explicit path/symbol only)."""

from __future__ import annotations

import unittest
from pathlib import Path

from contractmesh.engine.change_bindings import (
    ChangeBindingsError,
    compute_change_bindings,
    resolve_change_bindings,
)
from contractmesh.engine.change_bindings.registry import BindingRegistry
from contractmesh.engine.index_policy import load_index_policy

FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "tests"
    / "fixtures"
    / "change-bindings-workspace"
)

SALES = "frontend/src/views/SalesReportView.vue"
UNRELATED = "frontend/src/views/UnrelatedView.vue"
SIBLING = "sibling/src/views/SalesReportView.vue"


class TestChangeBindingsProofBar(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not (FIXTURE / "contractmesh.yml").is_file():
            raise unittest.SkipTest("change-bindings fixture missing")
        cls.workspace = FIXTURE
        cls.policy = load_index_policy(FIXTURE)

    def test_sales_report_view_requires_sections_4_11_15(self) -> None:
        result = compute_change_bindings(
            self.workspace,
            paths_changed=[SALES],
            policy=self.policy,
        )
        self.assertEqual(result.version, "v0")
        path_bindings = [
            b for b in result.bindings if b.binding_type == "explicit_path"
        ]
        by_section = {b.section: b for b in path_bindings}
        self.assertEqual(set(by_section), {"4", "11", "15"})
        for section, binding in by_section.items():
            self.assertEqual(binding.contract_id, "FE-UI-SHELL-001")
            self.assertEqual(binding.action, "required_review")
            self.assertEqual(binding.confidence, "high")
            self.assertEqual(binding.binding_type, "explicit_path")
            self.assertTrue(binding.section, msg="section required for required_review")
            self.assertEqual(binding.section, section)
            self.assertEqual(binding.repo, "frontend")
            self.assertEqual(binding.evidence["path"], SALES)
            self.assertEqual(
                binding.evidence["rule"],
                "frontend/src/views/SalesReportView.vue",
            )
            self.assertEqual(binding.evidence["trust_level"], "confirmed")

    def test_unrelated_view_has_no_bindings(self) -> None:
        result = compute_change_bindings(
            self.workspace,
            paths_changed=[UNRELATED],
            policy=self.policy,
        )
        self.assertEqual(result.bindings, ())

    def test_sibling_repo_same_filename_does_not_bind(self) -> None:
        result = compute_change_bindings(
            self.workspace,
            paths_changed=[SIBLING],
            policy=self.policy,
        )
        self.assertEqual(result.bindings, ())

    def test_deterministic_same_input_same_bindings(self) -> None:
        a = compute_change_bindings(
            self.workspace,
            paths_changed=[SALES],
            symbols_changed=["SalesReportView"],
            policy=self.policy,
        )
        b = compute_change_bindings(
            self.workspace,
            paths_changed=[SALES],
            symbols_changed=["SalesReportView"],
            policy=self.policy,
        )
        self.assertEqual(a.to_dict(), b.to_dict())
        # Numeric section order: 4, 11, 15 (not lexicographic 11, 15, 4).
        path_sections = [
            binding.section
            for binding in a.bindings
            if binding.binding_type == "explicit_path"
        ]
        self.assertEqual(path_sections, ["4", "11", "15"])

    def test_symbol_binding_explicit_only(self) -> None:
        result = compute_change_bindings(
            self.workspace,
            symbols_changed=["SalesReportView"],
            policy=self.policy,
        )
        self.assertTrue(result.bindings)
        for binding in result.bindings:
            self.assertEqual(binding.binding_type, "symbol")
            self.assertEqual(binding.action, "required_review")
            self.assertEqual(binding.section, "11")
            self.assertEqual(binding.evidence["symbol"], "SalesReportView")
            self.assertEqual(binding.evidence["rule"], "SalesReportView")

    def test_class_method_symbol_expands_to_class_binding(self) -> None:
        result = compute_change_bindings(
            self.workspace,
            symbols_changed=["SalesReportView.render"],
            policy=self.policy,
        )
        self.assertEqual(len(result.bindings), 1)
        binding = result.bindings[0]
        self.assertEqual(binding.section, "11")
        self.assertEqual(binding.binding_type, "symbol")
        self.assertEqual(binding.evidence["symbol"], "SalesReportView")
        self.assertEqual(binding.evidence["rule"], "SalesReportView")
        self.assertIn("SalesReportView", result.symbols_changed)
        self.assertIn("SalesReportView.render", result.symbols_changed)

    def test_v0_never_emits_structural_or_semantic_or_possible_impact(self) -> None:
        result = compute_change_bindings(
            self.workspace,
            paths_changed=[SALES],
            symbols_changed=["SalesReportView"],
            policy=self.policy,
        )
        for binding in result.bindings:
            self.assertIn(binding.binding_type, {"explicit_path", "symbol"})
            self.assertEqual(binding.action, "required_review")
            self.assertNotEqual(binding.binding_type, "structural")
            self.assertNotEqual(binding.binding_type, "semantic")
            self.assertNotEqual(binding.action, "possible_impact")
            self.assertNotIn("anchor_unresolved", binding.evidence)

    def test_denied_path_raises(self) -> None:
        with self.assertRaises(ChangeBindingsError) as ctx:
            compute_change_bindings(
                self.workspace,
                paths_changed=["secrets/credentials.env"],
                policy=self.policy,
            )
        self.assertEqual(ctx.exception.code, "path_not_allowed")


class TestChangeBindingsUnit(unittest.TestCase):
    def test_resolve_from_in_memory_registry(self) -> None:
        yaml_text = """\
id: DEMO-001
trust_level: confirmed
sections:
  "1":
    title: Demo
    applies_to:
      paths:
        - src/Demo.vue
"""
        from contractmesh.engine.change_bindings.registry import parse_bindings_yaml

        reg = BindingRegistry.from_dict(parse_bindings_yaml(yaml_text))
        result = resolve_change_bindings(
            registry=reg,
            paths_changed=["src/Demo.vue"],
        )
        self.assertEqual(len(result.bindings), 1)
        self.assertEqual(result.bindings[0].contract_id, "DEMO-001")
        self.assertEqual(result.bindings[0].section, "1")


if __name__ == "__main__":
    unittest.main()
