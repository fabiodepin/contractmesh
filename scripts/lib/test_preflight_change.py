#!/usr/bin/env python3
"""Tests for preflight_change (basic fixture)."""

from __future__ import annotations

import unittest

from contractmesh.engine.preflight_change import parse_symbol_target, preflight_change
from contractmesh.engine.workspace_search import load_index
from .test_fixture_support import ensure_basic_fixture_index, fixture_manifest_path


class TestParseSymbolTarget(unittest.TestCase):
    def test_class_only(self) -> None:
        self.assertEqual(parse_symbol_target("ExampleService"), ("ExampleService", None))

    def test_class_and_method(self) -> None:
        self.assertEqual(
            parse_symbol_target("ExampleService.greet"),
            ("ExampleService", "greet"),
        )


class TestPreflightChangeIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.workspace = ensure_basic_fixture_index()
        if not fixture_manifest_path().is_file():
            raise unittest.SkipTest("basic fixture index missing")
        cls.manifest, cls.local = load_index(cls.workspace)

    def test_example_service_preflight(self) -> None:
        result, err = preflight_change(
            self.workspace,
            self.manifest,
            self.local,
            symbol="ExampleService.greet",
            repo=["app"],
        )
        self.assertIsNone(err)
        card = result["card"]
        details = result["details"]
        self.assertEqual(details["class_symbol"], "ExampleService")
        self.assertEqual(details["method"], "greet")
        self.assertIn(card["risk"], {"HIGH", "MEDIUM", "LOW"})
        self.assertIn("Risk:", card["text"])

    def test_requires_at_least_one_target(self) -> None:
        result, err = preflight_change(
            self.workspace,
            self.manifest,
            self.local,
        )
        self.assertEqual(result, {})
        self.assertIn("at least one", err or "")

    def test_contract_id_strong_intent(self) -> None:
        result, err = preflight_change(
            self.workspace,
            self.manifest,
            self.local,
            contract_ids=["APP-CONTRACT-001"],
            repo=["app"],
        )
        self.assertIsNone(err)
        details = result["details"]
        self.assertEqual(details["contract_ids"], ["APP-CONTRACT-001"])
        self.assertTrue(
            any(c.get("external_id") == "APP-CONTRACT-001" for c in details["contracts"])
        )
        self.assertEqual(details["provenance"]["explicit_contract_ids"], ["APP-CONTRACT-001"])

    def test_unknown_contract_id(self) -> None:
        result, err = preflight_change(
            self.workspace,
            self.manifest,
            self.local,
            contract_ids=["DOES-NOT-EXIST-001"],
        )
        self.assertEqual(result, {})
        self.assertIn("unknown contract_id", err or "")

    def test_path_to_contract_doc(self) -> None:
        result, err = preflight_change(
            self.workspace,
            self.manifest,
            self.local,
            paths=["docs/contracts/example-contract.md"],
            repo=["app"],
        )
        self.assertIsNone(err)
        details = result["details"]
        self.assertEqual(details["paths"], ["docs/contracts/example-contract.md"])
        self.assertTrue(
            any(c.get("external_id") == "APP-CONTRACT-001" for c in details["contracts"])
        )

    def test_path_outside_policy_rejected(self) -> None:
        result, err = preflight_change(
            self.workspace,
            self.manifest,
            self.local,
            paths=["secrets/credentials.env"],
        )
        self.assertEqual(result, {})
        self.assertIn("IndexPolicy", err or "")

    def test_symbols_list_matches_legacy_symbol(self) -> None:
        via_symbol, err1 = preflight_change(
            self.workspace,
            self.manifest,
            self.local,
            symbol="ExampleService",
            repo=["app"],
        )
        via_symbols, err2 = preflight_change(
            self.workspace,
            self.manifest,
            self.local,
            symbols=["ExampleService"],
            repo=["app"],
        )
        self.assertIsNone(err1)
        self.assertIsNone(err2)
        self.assertEqual(via_symbol["details"]["class_symbol"], via_symbols["details"]["class_symbol"])
        self.assertEqual(via_symbol["card"]["risk"], via_symbols["card"]["risk"])


if __name__ == "__main__":
    unittest.main()
