"""Resolve document-local ties on a real index, including policy and cap failures."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from contractmesh.cli.symbols import doctor_symbols, symbol_report
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import impact_analysis, index_status, load_index

CONFIG = """name: demo
repos:
  - path: .
    name: demo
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
BINDING = """  - document: docs/contracts/a.md
    symbol: Apply
    target: src/worker.go
    qualified: Worker.Apply
    evidence: Jobs dispatch through the worker interface.
"""
WORKER = """package worker
type Worker interface {
    Apply() error
}
func (s Store) Apply() error { return nil }
"""


class TestSymbolResolution(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.config = CONFIG
        self.write(".contractmeshignore", "src/ignored/**\n")

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def doc(self, name, explicit, body=""):
        anchors = "".join(f"  - {symbol}\n" for symbol in explicit)
        self.write(f"docs/contracts/{name}.md",
                   f"---\nid: DOC-{name.upper()}\nrelated_anchors:\n{anchors}---\n# Case\n{body}\n")

    def build(self, bindings=""):
        self.write("contractmesh.yml", self.config + ("symbol_bindings:\n" + bindings if bindings else ""))
        sync_index(self.root, force=True, quiet=True)
        manifest, _ = load_index(self.root)
        self.docs = {d["path"]: d for d in manifest["documents"] if d["kind"] == "contract"}
        self.anchors = {d["id"]: d for d in manifest["documents"] if d["kind"] == "code_anchor"}
        anchor_count = sum(d["kind"] == "code_anchor" for d in manifest["documents"])
        self.assertEqual(len(self.anchors), anchor_count)
        self.report = symbol_report(self.root)
        return self.report["resolutions"]

    def test_same_package_in_two_repos_and_conflict(self):
        self.config = CONFIG.replace("  - path: .\n    name: demo",
                                     "  - path: src/one\n    name: one\n  - path: src/two\n    name: two")
        for folder, service in (("one", "FirstService"), ("two", "SecondService")):
            self.write(f"src/{folder}/src/main/java/domain/Mode.java", "package api;\npublic enum Mode { A }")
            self.write(f"src/{folder}/src/main/java/service/{service}.java",
                       f"import api.Mode;\npublic class {service} {{}}")
        self.doc("a", ["FirstService", "Mode"])
        self.doc("b", ["SecondService", "Mode"])
        self.doc("c", ["FirstService", "SecondService", "Mode"])
        self.doc("d", ["Mode"])
        links = self.build()
        self.assertEqual([r["target"].split("/")[1] for r in links], ["one", "two"])
        for r in links:
            self.assertEqual((r["origin"], r["source"]), ("explicit", "import"))
            doc = self.docs[r["document"]]
            self.assertIn(r["anchor_id"], doc["code_anchors"])
            self.assertEqual(self.anchors[r["anchor_id"]]["related_doc_ids"], [doc["id"]])
        self.assertEqual([i["document"] for i in self.report["issues"]],
                         ["docs/contracts/c.md", "docs/contracts/d.md"])
        self.assertEqual(self.report["unresolved_symbols"]["ambiguous"], ["demo:Mode"])

    def test_named_tsx_imports_and_document_scope(self):
        for folder in ("ui", "local"):
            self.write(f"src/{folder}/Tools.tsx", "export function Panel() {}")
        for name, module in (("Home", "@/ui/Tools"), ("Shop", "../local/Tools")):
            self.write(f"src/pages/{name}Page.tsx",
                       f"import {{ Panel }} from '{module}'\nexport function {name}Page() {{}}")
        self.doc("a", ["HomePage"], "Use `Panel`")
        self.doc("b", ["ShopPage"], "Use `Panel`")
        self.doc("c", ["HomePage", "ShopPage"], "Use `Panel`")
        self.doc("d", ["Panel"], "See `HomePage`")
        links = self.build()
        self.assertEqual([r["target"] for r in links], ["src/ui/Tools.tsx", "src/local/Tools.tsx"])
        self.assertTrue(all(r["origin"] == "inferred" for r in links))
        self.assertEqual(self.report["occurrences"], 2)
        self.assertEqual(index_status(self.root)["symbol_resolution_count"], 2)

    def test_no_fallback_for_fake_import_alias_or_non_export(self):
        self.doc("a", ["HomePage", "Panel"])
        self.write("src/Local.tsx", "function Panel() {}")
        self.write("src/Tools.tsx", "export function Panel() {}")
        for statement in ("/*\nimport { Panel } from './Tools'\n*/", "import { Other as Panel } from './Tools'",
                          "import { Panel } from './Local'", "import { Panel } from './Missing'"):
            with self.subTest(statement=statement):
                self.write("src/HomePage.tsx", statement + "\nexport function HomePage() {}")
                self.assertFalse(self.build())
                self.assertEqual(self.report["unresolved_symbols"]["ambiguous"], ["demo:Panel"])

    def test_import_conflicts_external_module_and_shadowing(self):
        self.doc("a", ["HomePage", "GuestPage", "Panel"])
        self.write("src/Tools.tsx", "export function Panel() {}")
        self.write("src/Other.tsx", "export function Panel() {}")
        self.write("src/HomePage.tsx", "import { Panel } from './Tools'\nexport function HomePage() {}")
        self.write("src/GuestPage.tsx", "import { Panel } from 'other'\nexport function GuestPage() {}")
        self.assertFalse(self.build())
        self.write("src/GuestPage.tsx", "export function GuestPage() {}")
        self.assertTrue(self.build())
        self.write("src/Tools.ts", "export const Other = 42")
        self.assertFalse(self.build())

    def test_qualified_binding_no_global_alias_or_extra_reverse_links(self):
        self.write("src/worker.go", WORKER)
        self.doc("a", ["Apply"])
        self.doc("b", ["Apply"])
        link, = self.build(BINDING)
        self.assertEqual((link["qualified"], link["source"], link["candidate_count"]),
                         ("Worker.Apply", "configured", 2))
        self.assertEqual(len(self.anchors), 2)
        self.assertEqual(self.docs["docs/contracts/b.md"]["code_anchors"], [])
        self.assertEqual(self.anchors[link["anchor_id"]]["related_doc_ids"],
                         [self.docs[link["document"]]["id"]])
        self.assertEqual(self.report["occurrences"], 1)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(doctor_symbols(self.root, False), 0)
        self.assertIn("[resolved/configured] Apply", out.getvalue())

    def test_impact_follows_exact_reverse_link_without_expanding_other_methods(self):
        self.write("src/worker.go", WORKER)
        self.doc("a", ["Apply"])
        self.doc("b", ["Apply"])
        self.build(BINDING)
        manifest, local = load_index(self.root)
        for name, expected in (("Worker.Apply", ["docs/contracts/a.md"]), ("Store.Apply", [])):
            result, error = impact_analysis(self.root, manifest, local, symbol=name)
            self.assertIsNone(error)
            self.assertEqual([d["path"] for d in result["contracts"]], expected)
            self.assertEqual([d["symbol"] for d in result["code_anchors"]], [name])

    def test_stale_binding_blocks_unique_fallback_and_preserves_drift(self):
        self.write("src/worker.go", WORKER)
        self.doc("a", ["Apply"])
        self.assertFalse(self.build(BINDING.replace("Worker.Apply", "Missing.Apply")))
        self.assertEqual(self.report["unresolved_symbols"]["ambiguous"], ["demo:Apply"])
        self.assertTrue(self.build(BINDING))
        self.write("src/worker.go", "package worker\nfunc (s Store) Apply() error { return nil }")
        self.assertTrue(sync_index(self.root, quiet=True))
        report = symbol_report(self.root)
        self.assertEqual(report["resolutions"], [])
        self.assertEqual(report["issues"][0]["reason"], "invalid_binding")
        self.assertEqual(report["unresolved_symbols"]["explicit"], ["demo:Apply"])
        self.assertIn("anchor_unresolved", [d["drift_type"] for d in load_index(self.root)[0]["drift_findings"]])

    def test_binding_cannot_expand_policy_or_bypass_capacity(self):
        self.doc("a", ["Apply"])
        self.write("src/elsewhere.go", WORKER)
        for folder in ("outside", "src/private", "src/ignored", "src/tests"):
            self.write(f"{folder}/worker.go", WORKER)
            self.assertFalse(self.build(BINDING.replace("src/worker", f"{folder}/worker")))
            self.assertNotIn(f"{folder}/worker.go", [d["path"] for d in self.anchors.values()])
        self.write("src/HomePage.tsx", "export function HomePage() {}")
        self.write("src/worker.go", WORKER)
        self.config += "  code_anchor_cap_per_repo: 1\n"
        self.assertFalse(self.build(BINDING))
        self.assertEqual(self.report["issues"][0]["reason"], "capacity")

    def test_malformed_or_conflicting_bindings_fail_before_index_replacement(self):
        self.doc("a", ["Apply"])
        self.write("src/worker.go", WORKER)
        self.build(BINDING)
        for rule in (BINDING * 2, BINDING.replace("src/", "../"), BINDING.replace("worker.go", "*.go"),
                     BINDING.replace("Worker.Apply", "Other.Run"), BINDING.replace("evidence:", "reason:"),
                     BINDING + "    target: src/other.go\n"):
            with self.subTest(rule=rule), self.assertRaisesRegex(ValueError, "symbol_bindings"):
                self.build(rule)
        self.assertEqual(self.report, symbol_report(self.root))

    def test_unused_binding_and_existing_anchors(self):
        for name in ("one", "two"):
            self.write(f"src/{name}/HomePage.tsx", "export function HomePage() {}")
        self.doc("a", ["HomePage"])
        link, = self.build(BINDING + """  - document: docs/contracts/a.md
    symbol: HomePage
    target: src/one/HomePage.tsx
    evidence: This is the public entry point.
""")
        self.assertEqual(self.report["unused_symbol_bindings"], [0])
        self.assertEqual(len(self.anchors), 2)
        self.assertEqual(self.docs[link["document"]]["code_anchors"], [link["anchor_id"]])
