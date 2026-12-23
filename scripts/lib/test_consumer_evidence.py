"""Document-scoped consumer types, shorthand and API use sites."""
import tempfile
import unittest
from pathlib import Path

from contractmesh.cli.symbols import symbol_report
from contractmesh.engine.index_explain import explain_index_path
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_paths import workspace_layout
from contractmesh.engine.workspace_search import load_index

CONFIG = """name: sample
repos:
  - name: api
    path: api
  - name: viewer
    path: viewer
  - name: kiosk
    path: kiosk
docs:
  contracts:
    - docs/contracts
index:
  mode: allowlist
  include:
    - api/**
    - viewer/**
    - kiosk/**
  exclude:
    - viewer/private/**
    - api/private/**
  drift: true
"""
LIMIT = "  code_anchor_cap_per_repo: 1\n"
RESERVE = LIMIT + "  documented_anchor_reserve_per_repo: 3\n"
POINT = "viewer/src/system/types/chart/point.ts"
CONSUMER = "## Consumer (viewer)\n"
MODEL = """package example;
import example.data.EntryModel;
class EntryControllerImpl implements CrudController<EntryModel> {}"""
SPRING = "import org.springframework.security.core.context.SecurityContextHolder;\n"
CLEANUP = "Clear `SecurityContext`, `JobContext` and `UserContext`."


class ConsumerEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for name in ("api", "viewer", "kiosk"):
            (self.root / name).mkdir()
        self.write("contractmesh.yml", CONFIG)

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def build(self, body, extra=""):
        self.write("api/docs/contracts/chart.md", body)
        self.write("contractmesh.yml", CONFIG + extra)
        self.assertTrue(sync_index(self.root, quiet=True))
        self.index = {d["id"]: d for d in load_index(self.root)[0]["documents"]}
        self.doc = next(d for d in self.index.values() if d["path"] == "api/docs/contracts/chart.md")
        self.issues = {i["symbol"]: i for i in symbol_report(self.root)["issues"]
                       if i["document"] == self.doc["path"]}

    def pending(self, *symbols):
        for name in symbols:
            self.assertEqual(self.issues[name]["review_status"], "pending", self.issues[name])

    def advisory(self, name, category):
        row = self.issues[name]
        self.assertEqual(row["category"], category, row)
        self.assertEqual(row["review_status"], "explained")
        self.assertEqual(row["classification_source"], "inferred")
        self.assertNotIn(name, self.doc.get("symbol_resolutions", {}))
        return row["evidence_selection"]["top"]

    def setup_chart(self):
        self.write("viewer/src/components/AppChart.vue", "<template><main/></template>")
        self.write(POINT, "// Chart point\nexport interface Reading { value: number }\n")
        self.write("viewer/docs/contracts/chart.md", "# Chart\n")

    def test_explicit_repo_on_each_line_restores_an_export_with_reserve(self):
        self.setup_chart()
        self.write("api/docs/contracts/other.md", "Use `Reading`.")
        self.build("`viewer` uses `Reading`.", RESERVE)
        decision = self.doc["symbol_resolutions"]["Reading"]
        anchor = self.index[decision["anchor_id"]]
        self.assertEqual(decision["source"], "declaration")
        self.assertEqual(anchor["line_start"], 2)
        self.assertTrue(anchor["resolution_only"])
        self.assertTrue(anchor["uses_reserve"])
        self.assertEqual(anchor["related_doc_ids"], [self.doc["id"]])
        self.assertEqual(self.doc["code_anchors"], [anchor["id"]])
        info = explain_index_path(self.root, POINT)
        self.assertEqual(info["indexed_as"], "code_anchor")
        self.assertEqual(info["referenced_symbols"], ["Reading"])

    def test_consumer_needs_a_companion_contract_and_the_same_module(self):
        self.setup_chart()
        self.write("viewer/src/chart/layout.ts", "export interface StyleSpec { scale?: number; unit?: string }")
        self.write("viewer/src/admin/other.ts", "export interface Elsewhere {}")
        self.write("viewer/src/chart/internal.ts", "interface Internal {} const x: Internal = {};")
        self.write("viewer/private/chart/key.ts", "export interface Hidden {}")
        self.write("viewer/src/chart/test.spec.ts", "export interface MockType {}")
        self.build("`Reading`. `StyleSpec` + optional `scale` / `unit`.\n"
                   "See `Elsewhere`, `Internal`, `Hidden` and `MockType`.\n## Fluxo consumidor (viewer)", RESERVE)
        self.assertEqual(set(self.doc["symbol_resolutions"]), {"Reading", "StyleSpec"})
        self.assertIn("scale", self.doc["symbol_resolutions"]["StyleSpec"]["evidence"])
        self.pending("Elsewhere", "Internal", "Hidden", "MockType")
        self.build(CONSUMER + "`StyleSpec` + optional `missing` / `unit`.", RESERVE)
        self.pending("StyleSpec")
        self.build(CONSUMER + "Use `Reading`.", LIMIT)
        self.assertEqual(self.issues["Reading"]["reason"], "capacity")

    def test_heading_alone_cannot_supply_an_export_or_override_local_evidence(self):
        self.write("viewer/src/chart/point.ts", "export interface Reading {}")
        self.build(CONSUMER + "Use `Reading`.")
        self.pending("Reading")
        self.write("viewer/docs/contracts/chart.md", "Chart")
        self.write("api/src/chart/point.ts", "export interface Reading {}")
        self.build(CONSUMER + "Use `Reading`.")
        self.assertEqual(self.doc["symbol_resolutions"]["Reading"]["target"], "api/src/chart/point.ts")

    def test_consumer_cannot_supply_unsupported_properties_or_explicit_anchors(self):
        self.write("viewer/src/chart/point.ts", """export interface Reading {
    inner: { scale?: number }
    // scale?: number
}""")
        self.write("viewer/docs/contracts/chart.md", "Chart")
        self.build(CONSUMER + "Use `Reading` + optional `scale`.")
        self.pending("Reading")
        self.build("---\nrelated_anchors:\n  - Reading\n---\n" + CONSUMER + "Use `Reading`.")
        self.assertIn("explicit_unresolved", self.issues["Reading"]["review_reasons"])
        self.build(CONSUMER + "Label: `Reading`.")
        self.assertEqual(self.issues["Reading"]["category"], "label")
        self.assertFalse(self.doc["code_anchors"])

    def test_no_consumer_inference_from_unrelated_or_conflicting_mentions(self):
        self.setup_chart()
        for body in ("Deploy **viewer**. Use `Reading`.", "```\n" + CONSUMER + "```\nUse `Reading`.",
                     CONSUMER + "## Consumer (kiosk)\nUse `Reading`.",
                     CONSUMER + "Use `Reading` in `kiosk`.",
                     "Use `Reading` in `viewer`.\nElsewhere `Reading`."):
            with self.subTest(body=body):
                self.build(body, RESERVE)
                self.pending("Reading")
        self.write("viewer/src/chart/duplicate.ts", "export interface Reading {}")
        self.build(CONSUMER + "Use `Reading`.", RESERVE)
        self.assertEqual(self.issues["Reading"]["reason"], "ambiguous")

    def test_explain_separates_eligibility_from_last_build(self):
        self.setup_chart()
        self.assertIsNone(explain_index_path(self.root, POINT)["indexed_as"])
        self.build("Use `Reading`.", RESERVE)
        self.pending("Reading")
        info = explain_index_path(self.root, POINT)
        self.assertTrue(info["allowed"])
        self.assertTrue(info["collector_eligible"])
        self.assertIsNone(info["indexed_as"])
        self.assertEqual(info["why_not_indexed"], "absent_from_last_index")
        self.assertEqual(info["indexed_symbols"], [])
        self.build("Use `Reading`.")
        self.assertEqual(explain_index_path(self.root, POINT)["indexed_symbols"], ["Reading"])
        workspace_layout(self.root).manifest_path.write_text("invalid", encoding="utf-8")
        self.assertEqual(explain_index_path(self.root, POINT)["why_not_indexed"], "index_unreadable")

    def test_explain_records_test_anchors_and_honors_policy_before_manifest(self):
        path = "api/src/test/java/sample/OrderRulesTest.java"
        self.write(path, "class OrderRulesTest {}")
        self.build("See `OrderRulesTest`.")
        info = explain_index_path(self.root, path)
        self.assertEqual(info["indexed_as"], "test_anchor")
        self.write("contractmesh.yml", CONFIG.replace(
            "    - api/private/**", "    - api/src/test/**"))
        denied = explain_index_path(self.root, path)
        self.assertFalse(denied["allowed"])
        self.assertNotIn("indexed_symbols", denied)

    def test_explain_reports_only_the_symbols_that_fit(self):
        self.write(POINT, "export interface SampleA {}\nexport interface SampleB {}")
        self.build("Chart", LIMIT)
        info = explain_index_path(self.root, POINT)
        recorded = [d["symbol"] for d in self.index.values() if d["path"] == POINT]
        self.assertEqual(len(recorded), 1)
        self.assertEqual(info["indexed_symbols"], recorded)
        self.assertEqual(info["index_state"], "present")
        self.assertEqual(explain_index_path(self.root, self.doc["path"])["indexed_as"], "markdown_doc")

    def test_model_requires_typed_controller_and_unique_imported_declaration(self):
        self.write("api/src/EntryControllerImpl.java", MODEL)
        self.write("api/src/data/EntryModel.java", "package example.data;\npublic class EntryModel {}")
        self.build("`EntryControllerImpl`\nModelos `Other`, `Entry`.")
        item, = self.advisory("Entry", "model")
        self.assertEqual(item["path"], "api/src/data/EntryModel.java")
        self.assertEqual(item["line"], 2)
        self.assertIn("EntryControllerImpl", self.issues["Entry"]["evidence"])
        self.assertFalse(any(a["symbol"] == "EntryModel" for a in self.index.values() if "symbol" in a))
        self.build("Use `EntryControllerImpl`.\nMention `Entry`.")
        self.pending("Entry")
        self.build("Models `Entry`.")
        self.pending("Entry")
        self.write("api/src/EntryControllerImpl.java", MODEL.replace("CrudController<EntryModel>", "CrudController<ItemModel>"))
        self.build("`EntryControllerImpl`\nModels `Entry`.")
        self.pending("Entry")

    def test_field_family_keeps_all_matching_owners(self):
        for owner in ("Info", "Record"):
            self.write(f"api/src/{owner}.java", f"""class {owner} {{
    private Integer itemHealthScore;
    private String itemHealthCurrentState;
    private Instant itemHealthAt;
}}""")
        self.build("Fields `itemHealthScore`, `CurrentState` and `At`.")
        top = self.advisory("CurrentState", "field")
        self.assertEqual(len(top), 2)
        self.assertEqual(self.issues["CurrentState"]["evidence_selection"]["status"], "tied")
        self.assertEqual({e["line"] for e in top}, {3})
        self.assertTrue(all("itemHealthCurrentState" in e["usage"] for e in top))
        self.assertFalse(self.doc["code_anchors"])
        self.build("Fields `itemHealthScore`, `CurrentState` and `At`.\nOther `CurrentState`.")
        self.pending("CurrentState")

    def test_neither_text_nor_different_classes_can_supply_sibling_fields(self):
        self.write("api/src/Fields.java", """class One {
    private int orderScore;
    private String orderFinalState;
    // private Instant orderAt;
    class Nested { private String orderAt; }
}
class Two { private Instant orderAt; }""")
        self.build("Campos `orderScore`, `FinalState` e `At`.")
        self.pending("FinalState")

    def test_spring_cleanup_requires_the_import_and_same_block(self):
        self.write("api/src/Filter.java", SPRING + """class Filter {
    void deny() {
        SecurityContextHolder.clearContext();
        UserContext.clear();
        JobContext.clear();
    }
}""")
        item = "SecurityContext"
        self.build(CLEANUP)
        site, = self.advisory(item, "external")
        self.assertEqual(site["line"], 4)
        self.assertEqual(site["usage"], "SecurityContextHolder.clearContext()")
        self.build("Use `SecurityContext`.")
        self.pending(item)
        self.build("---\nrelated_anchors:\n  - SecurityContext\n---\n" + CLEANUP)
        self.pending(item)
        self.write("api/src/Filter.java", """import sample.SecurityContextHolder;
class Filter {
    void deny() { SecurityContextHolder.clearContext(); UserContext.clear(); JobContext.clear(); }
}""")
        self.build(CLEANUP)
        self.pending(item)
        self.write("api/src/Filter.java", SPRING + """class Filter {
    void deny() { SecurityContextHolder.clearContext(); UserContext.clear(); }
    void reset() { JobContext.clear(); }
}""")
        self.build(CLEANUP)
        self.pending(item)

    def test_go_limit_follows_named_consumer_in_the_same_package(self):
        self.write("viewer/internal/pull/start.go", "package pull\nfunc Download() { fetch() }")
        self.write("viewer/internal/pull/file.go", """package pull
import "io"
const (
    maxSize int64 = 8 << 20
)
func fetch() {
    opts := Options{Check: func() error { return nil }}
    io.Copy(dst, io.LimitReader(src, maxSize+1))
}""")
        self.write("kiosk/internal/file.go", 'package pull\nimport "io"\nfunc Download() { io.LimitReader(r, 8 << 20) }')
        body = "- viewer: `Download`\n\nLimit 8 MiB with `LimitReader`."
        self.build(body)
        top, = self.advisory("LimitReader", "external")
        self.assertEqual(top["repo"], "viewer")
        self.assertEqual(top["line"], 8)
        self.assertIn("Download", top["usage"])
        self.assertIn("fetch", top["usage"])
        self.build(body.replace("8 MiB", "9 MiB"))
        self.pending("LimitReader")
        self.build("Limit 8 MiB with `LimitReader`.")
        self.pending("LimitReader")
        self.build("- kiosk: `Download`\nLimit 8 MiB with `LimitReader`.")
        self.pending("LimitReader")
        self.write("viewer/internal/pull/start.go", "package pull\nfunc Download() { unrelated() }")
        self.build(body)
        self.pending("LimitReader")

    def test_go_skips_shadowed_alias_and_comments(self):
        for header, body in (('import alias "io"', 'io.LimitReader(r, maxSize)'),
                             ('import "io"', 'io := fake(); io.LimitReader(r, maxSize)'),
                             ('import "io"', 'callback := func() { io.LimitReader(r, maxSize) }'),
                             ('import "io"', '// io.LimitReader(r, maxSize)')):
            self.write("viewer/internal/file.go", f"package pull\n{header}\nconst maxSize = 8 << 20\n"
                       f"func Download() {{ {body}\n}}")
            self.build("- viewer: `Download`\nLimit 8 MiB with `LimitReader`.")
            self.pending("LimitReader")

    def test_go_conflicts_and_distinct_packages_do_not_imply_a_call_chain(self):
        for repo in ("viewer", "kiosk"):
            self.write(f"{repo}/internal/files/file.go", """package files
import "io"
const capSize = 2 << 10
func Load() { io.LimitReader(r, capSize) }
""")
        self.write("viewer/internal/start.go", "package files\nfunc Begin() { Load() }")
        self.build("- viewer: `Begin`\nLimit 2 KiB with `LimitReader`.")
        self.pending("LimitReader")
        self.build("- viewer: `Load`\n- kiosk: `Load`\nLimit 2 KiB with `LimitReader`.")
        self.pending("LimitReader")
