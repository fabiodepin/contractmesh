"""Document-specific evidence in an indexed workspace, including ties and exclusions."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from contractmesh.cli.symbols import doctor_symbols, symbol_report
from contractmesh.engine.evidence_selection import Evidence, EvidenceContext
from contractmesh.engine.sync import sync_index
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
    - docs/**
    - src/**
  exclude:
    - src/private/**
  drift: true
"""


class TestEvidenceSelection(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.write("contractmesh.yml", CONFIG)
        self.write(".contractmeshignore", "src/ignored/**\n")

    def write(self, relative, body):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")

    def doc(self, name, text, anchor=None):
        front = f"related_anchors:\n  - {anchor}\n" if anchor else ""
        self.write(f"docs/contracts/{name}.md", f"---\nid: DOC-{name.upper()}\n{front}---\n# Example\n{text}\n")

    def build(self):
        self.assertTrue(sync_index(self.root, quiet=True))
        self.report = symbol_report(self.root)
        manifest, _ = load_index(self.root)
        self.docs = {Path(d["path"]).stem: d for d in manifest["documents"] if d["kind"] == "contract"}
        self.issues = {(Path(row["document"]).stem, row["symbol"]): row for row in self.report["issues"]}

    def selection(self, doc, name):
        return self.issues[doc, name]["evidence_selection"]

    def test_explicit_anchor_beats_module_and_inferred_links_never_vote(self):
        self.write("src/icons/Picker.tsx", "import {\n  Icon as Clock,\n} from 'icons'\nexport function Picker() {}")
        self.write("src/jobs/QueueService.java", "package jobs;\nimport java.time.Clock;\npublic class QueueService {}")
        self.doc("api", "`icons` also uses `Clock`.", "QueueService")
        self.doc("ui", "See `Clock`.", "Picker")
        self.doc("unrelated", "See `Picker`.\nSee `Clock`.")
        self.build()
        for doc, package, line in (("api", "java.time", 2), ("ui", "icons", 2)):
            issue = self.issues[doc, "Clock"]
            self.assertEqual(issue["packages"], [package])
            selection = issue["evidence_selection"]
            self.assertEqual(selection["scope"], "explicit_anchor")
            self.assertEqual(selection["top"][0]["line"], line)
            self.assertEqual(selection["candidate_count"], 2)
            self.assertEqual(len(selection["alternatives"]), 1)
            self.assertNotEqual(selection["alternatives"][0]["package"], package)
        self.assertEqual(self.selection("unrelated", "Clock")["status"], "tied")
        self.assertEqual(self.issues["unrelated", "Clock"]["packages"], ["icons", "java.time"])
        self.assertEqual(self.report["external_evidence_scopes"], {"explicit_anchor": 2, "global": 1})
        self.assertEqual(index_status(self.root)["external_evidence_scopes"], self.report["external_evidence_scopes"])
        self.assertEqual(self.report["resolutions"], [])
        self.assertTrue(all(len(doc["code_anchors"]) == 1 for doc in self.docs.values()))

    def test_operation_has_local_scope_and_ignores_label_mentions(self):
        self.write("src/icons/Panel.tsx", "import { Clock } from 'icons'")
        self.write("src/DomainKeyService.java", "import java.time.Clock;")
        self.doc("keys", "In `icons` the label `Clock`.\nPin `domain_key_at` via `Clock`.")
        self.doc("plain", "`domain_key_at` is recorded.\nUse `Clock`.")
        self.build()
        selected = self.selection("keys", "Clock")
        self.assertEqual(selected["scope"], "operation")
        self.assertEqual(selected["top"][0]["matched_terms"], ["domain"])
        self.assertEqual(self.issues["keys", "Clock"]["packages"], ["java.time"])
        self.assertEqual(self.selection("plain", "Clock")["status"], "tied")

    def test_named_module_alias_and_policy(self):
        for folder in ("old", "signature_limit"):
            self.write(f"src/{folder}/Settings.php", "<?php\nuse Vendor\\Options as AppConfig;")
        for folder in ("private", "ignored", "tests"):
            self.write(f"src/{folder}/Settings.php", "<?php\nuse Hidden\\AppConfig;")
        self.doc("prefs", "`signature_limit` reads `AppConfig`.")
        self.build()
        selected = self.selection("prefs", "AppConfig")
        self.assertEqual(selected["scope"], "module")
        self.assertEqual(selected["candidate_count"], 2)
        self.assertEqual(selected["top"][0]["path"], "src/signature_limit/Settings.php")
        self.assertEqual(selected["top"][0]["line"], 2)
        self.assertNotIn("Hidden", json.dumps(self.report))

    def test_go_call_uses_adjacent_command_and_matching_function(self):
        self.write("src/accounts.go", 'import "os"\nfunc clear() { os.RemoveAll(dir) }')
        self.write("src/queue.go", 'import "os"\nvar sep = `/\\`\n'
                   'func PrepareQueue() { os.RemoveAll(dir) }\nfunc ClearQueue() { os.RemoveAll(dir) }')
        self.doc("queue", "After `accounts-create` the `queue-clear` command calls `RemoveAll`.")
        self.build()
        selected = self.selection("queue", "RemoveAll")
        self.assertEqual(selected["candidate_count"], 2)
        self.assertEqual(selected["top"][0]["path"], "src/queue.go")
        self.assertEqual(selected["top"][0]["line"], 4)
        self.assertEqual(selected["top"][0]["kind"], "os_call")

    def test_go_comment_and_raw_imports_cannot_qualify_calls(self):
        self.write("src/comment.go", '/*\nimport "os"\n*/\nfunc fake() { os.MkdirAll(dir, 0) }')
        self.write("src/raw.go", 'var s = `\nimport "os"\n`\nfunc fake() { os.MkdirAll(dir, 0) }')
        self.write("src/real.go", 'import (\n "fmt"\n "os"\n)\nfunc real() { os.RemoveAll(dir) }')
        self.doc("job", "Use `MkdirAll` and `RemoveAll`.")
        self.build()
        self.assertEqual(self.issues["job", "MkdirAll"]["category"], "unclassified")
        self.assertEqual(self.selection("job", "RemoveAll")["top"][0]["path"], "src/real.go")

    def test_embedded_php_requires_matching_real_import_and_document_context(self):
        self.write("src/mailbox_bootstrap.go", r"""package job
// `$c->get(\Vendor\ConfigApi::class)`
func prefs() string {
    return `/* $c->get(\Vendor\ConfigApi::class) */
    $s = $c->get(\Vendor\ConfigApi::class);
    $r = $c->get(\Vendor\MissingApi::class); // SAMPLE_PRIVATE_TEXT
    $f = $c->get(\Vendor\OtherApi::class);`
}""")
        self.write("src/old.php", "<?php\nuse Vendor\\ConfigApi;\nuse Vendor\\Real as OtherApi;")
        self.doc("job", "PHP `ConfigApi`, `MissingApi` and `OtherApi` for `mailbox_ready`.")
        self.doc("plain", "`ConfigApi` for `mailbox_ready`.")
        self.doc("unrelated", "PHP `ConfigApi`.")
        self.doc("separate", "PHP `ConfigApi`.\nRead `ConfigApi` for `mailbox_ready`.")
        self.build()
        selected = self.selection("job", "ConfigApi")
        self.assertEqual(selected["top"][0]["kind"], "embedded_php")
        self.assertEqual(selected["top"][0]["line"], 5)
        self.assertEqual(selected["alternatives"][0]["path"], "src/old.php")
        for doc in ("plain", "unrelated", "separate"):
            self.assertEqual(self.selection(doc, "ConfigApi")["candidate_count"], 1)
        self.assertEqual(self.issues["job", "MissingApi"]["category"], "unclassified")
        self.assertEqual(self.selection("job", "OtherApi")["candidate_count"], 1)
        self.assertNotIn("SAMPLE_PRIVATE_TEXT", json.dumps(self.report))
        self.assertFalse(self.docs["job"]["code_anchors"])

    def test_tied_locations_are_stable_bounded_and_visible(self):
        for n in range(12):
            self.write(f"src/Job{n:02}.java", "import java.time.Clock;")
        self.doc("time", "Use `Clock`.")
        self.build()
        selected = self.selection("time", "Clock")
        self.assertEqual(selected["candidate_count"], 12)
        self.assertEqual(selected["top_count"], 12)
        self.assertEqual(len(selected["top"]), 8)
        self.assertEqual(selected["alternatives"], [])
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(doctor_symbols(self.root, False), 0)
        self.assertIn("[global]", buffer.getvalue())
        self.assertIn("tied: src/Job00.java:1", buffer.getvalue())
        self.assertIn("9 more tied locations", buffer.getvalue())

    def test_alternative_sample_preserves_a_rare_package(self):
        examples = [Evidence(f"api/{n:02}.java", 2, "import", "java.time") for n in range(20)]
        examples.append(Evidence("web/icon.ts", 4, "import", "icons"))
        repos = {e.path: e.path.split("/")[0] for e in examples}
        doc = {"repo": "api", "symbol_resolutions": {
            "Job": {"source": "configured", "target": examples[0].path},
        }}
        context = EvidenceContext.for_document(doc, "", {}, repos)
        selection = context.select("Clock", examples)["evidence_selection"]
        self.assertEqual(selection["candidate_count"], 21)
        self.assertEqual(len(selection["alternatives"]), 8)
        self.assertEqual(selection["alternatives"][-1]["package"], "icons")
        self.assertEqual(selection["alternatives"][-1]["scope"], "global")

    def test_configured_evidence_survives_with_automatic_choice_separate(self):
        self.write("contractmesh.yml", CONFIG + """symbol_rules:
  - document: docs/contracts/time.md
    symbol: Clock
    category: external
    provider: Other
    evidence: See upstream clock contract.
""")
        self.write("src/Widget.tsx", "import { Clock } from 'icons'")
        self.doc("time", "Use `Clock`.")
        self.build()
        item = self.issues["time", "Clock"]
        self.assertEqual(item["classification_source"], "configured")
        self.assertEqual(item["evidence"], "See upstream clock contract.")
        self.assertNotIn("evidence_selection", item)
        self.assertEqual(item["inference"]["evidence_selection"]["top"][0]["package"], "icons")
        self.assertFalse(self.report["external_evidence_scopes"])

    def test_repository_and_binding_preferences_are_independent_of_scan_order(self):
        left = Evidence("a/x.ts", 3, "import", "other")
        right = Evidence("z/y.ts", 8, "import", "icons")
        repos = {left.path: "a", right.path: "z"}
        doc = {"repo": "z"}
        for scope in ("repository", "explicit_anchor"):
            context = EvidenceContext.for_document(doc, "", {}, repos)
            choice = context.select("Clock", [left, right])
            self.assertEqual(choice, context.select("Clock", [right, left]))
            self.assertEqual(choice["evidence_selection"]["scope"], scope)
            self.assertEqual(choice["packages"], ["icons"])
            doc = {"repo": "a", "symbol_resolutions": {"Screen": {"source": "configured", "target": right.path}}}

    def test_translation_evidence_uses_the_same_context(self):
        for module in ("archive", "billing"):
            self.write(f"src/{module}/form.ts", "const greeting = t('Welcome')")
        self.doc("form", "`billing` shows `Welcome`.")
        self.build()
        self.assertEqual(self.selection("form", "Welcome")["top"][0]["path"], "src/billing/form.ts")
        self.assertFalse(self.report["external_evidence_scopes"])
