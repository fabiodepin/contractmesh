"""Regression tests for document intent before code, test and import resolution."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from contractmesh.cli.symbols import doctor_symbols, symbol_report
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import impact_analysis, load_index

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


class TestSymbolContext(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.write("contractmesh.yml", CONFIG)
        self.write(".contractmeshignore", "src/ignored/**\n")

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def build(self, body):
        self.write("docs/contracts/demo.md", body)
        self.assertTrue(sync_index(self.root, quiet=True))
        self.manifest, self.local = load_index(self.root)
        self.report = symbol_report(self.root)
        self.doc = next(d for d in self.manifest["documents"] if d["path"] == "docs/contracts/demo.md")
        self.conflicts = [i for i in self.manifest.get("drift_findings", [])
                          if i["drift_type"] == "declared_absence"]
        return {i["symbol"]: i for i in self.doc["symbol_diagnostics"]}

    def impacted(self, symbol):
        result, error = impact_analysis(self.root, self.manifest, self.local, symbol=symbol)
        self.assertIsNone(error)
        return [d["path"] for d in result["contracts"]]

    def test_absent_page_detects_conflict_without_promoting_it(self):
        text = "There is **no** security menu and **no** `TenantSecurityPage`."
        self.assertEqual(self.build(text)["TenantSecurityPage"]["category"], "absence")
        self.assertFalse(self.conflicts)
        self.write("src/pages/TenantSecurityPage.tsx", "export function TenantSecurityPage() {}")
        issue = self.build(text)["TenantSecurityPage"]
        self.assertEqual(issue["reason"], "context_only")
        self.assertTrue(issue["possible_contradiction"])
        self.assertEqual(self.conflicts[0]["path"], self.doc["path"])
        self.assertEqual(self.conflicts[0]["candidates"], ["src/pages/TenantSecurityPage.tsx"])
        self.assertFalse(self.doc["code_anchors"])
        self.assertEqual(self.impacted("TenantSecurityPage"), [])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(doctor_symbols(self.root, False), 0)
        self.assertIn("[WARN]", out.getvalue())
        self.assertFalse(sync_index(self.root, quiet=True))

    def test_label_beats_import_and_supplemental_component(self):
        self.write("src/Other.tsx", "import { Login } from 'other-sdk'")
        text = "The field placeholder is generic (`Login` / i18n `auth.emailPlaceholder`)."
        self.assertEqual(self.build(text)["Login"]["category"], "label")
        self.write("src/More.tsx", "export function Login() {}")
        issue = self.build(text)["Login"]
        self.assertEqual(issue["category"], "label")
        self.assertEqual(issue["candidates"], ["src/More.tsx"])
        self.assertEqual(self.report["contexts"][0]["mentions"][0]["line"], 1)
        self.assertNotIn("other-sdk", str(issue))
        self.assertFalse(self.conflicts)
        self.assertFalse(self.doc["code_anchors"])
        self.assertFalse(any(d.get("symbol") == "Login" for d in self.manifest["documents"]))

    def test_positive_occurrence_on_same_line_or_later_preserves_reference(self):
        self.write("src/More.tsx", "export function Login() {}\nexport function Message() {}")
        self.build("Label `Login`. Render `Login` here.\nNo `Message` in previews.\nSend `Message`.")
        self.assertEqual(len(self.doc["code_anchors"]), 2)
        self.assertFalse(self.conflicts)
        self.assertEqual(self.report["unique"], 0)
        mentions = self.doc["symbol_mentions"]
        self.assertEqual([m["category"] for m in mentions["Login"]], ["label", "reference"])
        self.assertEqual([m["column"] for m in mentions["Login"]], [7, 23])
        self.assertEqual([m["line"] for m in mentions["Message"]], [2, 3])

    def test_scope_across_documents_and_prose_overlap(self):
        self.write("src/Billing.java", "public class BillingService {}")
        self.write("docs/contracts/other.md", "BillingService posts invoices.")
        issue = self.build("No `BillingService`.")["BillingService"]
        self.assertEqual(issue["category"], "absence")
        self.assertEqual(len(self.doc["symbol_mentions"]["BillingService"]), 1)
        self.assertEqual(self.impacted("BillingService"), ["docs/contracts/other.md"])

    def test_explicit_anchor_and_configured_binding_have_priority(self):
        self.write("src/More.tsx", "export function Login() {}\nexport function Welcome() {}")
        self.write("contractmesh.yml", CONFIG + """symbol_bindings:
  - document: docs/contracts/demo.md
    symbol: Welcome
    target: src/More.tsx
    evidence: This feature renders the Welcome component.
