"""Regression tests for classification, test evidence and CLI diagnostics."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from contractmesh.cli.symbols import doctor_symbols, symbol_report
from contractmesh.engine.preflight_change import preflight_change
from contractmesh.engine.workspace_search import load_index, run_build, related_tests, impact_analysis


class SymbolDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.write("contractmesh.yml", """name: sample
repos:
  - path: .
    name: app
docs:
  contracts:
    - docs/contracts
index:
  mode: allowlist
  include:
    - src/**
    - docs/**
  exclude:
    - src/private/**
  drift: true
""")

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def build(self, body):
        self.write("docs/contracts/sample.md", "---\nid: SAMPLE-001\n---\n# Sample\n" + body)
        run_build(self.root)
        manifest, local = load_index(self.root)
        self.args = self.root, manifest, local
        self.contract = next(d for d in manifest["documents"] if d["kind"] == "contract")
        self.issues = {i["symbol"]: i for i in self.contract["symbol_diagnostics"]}
        self.report = symbol_report(self.root)
        self.tests = [d for d in manifest["documents"] if d["kind"] == "test_anchor"]

    def test_test_links_and_retrieval(self):
        self.write("src/test/java/CheckTest.java", "public class CheckTest {}")
        self.build("Run `CheckTest` and repeat `CheckTest`.")
        self.assertEqual(self.contract["code_anchors"], [])
        self.assertEqual(self.contract["test_anchors"], [self.tests[0]["id"]])
        self.assertEqual(self.tests[0]["related_doc_ids"], [self.contract["id"]])
        self.assertEqual(self.report["unique"], 0)
        self.assertEqual(len(self.report["test_links"]), 1)
        for fn, kwargs, key in [(related_tests, {"query": "SAMPLE-001"}, "related_tests"),
                                (impact_analysis, {"query": "SAMPLE-001"}, "test_anchors"),
                                (preflight_change, {"contract_ids": ["SAMPLE-001"]}, "test_anchors")]:
            result, error = fn(*self.args, **kwargs)
            self.assertIsNone(error)
            refs = result.get("details", result)[key]
            self.assertEqual(len(refs), 1)
            self.assertEqual(refs[0]["kind"], "test_anchor")
            self.assertEqual(refs[0]["match"], "document_reference")

    def test_homonymous_tests_remain_ambiguous(self):
        for folder in ("first", "second"):
            self.write(f"src/test/java/{folder}/CheckTest.java", "class CheckTest {}")
        self.build("Run `CheckTest`.")
        self.assertEqual(self.report["test_links"], [])
        self.assertEqual(self.issues["CheckTest"]["category"], "ambiguous")
        self.assertEqual(len(self.issues["CheckTest"]["candidates"]), 2)

    def test_import_evidence_and_context(self):
        self.write("src/Client.java", "import java.time.Clock;\nimport example.internal.Widget;")
        self.write("src/Other.java", "package example.internal;")
        self.write("src/widgets.tsx", "import { Clock, Send } from 'icons'\n"
                   "import { Panel } from './local'\n// import { Fake } from 'pkg'")
        self.write("src/private/Hidden.java", "import secret.Hidden;")
        self.write("src/task.go", 'import "os"\nfunc task(){ os.MkdirAll("dir", 0) }')
        self.build("`Clock` `Send` `Fake` `Widget` `Panel` `Hidden` `MkdirAll`\n"
                   "The systemd unit sets `PrivateTmp`.\nHTTP header `Host`.\nUI labels `Starter`.\n")
        self.assertEqual(self.issues["Clock"]["packages"], ["icons", "java.time"])
        for name in ("Panel", "Hidden", "Widget", "Fake"):
            self.assertEqual(self.issues[name]["category"], "unclassified")
        self.assertEqual(self.report["categories"], {"external": 3, "unclassified": 4,
                                                    "configuration": 1, "header": 1, "label": 1})
        self.assertEqual(self.report["unique"], 10)
        self.assertEqual(self.contract["code_anchors"], [])

    def test_explicit_import_keeps_drift(self):
        self.write("src/Client.java", "import java.time.Clock;")
        self.write("docs/contracts/second.md",
                   "---\nid: SECOND-001\nrelated_anchors:\n  - Clock\n---\n# Clock")
        self.build("Uses `Clock`.")
        self.assertEqual(self.report["unique"], 1)
        self.assertEqual(self.report["occurrences"], 2)
        self.assertEqual(self.report["unresolved_symbols"]["explicit"], ["app:Clock"])
        self.assertTrue(any(d["drift_type"] == "anchor_unresolved" for d in self.args[1]["drift_findings"]))

    def test_doctor_read_only(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(doctor_symbols(self.root, False), 1)
        self.assertIn("sync --force", err.getvalue())
        self.build("See `Unknown`.")
        for as_json in (True, False):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(doctor_symbols(self.root, as_json), 0)
            if as_json:
                self.assertEqual(json.loads(buf.getvalue()), self.report)
            else:
                self.assertIn("[inferred/unclassified] Unknown", buf.getvalue())
