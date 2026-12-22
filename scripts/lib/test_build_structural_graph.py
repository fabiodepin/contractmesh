#!/usr/bin/env python3
"""Structural graph and workspace orientation tests."""

import unittest

from contractmesh.engine.workspace_search import load_index, orient_workspace

from .test_fixture_support import (
    build_feature_manifest,
    ensure_basic_fixture_index,
    fixture_manifest_path,
)


class TestStructuralGraph(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.workspace = ensure_basic_fixture_index()
        if not fixture_manifest_path().is_file():
            raise unittest.SkipTest("index missing")
        cls.manifest, _ = load_index(cls.workspace)

    def test_manifest_structural_edges_when_enabled(self) -> None:
        manifest = build_feature_manifest()
        edges = {
            (edge["edge_type"], edge["source"], edge["target"])
            for edge in manifest["structural_edges"]
        }
        self.assertIn(("imports", "ExampleTicker", "Clock"), edges)

    def test_orient_workspace(self) -> None:
        result = orient_workspace(self.workspace, self.manifest, repo=["app"])
        self.assertIn("top_contracts", result)


if __name__ == "__main__":
    unittest.main()
