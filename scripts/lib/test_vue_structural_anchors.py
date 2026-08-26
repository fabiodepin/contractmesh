#!/usr/bin/env python3
"""Proof-bar tests: Vue anchors + import edges (EmailAuditView → S4*)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from contractmesh.engine.build_code_anchors import collect_vue_sources, index_vue_file
from contractmesh.engine.build_structural_graph import (
    collect_structural_edges,
    collect_vue_script_setup_imports,
    is_curated_vue_path,
    resolve_vue_import,
    scan_vue_sfc,
)
from contractmesh.engine.index_policy import load_index_policy


EMAIL_AUDIT_VIEW = """\
<script setup lang="ts">
import S4DataGrid from '@/components/S4DataGrid.vue'
import S4Dialog from '@/components/S4Dialog.vue'
import S4FiltersPanel from '../../components/S4FiltersPanel.vue'
import { ref } from 'vue'
</script>

<template>
  <S4FiltersPanel />
  <S4DataGrid />
  <S4Dialog />
</template>
"""

COMPONENT_STUB = "<script setup>\n</script>\n<template><div /></template>\n"


def _write_monorepo(ws: Path) -> None:
    frontend = ws / "frontend"
    sibling = ws / "sibling"
    view = frontend / "src" / "views" / "email" / "EmailAuditView.vue"
    view.parent.mkdir(parents=True)
    view.write_text(EMAIL_AUDIT_VIEW, encoding="utf-8")
    for name in ("S4DataGrid", "S4Dialog", "S4FiltersPanel"):
        path = frontend / "src" / "components" / f"{name}.vue"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(COMPONENT_STUB, encoding="utf-8")
    # Same component names in a sibling repo — must not win resolution.
    decoy = sibling / "src" / "components" / "S4DataGrid.vue"
    decoy.parent.mkdir(parents=True)
    decoy.write_text(COMPONENT_STUB, encoding="utf-8")
    (ws / "contractmesh.yml").write_text(
        """name: vue-proof
mode: default
workspace_mapping_version: v3
repos:
  - path: frontend
    name: frontend
  - path: sibling
    name: sibling
docs:
  contracts: []
  adrs: []
  gaps: []
index:
  mode: allowlist
  structural_graph: true
  include:
    - frontend:src/**
    - sibling:src/**
""",
        encoding="utf-8",
    )


class TestVueCuratedPaths(unittest.TestCase):
    def test_is_curated_vue_path(self) -> None:
        self.assertTrue(is_curated_vue_path("frontend/src/views/email/EmailAuditView.vue"))
        self.assertTrue(is_curated_vue_path("frontend/src/components/S4DataGrid.vue"))
        self.assertFalse(is_curated_vue_path("frontend/src/pages/OrphanPage.vue"))
        self.assertFalse(is_curated_vue_path("frontend/src/views/email/util.ts"))


class TestVueScriptSetupImports(unittest.TestCase):
    def test_extracts_from_script_setup_only(self) -> None:
        text = (
            "<script>\nimport SkipMe from '@/components/SkipMe.vue'\n</script>\n"
            "<script setup>\nimport Keep from '@/components/Keep.vue'\n</script>\n"
        )
        specs = collect_vue_script_setup_imports(text)
        self.assertEqual(specs, ("@/components/Keep.vue",))


class TestVueImportResolve(unittest.TestCase):
    def test_alias_and_relative_stay_in_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            _write_monorepo(ws)
            source = "frontend/src/views/email/EmailAuditView.vue"
            grid = resolve_vue_import(
                ws, "frontend", source, "@/components/S4DataGrid.vue"
            )
            dialog = resolve_vue_import(
                ws, "frontend", source, "@/components/S4Dialog.vue"
            )
            filters = resolve_vue_import(
                ws, "frontend", source, "../../components/S4FiltersPanel.vue"
            )
            self.assertEqual(grid, "frontend/src/components/S4DataGrid.vue")
            self.assertEqual(dialog, "frontend/src/components/S4Dialog.vue")
            self.assertEqual(filters, "frontend/src/components/S4FiltersPanel.vue")
            # Bare package import is out of scope.
            self.assertIsNone(resolve_vue_import(ws, "frontend", source, "vue"))
            # Must not jump to sibling even if alias somehow lacked repo prefix —
            # resolve is always repo-scoped for @/.
            sibling_hit = resolve_vue_import(
                ws, "frontend", source, "@/components/S4DataGrid.vue"
            )
            self.assertNotEqual(sibling_hit, "sibling/src/components/S4DataGrid.vue")


class TestVueProofBar(unittest.TestCase):
    def test_email_audit_view_edges_and_anchors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            _write_monorepo(ws)
            policy = load_index_policy(ws)

            vue_files = collect_vue_sources(ws, "frontend")
            names = {p.name for p in vue_files}
            self.assertIn("EmailAuditView.vue", names)
            self.assertIn("S4DataGrid.vue", names)
            self.assertIn("S4Dialog.vue", names)
            self.assertIn("S4FiltersPanel.vue", names)

            view = ws / "frontend/src/views/email/EmailAuditView.vue"
            chunks = ws / ".contractmesh" / "index" / "chunks"
            entries = index_vue_file(
                ws,
                view,
                view.relative_to(ws).as_posix(),
                "frontend",
                chunks,
                {},
                58,
            )
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0][0]["repo"], "frontend")
            self.assertEqual(entries[0][0]["anchor_type"], "vue_component")

            edges = collect_structural_edges(
                ws,
                [("frontend", "frontend"), ("sibling", "sibling")],
                policy=policy,
            )
            audit_imports = [
                e
                for e in edges
                if e.get("edge_type") == "imports"
                and e.get("source") == "EmailAuditView"
                and e.get("repo") == "frontend"
            ]
            by_target = {e["target"]: e for e in audit_imports}
            self.assertEqual(
                set(by_target),
                {"S4DataGrid", "S4Dialog", "S4FiltersPanel"},
            )
            self.assertEqual(
                by_target["S4DataGrid"]["detail"],
                "frontend/src/components/S4DataGrid.vue",
            )
            self.assertEqual(
                by_target["S4Dialog"]["detail"],
                "frontend/src/components/S4Dialog.vue",
            )
            self.assertEqual(
                by_target["S4FiltersPanel"]["detail"],
                "frontend/src/components/S4FiltersPanel.vue",
            )
            # No false positive into sibling repo.
            for edge in audit_imports:
                self.assertTrue(
                    str(edge.get("detail") or "").startswith("frontend/"),
                    msg=edge,
                )
                self.assertNotIn("sibling/", str(edge.get("detail") or ""))

            # Direct scan also attaches workspace-relative path on the edge.
            direct = scan_vue_sfc(ws, view, "frontend", "frontend")
            self.assertEqual(len(direct), 3)


if __name__ == "__main__":
    unittest.main()