""")
        self.build("---\nrelated_anchors:\n  - Login\n---\nUI labels `Login`, `Welcome`.")
        self.assertEqual(len(self.doc["code_anchors"]), 2)
        self.assertEqual(self.report["resolutions"][0]["qualified"], "Welcome")
        self.assertEqual(self.report["unused_symbol_bindings"], [])

    def test_stale_binding_cannot_be_hidden_by_a_label(self):
        self.write("contractmesh.yml", CONFIG + """symbol_bindings:
  - document: docs/contracts/demo.md
    symbol: Welcome
    target: src/Moved.tsx
    evidence: This feature renders the Welcome component.
""")
        self.assertEqual(self.build("UI label `Welcome`.")["Welcome"]["reason"], "invalid_binding")

    def test_same_name_in_tests_and_excluded_paths(self):
        self.write("src/test/java/LegacyTest.java", "public class LegacyTest {}")
        for folder in ("src/private", "src/ignored", "outside"):
            self.write(folder + "/Legacy.tsx", "export function Legacy() {}")
        self.build("There is no `Legacy` or `LegacyTest`.")
        self.assertFalse(self.conflicts)
        self.assertFalse(self.doc["test_anchors"])
        self.assertEqual(self.report["categories"], {"absence": 2})

    def test_suppressed_mentions_do_not_consume_capacity_or_create_ambiguity(self):
        self.write("contractmesh.yml", CONFIG + "  code_anchor_cap_per_repo: 1\n")
        self.write("src/one.tsx", "function Alpha() {}\nfunction Beta() {}\nfunction Zebra() {}")
        self.write("src/two.tsx", "function Beta() {}")
        self.build("UI labels `Alpha`, `Beta`. Render `Zebra`.")
        self.assertEqual(self.report["categories"], {"label": 2})
        self.assertFalse(self.report["unresolved_symbols"]["ambiguous"])
        self.assertEqual(len(self.doc["code_anchors"]), 1)
        self.assertTrue(self.doc["code_anchors"][0].endswith("#Zebra"))

    def test_other_document_cues_and_portuguese(self):
        self.write("src/ui.tsx", "\n".join(f"export function {name}() {{}}" for name in
                   ("Preview", "Host", "Native", "PrivateTmp", "Legacy", "Exibir", "Painel")))
        self.build("""The toolbar matches Acme `Preview` for layout.
HTTP header `Host`.
| Zone kind | `Native` only |
The systemd unit sets `PrivateTmp`.
Não existe `Legacy`. Rótulo `Exibir`. Abrir no `Painel`.
""")
        self.assertEqual(self.report["categories"], {"header": 1, "design_reference": 1, "literal": 1,
                                                     "configuration": 1, "absence": 1, "label": 1})
        self.assertEqual(len(self.doc["code_anchors"]), 1)
        self.assertTrue(self.doc["code_anchors"][0].endswith("#Painel"))

    def test_header_context_does_not_cross_a_sentence_boundary(self):
        self.write("src/Tools.tsx", "export function Host() {}")
        self.build("HTTP header `Host`. Render `Host` in the view.")
        self.assertEqual(len(self.doc["code_anchors"]), 1)
        self.assertEqual([m["category"] for m in self.doc["symbol_mentions"]["Host"]],
                         ["header", "reference"])

    def test_explicit_absence_and_implicit_label_in_separate_documents(self):
        self.write("src/Tools.tsx", "export function Login() {}")
        self.write("docs/contracts/other.md", "UI label `Login`.")
        self.build("---\nrelated_anchors:\n  - Login\n---\nThere is no `Login` in offline mode.")
        self.assertFalse(self.conflicts)
        self.assertEqual(self.impacted("Login"), ["docs/contracts/demo.md"])
        self.assertEqual(self.report["categories"], {"label": 1})

    def test_go_evidence_uses_nearby_operation_and_abstains_on_tie(self):
        call = 'package files\nimport "os"\nfunc write() { os.MkdirAll(dir, 0755) }'
        self.write("src/maildir.go", call)
        body = "`maildir-bind` creates parents via `MkdirAll`."
        first = self.build(body)["MkdirAll"]
        self.write("src/a.go", call)
        second = self.build(body)["MkdirAll"]
        self.assertEqual(first["evidence"], second["evidence"])
        self.assertIn("src/maildir.go", second["evidence"])
        self.write("src/more/maildir.go", call)
        third = self.build(body)["MkdirAll"]
        self.assertNotIn("src/a.go", third["evidence"])
        self.assertIn("3 eligible files", third["evidence"])
        self.assertFalse(self.doc["code_anchors"])
