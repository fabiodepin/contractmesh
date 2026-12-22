"""Use suggestions stay separate from confirmed links throughout retrieval."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from contractmesh.cli.symbols import doctor_symbols, symbol_report
from contractmesh.engine.preflight_change import preflight_change
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import impact_analysis, index_status, load_index

CONFIG = """name: demo
repos:
  - path: .
    name: worker
docs:
  contracts:
    - docs/contracts
index:
  mode: allowlist
  include:
    - docs/**
    - internal/**
  exclude:
    - internal/private/**
  drift: true
"""
QUEUE = '''package jobs
import "os"
func SetupQueue() { os.RemoveAll(old) }
func ClearQueue() {
    // } os.RemoveAll(fake)
    if ready { os.RemoveAll(dir) }
}
func Later() {}
'''
METRICS = '''package jobs
import "syscall"
func readMetrics() {
    var st syscall.Statfs_t
    MeasureCapacity(st.Blocks, st.Bavail, int64(st.Bsize))
}
func MeasureCapacity(blocks, bavail uint64, size int64) {}
'''
ACTION = "Run `queue-clear` via `RemoveAll`."
CAPACITY = "Compute capacity from `Blocks - reserved`. Free space uses `Bavail`."


class TestLocalUsages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.write("contractmesh.yml", CONFIG)
        self.write(".contractmeshignore", "internal/ignored/**\n")

    def write(self, path, text):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def build(self, body, extra=""):
        self.write("docs/contracts/tasks.md", f"---\nid: TASK-001\n{extra}---\n# Tasks\n{body}\n")
        sync_index(self.root, force=True, quiet=True)
        self.manifest, local = load_index(self.root)
        self.args = self.root, self.manifest, local
        self.report = symbol_report(self.root)
        return self.report["local_usages"]

    def impact(self, **kwargs):
        result, err = impact_analysis(*self.args, **kwargs)
        self.assertIsNone(err)
        return result

    def test_operation_matches_a_call_and_preserves_the_graph(self):
        self.write("internal/queue.go", QUEUE)
        self.write("internal/a.go", 'import "os"\nfunc Cleanup() { os.RemoveAll(dir) }')
        usage, = self.build(ACTION)
        self.assertEqual(usage["qualified_symbol"], "os.RemoveAll")
        self.assertEqual((usage["function"], usage["function_line"], usage["line"]), ("ClearQueue", 4, 6))
        self.assertEqual((usage["document_line"], usage["external_id"]), (5, "TASK-001"))
        self.assertEqual(usage["trust_level"], "inferred")
        self.assertEqual(index_status(self.root)["local_usage_count"], 1)
        self.assertEqual(self.report["categories"], {"external": 1})
        self.assertEqual(self.report["unique"], 1)
        self.assertEqual(self.report["resolutions"], [])
        for doc in self.manifest["documents"]:
            self.assertFalse(doc.get("related_doc_ids") or doc.get("code_anchors"))
            self.assertNotEqual(doc.get("symbol"), "RemoveAll")
        for symbol in ("ClearQueue", "RemoveAll", "os.RemoveAll"):
            impact = self.impact(symbol=symbol)
            self.assertEqual(impact["local_usages"], [usage])
            self.assertFalse(impact["contracts"])
            original = {**self.manifest, "local_usages": []}
            baseline, _ = impact_analysis(self.root, original, self.args[2], symbol=symbol)
            self.assertEqual({**impact, "local_usages": []}, baseline)
        for symbol in ("SetupQueue", "Later", "Cleanup", "ClearQue"):
            self.assertFalse(self.impact(symbol=symbol)["local_usages"])
        self.assertFalse(self.impact(symbol="ClearQueue", repo="other")["local_usages"])
        self.assertEqual(self.impact(query="TASK-001")["local_usages"], [usage])
        self.assertEqual(self.impact(query="ClearQueue", repo="worker")["local_usages"], [usage])

    def test_typed_field_names_the_reader_and_the_direct_consumer(self):
        self.write("internal/stats.go", METRICS)
        usage, = self.build(CAPACITY)
        self.assertEqual(usage["kind"], "field_argument")
        self.assertEqual(usage["qualified_symbol"], "syscall.Statfs_t.Bavail")
        self.assertEqual((usage["function"], usage["function_line"], usage["line"]), ("readMetrics", 3, 5))
        self.assertEqual((usage["local_symbol"], usage["anchor_line"]), ("MeasureCapacity", 7))
        self.assertIn("Blocks", usage["reason"])
        self.assertEqual(self.impact(symbol="MeasureCapacity")["local_usages"], [usage])
        self.assertEqual(self.impact(symbol="readMetrics")["local_usages"], [usage])
        self.assertEqual(self.impact(symbol="syscall.Statfs_t.Bavail")["local_usages"], [usage])
        self.assertFalse(self.impact(symbol="MeasureCapacity")["contracts"])
        self.assertNotIn("var st", json.dumps(usage))

    def test_generic_multiline_and_context_only_mentions_do_not_vote(self):
        self.write("internal/queue.go", QUEUE)
        for text in ("Use `RemoveAll`.", "`queue-clear`\nUse `RemoveAll`.",
                     "Run `queue-create` via `RemoveAll`.", "`queue-clear` UI label `RemoveAll`.",
                     "`queue-clear` UI label `RemoveAll`.\nUse `RemoveAll`."):
            with self.subTest(text=text):
                self.assertFalse(self.build(text))

    def test_ties_within_a_file_and_across_files_abstain(self):
        self.write("internal/queue.go", QUEUE + "func ClearQueueCache() { os.RemoveAll(cache) }\n")
        self.assertFalse(self.build(ACTION))
        self.write("internal/queue.go", QUEUE)
        self.write("internal/other/queue.go", QUEUE)
        self.assertFalse(self.build(ACTION))
        self.assertEqual(self.report["issues"][0]["evidence_selection"]["status"], "tied")

    def test_masks_function_boundaries_imports_and_shadowing(self):
        for body in ('var fake = `os.RemoveAll(dir)`', '/* os.RemoveAll(dir) */',
                     'os := adapter; os.RemoveAll(dir)', 'func() { os.RemoveAll(dir) }()',
                     'client.os.RemoveAll(dir)', 'client . os.RemoveAll(dir)', '_, os := makePair(); os.RemoveAll(dir)',
                     'os, err := makePair(); os.RemoveAll(dir)'):
            with self.subTest(body=body):
                code = 'import "os"\nfunc ClearQueue() { ' + body + ' }\nvar result = os.RemoveAll(dir)'
                self.write("internal/queue.go", code)
                self.assertFalse(self.build(ACTION))
        for prefix in ('// import "os"', 'import fake "os"', 'var s = `import "os"`'):
            self.write("internal/queue.go", prefix + '\nfunc ClearQueue() { os.RemoveAll(dir) }')
            self.assertFalse(self.build(ACTION))

    def test_field_requires_typed_direct_flow_and_independent_clues(self):
        self.write("internal/stats.go", METRICS)
        for text in ("Only `Bavail`.", "Check `Blocks` and `Bavail`.", "Free capacity is `Bavail`."):
            self.assertFalse(self.build(text))
        for code in (METRICS.replace("syscall.Statfs_t", "Local"),
                     METRICS.replace('import "syscall"', '// import "syscall"'),
                     METRICS.replace("st.Bavail", "convert(st.Bavail)"),
                     METRICS.replace("bavail uint64", "other uint64"),
                     METRICS.replace("    MeasureCapacity", "    st := other\n    MeasureCapacity"),
                     METRICS.replace("    MeasureCapacity", "    obj.MeasureCapacity"),
                     METRICS.replace("    var st", "    MeasureCapacity := custom\n    var st"),
                     METRICS.replace("    var st syscall.Statfs_t", "    if ok { var st syscall.Statfs_t }"),
                     METRICS.replace("st.Blocks", "other.Blocks"),
                     METRICS.replace("    MeasureCapacity", "    MeasureCapacity := custom\n    MeasureCapacity")):
            with self.subTest(code=code):
                self.write("internal/stats.go", code)
                self.assertFalse(self.build(CAPACITY))

    def test_policy_exclusions_and_missing_target_anchor(self):
        for rel in ("private/queue.go", "ignored/queue.go", "queue_test.go", "tests/queue.go"):
            self.write("internal/" + rel, QUEUE)
        self.assertFalse(self.build(ACTION))
        self.write("internal/queue.go", QUEUE)
        self.write("contractmesh.yml", CONFIG + "  code_anchor_cap_per_repo: 1\n")
        self.assertFalse(self.build(ACTION))
        self.assertTrue(self.manifest["build_stats"]["code_anchors_truncated"])

    def test_second_operation_and_label_do_not_leak_across_documents(self):
        self.write("internal/queue.go", QUEUE)
        self.write("docs/contracts/other.md", "---\nid: TASK-002\n---\nRun `queue-setup` via `RemoveAll`.")
        self.write("docs/contracts/label.md", "`queue-clear` UI label `RemoveAll`.")
        usages = self.build(ACTION)
        self.assertEqual(len(usages), 2)
        for function, external_id in (("ClearQueue", "TASK-001"), ("SetupQueue", "TASK-002")):
            suggestion, = self.impact(symbol=function)["local_usages"]
            self.assertEqual(suggestion["external_id"], external_id)
        self.assertEqual(self.report["categories"], {"mixed": 1})

    def test_legacy_index_has_no_suggestions(self):
        self.write("internal/queue.go", QUEUE)
        self.build(ACTION)
        self.manifest.pop("local_usages")
        self.manifest["build_stats"].pop("local_usage_count")
        self.assertFalse(self.impact(symbol="ClearQueue")["local_usages"])

    def test_rules_and_explicit_drift_remain_independent(self):
        self.write("internal/queue.go", QUEUE)
        self.build(ACTION, "related_anchors:\n  - RemoveAll\n")
        self.assertTrue(self.report["unresolved_symbols"]["explicit"])
        self.assertTrue(any(d["drift_type"] == "anchor_unresolved" for d in self.manifest["drift_findings"]))
        self.write("contractmesh.yml", CONFIG + """symbol_rules:
  - document: docs/contracts/tasks.md
    symbol: RemoveAll
    category: external
    provider: Other
    evidence: See external task reference.
""")
        self.assertFalse(self.build(ACTION))
        self.assertEqual(self.report["issues"][0]["classification_source"], "configured")

    def test_cli_and_preflight_keep_suggestions_separate(self):
        self.write("internal/queue.go", QUEUE)
        self.write("internal/stats.go", METRICS)
        usages = self.build(ACTION + "\n" + CAPACITY)
        self.assertEqual(len(usages), 2)
        for kwargs, count in (({"symbols": ["ClearQueue", "MeasureCapacity"]}, 2),
                              ({"paths": ["internal/stats.go"]}, 1), ({"contract_ids": ["TASK-001"]}, 2)):
            result, err = preflight_change(*self.args, **kwargs)
            self.assertIsNone(err)
            self.assertEqual(len(result["details"]["local_usages"]), count)
            if "symbols" in kwargs:
                self.assertFalse(result["details"]["contracts"])
        self.assertEqual(len(self.impact(query="TASK-001", limit=1)["local_usages"]), 1)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(doctor_symbols(self.root, False), 0)
        self.assertIn("Inferred local usage suggestions", out.getvalue())
        self.assertIn("readMetrics at internal/stats.go:5", out.getvalue())
        self.assertIn("passed to MeasureCapacity at line 7", out.getvalue())
