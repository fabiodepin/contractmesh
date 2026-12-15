"""Semantic hints, document-level decisions, and provenance at index time."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from contractmesh.cli.symbols import doctor_symbols, symbol_report
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_manifest import load_workspace_manifest, validate_manifest
from contractmesh.engine.workspace_search import index_status, load_index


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
    - src/**
    - docs/**
  exclude:
    - src/private/**
  drift: true
"""

RULE = """  - document: docs/contracts/demo.md
    symbol: Result
    category: external
    provider: Upstream
    evidence: Upstream Response.php:12 defines Result.
"""


class TestSymbolRules(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.write("contractmesh.yml", CONFIG)
        self.write(".contractmeshignore", "Ignored.java\n")

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def build(self, text, rules=""):
        self.write("docs/contracts/demo.md", text)
        if rules:
            self.write("contractmesh.yml", CONFIG + "symbol_rules:\n" + rules)
        self.assertTrue(sync_index(self.root, quiet=True))
        self.manifest, _ = load_index(self.root)
        self.report = symbol_report(self.root)
        return {i["symbol"]: i for i in self.report["issues"]
                if i["document"] == "docs/contracts/demo.md"}

    def test_fields_constants_translations_and_visual_comparisons(self):
        self.write("src/job.go", """package scheduler
type Job struct {
    Priority int
}
func inspect() {
    var job queue.Task
    use(job.Attempts)
    job.Execute()
}
""")
        self.write("src/Plan.java", '''class Plan {
    static final String DEFAULT_NAME = "Retail";
    String mode = choose("Regional");
}''')
        self.write("src/form.php", "<?php\nreturn $lang->t('Updated');")
        self.write("src/ui.tsx", "const title = i18n.t('Welcome')")
        items = self.build("""Read `Attempts` and `Priority`, then `Execute`. Default name: `Retail`.
| Delivery mode | `Regional` |
Show `Updated` and `Welcome`.
The toolbar matches Acme `CompactList` for button positions.""")
        self.assertEqual(items["Attempts"]["category"], "field")
        self.assertIn("queue.Task.Attempts", items["Attempts"]["evidence"])
        self.assertIn("Job.Priority", items["Priority"]["evidence"])
        self.assertIn("src/job.go:7", items["Attempts"]["evidence"])
        self.assertEqual(items["Execute"]["category"], "unclassified")
        self.assertEqual(items["Retail"]["category"], "literal")
        self.assertIn("DEFAULT_NAME", items["Retail"]["evidence"])
        self.assertEqual(items["Regional"]["category"], "literal")
        for name in ("Updated", "Welcome"):
            self.assertEqual(items[name]["category"], "translation")
        self.assertEqual(items["CompactList"]["category"], "design_reference")
        self.assertEqual(self.report["classification_sources"], {"inferred": 7, "unknown": 1})
        self.assertEqual(self.report["unique"], 8)

    def test_ignores_non_code_and_out_of_scope_sources(self):
        self.write("src/billing.ts", """// t('Comment')
const raw = "t('Nested')";
const ignored = 't("Text")';""")
        self.write("src/blurb.php", "<?php /* $translator->t('Hidden') */")
        self.write("src/job.go", """package app
func a() { var obj pkg.Record }
func b() { print(obj.Fallback) }
""")
        self.write("src/ignored.test.ts", "t('Ignored')")
        self.write("src/private/Hidden.java", 'String STATUS = "Forbidden";')
        self.write("src/Ignored.java", 'String TITLE = "Filtered";')
        self.write("outside.ts", "t('Outside')")
        (self.root / "src/link.ts").symlink_to(self.root / "outside.ts")
        names = "Comment Nested Text Hidden Fallback Ignored Forbidden Filtered Outside".split()
        items = self.build("Default values " + " ".join(f"`{name}`" for name in names))
        self.assertEqual(set(items), set(names))
        self.assertTrue(all(i["category"] == "unclassified" for i in items.values()))

    def test_configured_evidence_is_scoped_and_does_not_clear_explicit_drift(self):
        self.write("docs/contracts/other.md", "Also mentions `Result`.")
        items = self.build("---\nrelated_anchors:\n  - Result\n---\n# API", RULE)
        self.assertEqual(items["Result"]["origin"], "explicit")
        self.assertEqual(items["Result"]["classification_source"], "configured")
        self.assertEqual(items["Result"]["inference"], {"category": "unclassified"})
        self.assertNotIn("reviewed_by", items["Result"])
        self.assertEqual(self.report["categories"], {"mixed": 1})
        self.assertEqual(self.report["classification_sources"], {"configured": 1, "unknown": 1})
        self.assertTrue(any(i["drift_type"] == "anchor_unresolved"
                            for i in self.manifest["drift_findings"]))
        self.assertEqual(index_status(self.root)["symbol_classification_sources"],
                         self.report["classification_sources"])
        self.assertFalse(sync_index(self.root, quiet=True))

    def test_human_decision_preserves_inference_and_refreshes_cache(self):
        self.write("src/form.ts", "t('Result')")
        initial = self.build("The `Result` field.", RULE)
        self.assertEqual(initial["Result"]["inference"]["category"], "translation")
        reviewed = RULE + "    reviewed_by: test-reviewer\n    reviewed_on: 2026-01-31\n"
        self.write("contractmesh.yml", CONFIG + "symbol_rules:\n" + reviewed)
        self.assertTrue(sync_index(self.root, quiet=True))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(doctor_symbols(self.root, False), 0)
        self.assertIn("test-reviewer", out.getvalue())
        self.assertIn("automatic category: translation", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(doctor_symbols(self.root, True), 0)
        item = json.loads(out.getvalue())["issues"][0]
        self.assertEqual(item["classification_source"], "reviewed")
        self.assertEqual(item["category"], "external")
        self.assertEqual(item["inference"]["category"], "translation")
        self.write("contractmesh.yml", CONFIG)
        self.assertTrue(sync_index(self.root, quiet=True))
        self.assertEqual(symbol_report(self.root)["categories"], {"translation": 1})

    def test_ambiguity_and_real_declarations_take_precedence(self):
        self.write("src/one.tsx", "export function Result() {}")
        duplicate = self.write("src/two.tsx", "export function Result() {}")
        self.write("src/three.tsx", "export function Another() {}")
        items = self.build("`Result`", RULE + RULE.replace("Result", "Another"))
        self.assertEqual(items["Result"]["classification_source"], "structural")
        self.assertEqual(items["Result"]["category"], "ambiguous")
        self.assertEqual(self.report["unused_symbol_rules"], [0, 1])
        duplicate.unlink()
        self.assertTrue(sync_index(self.root, quiet=True))
        self.assertEqual(symbol_report(self.root)["issues"], [])

    def test_invalid_rules_rejected_before_replacing_index(self):
        self.build("Use `Result`")
        bad_rules = [
            RULE + RULE, RULE.replace("external", "unknown_category"),
            RULE.replace("docs/contracts/demo.md", "../out.md"),
            RULE.replace("demo.md", "*.md"),
            RULE.replace("provider: Upstream", "provider: "),
            RULE.replace("evidence:", "details:"),
            RULE + "    reviewed_by: someone\n",
            RULE + "    reviewed_by: false\n    reviewed_on: 2026-01-01\n",
            RULE + "    reviewed_by: someone\n    reviewed_on: 2026-02-31\n",
            RULE + "    category: header\n",
        ]
        for rule in bad_rules:
            with self.subTest(rule=rule):
                self.write("contractmesh.yml", CONFIG + "symbol_rules:\n" + rule)
                self.assertTrue(validate_manifest(self.root, load_workspace_manifest(self.root)))
                with self.assertRaisesRegex(ValueError, "symbol_rules"):
                    sync_index(self.root, quiet=True)
        self.assertEqual(self.report, symbol_report(self.root))
