"""End-to-end reference resolution against real generated manifests and chunks."""
import tempfile
import unittest
from pathlib import Path

from contractmesh.engine.index_explain import explain_index_path
from contractmesh.engine.workspace_search import index_status, load_index, run_build


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.config = """name: app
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
  exclude:
    - src/private/**
  drift: true
"""
        self.write(".contractmeshignore", "src/ignored/**\n")

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def build(self, body, explicit="Panel"):
        self.write("contractmesh.yml", self.config)
        self.write("docs/contracts/ui.md",
                   f"---\nid: UI-001\nrelated_anchors:\n  - {explicit}\n---\n# UI\n{body}\n")
        run_build(self.root)
        m, local = load_index(self.root)
        self.stats = m["build_stats"]
        self.diag = self.stats["unresolved_symbols"]
        self.contract = next(d for d in m["documents"] if d["kind"] == "contract")
        self.drift = [d for d in m.get("drift_findings", []) if d["drift_type"] == "anchor_unresolved"]
        self.anchors = {d["symbol"]: d for d in m["documents"] if d["kind"] == "code_anchor"}
        for d in self.anchors.values():
            self.assertTrue((self.root / local[d["id"]]["chunk_path"]).is_file())

    def test_java_and_react_with_reverse_links(self):
        self.write("src/domain/Auth.java", "package a;\n\npublic @interface Auth {}")
        self.write("src/types/Mode.java", "public enum Mode { A }")
        path = "src/components/Tools.tsx"
        self.write(path, "export interface Props {}\nexport default function Panel() {}\n"
                         "function RouteGuard() {}\nexport const Other = () => null")
        self.build("See `Props`, `Auth`, `Mode`, `RouteGuard` and `Panel`.", "Panel.render")
        self.assertEqual(set(self.anchors), {"Props", "Auth", "Mode", "RouteGuard", "Panel"})
        self.assertEqual(self.anchors["Auth"]["line_start"], 3)
        self.assertEqual(self.stats["contract_symbols_unresolved_unique"], 0)
        for item in self.anchors.values():
            self.assertIn(item["id"], self.contract["code_anchors"])
            self.assertIn(self.contract["id"], item["related_doc_ids"])
        self.assertEqual(explain_index_path(self.root, path)["referenced_symbols"],
                         ["Panel", "Props", "RouteGuard"])

    def test_ambiguity_and_inferred_only(self):
        for name in ("First", "Second"):
            self.write(f"src/{name}.tsx", "export function Panel() {}")
        self.build("`Panel` and `Label`")
        self.assertEqual(self.anchors, {})
        self.assertEqual(self.diag, {"explicit": ["app:Panel"], "inferred_only": ["app:Label"],
                                     "ambiguous": ["app:Panel"]})
        self.assertEqual(len(self.drift), 1)
        self.assertEqual(self.contract["symbol_diagnostics"][0]["candidates"],
                         ["src/First.tsx", "src/Second.tsx"])
        self.assertEqual(index_status(self.root)["unresolved_symbols"], self.diag)
        self.assertEqual(self.stats["contract_symbols_unresolved_total"], 2)

    def test_policy_test_files_comments_and_symlinks(self):
        for folder in ("outside", "src/private", "src/ignored", "src/__tests__"):
            self.write(f"{folder}/Panel.tsx", "export const Panel = () => null")
        self.write("src/Panel.test.tsx", "function Panel() {}")
        self.write("src/Panel.tsx", "/*\nexport class Panel {}\n*/\nconst msg = `\nfunction Panel() {}\n`")
        (self.root / "src/alias.tsx").symlink_to(self.root / "outside/Panel.tsx")
        self.build("`Missing`")
        self.assertFalse(self.anchors)
        self.assertEqual(self.diag["explicit"], ["app:Panel"])
        self.assertEqual(self.diag["inferred_only"], ["app:Missing"])

    def test_capacity_prefers_explicit_and_never_evicts_existing(self):
        self.config += "  code_anchor_cap_per_repo: 1\n"
        self.write("src/widgets.tsx", "function Panel() {}\nfunction Alpha() {}")
        self.build("`Alpha`")
        self.assertEqual(set(self.anchors), {"Panel"})
        self.assertEqual(self.contract["symbol_diagnostics"][0]["reason"], "capacity")
        self.write("src/HomePage.tsx", "export function HomePage() {}")
        self.build("`Alpha`")
        self.assertEqual(set(self.anchors), {"HomePage"})
        self.assertEqual(self.stats["contract_symbols_unresolved_unique"], 2)

    def test_same_repo_preferred_and_workspace_ambiguity(self):
        self.config = self.config.replace("  - path: .\n    name: app",
            "  - path: src/a\n    name: one\n  - path: src/b\n    name: two")
        for folder in ("a", "b"):
            self.write(f"src/{folder}/Panel.tsx", "export function Panel() {}")
        self.write("src/a/docs/contracts/local.md", "# Local\n`Panel`")
        self.build("Shared name")
        self.assertEqual(self.diag["ambiguous"], ["app:Panel"])
        self.assertEqual(self.anchors["Panel"]["repo"], "one")
        self.assertEqual(self.contract["code_anchors"], [])
