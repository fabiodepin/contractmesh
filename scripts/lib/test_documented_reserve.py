"""Repository budgets for documented declarations and tests."""
import tempfile
import unittest
from pathlib import Path

from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import index_status, load_index


CONFIG = """name: demo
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
    - internal/**
  exclude:
    - src/test/java/private/**
  code_anchor_cap_per_repo: 1
"""


class DocumentedReserveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.write(".contractmeshignore", "internal/ignored/**\n")
        self.write("src/main/java/MainController.java", "public class MainController {}")

    def write(self, path, body):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")

    def build(self, body, reserve=None, config=CONFIG):
        if reserve is not None:
            config += f"  documented_anchor_reserve_per_repo: {reserve}\n"
        self.write("contractmesh.yml", config)
        self.write("docs/contracts/base.md", body)
        sync_index(self.root, force=True, quiet=True)
        manifest, _ = load_index(self.root)
        self.status = index_status(self.root, deep=True)
        self.assertEqual(self.status["invalid_chunk_files_count"], 0)
        self.assertEqual(self.status["missing_chunks_count"], 0)
        self.used = self.status["documented_anchor_reserve_used"]
        self.docs = {d["path"]: d for d in manifest["documents"] if d["kind"] == "contract"}
        self.doc = self.docs["docs/contracts/base.md"]
        self.issues = {i["symbol"]: i for i in self.doc["symbol_diagnostics"]}
        self.anchors = {d["symbol"]: d for d in manifest["documents"]
                        if d["kind"] in {"code_anchor", "test_anchor"}}
        return set(self.anchors)

    def test_optional_shared_budget_and_explicit_priority(self):
        self.write("src/domain/Order.java", "public class Order {}")
        self.write("src/test/java/AlphaTest.java", "public class AlphaTest {}")
        body = "---\nrelated_anchors:\n  - Order\n---\nUse `AlphaTest`."
        for reserve in (None, 0):
            self.assertEqual(self.build(body, reserve), {"MainController"})
            self.assertEqual(self.used, {})
            self.assertEqual(self.issues["Order"]["reason"], "capacity")
        self.assertEqual(self.build(body, 1), {"MainController", "Order"})
        self.assertEqual(self.used, {"app": 1})
        self.assertEqual(self.issues["AlphaTest"]["reason"], "capacity")
        self.assertEqual(self.build(body, 2), {"MainController", "Order", "AlphaTest"})
        self.assertEqual(self.used, {"app": 2})
        self.assertEqual(self.doc["test_anchors"], [self.anchors["AlphaTest"]["id"]])
        self.assertEqual(self.doc["code_anchors"], [self.anchors["Order"]["id"]])
        self.assertFalse(self.issues)
        self.assertFalse(sync_index(self.root, quiet=True))

    def test_reuse_curated_entries_without_readmitting_unrelated_names(self):
        self.write("internal/tasks.go", "package jobs\nfunc RunJob() {}\nfunc OtherJob() {}")
        self.write("src/global/types/jobs.ts", "export interface JobModel {}")
        self.write("docs/contracts/second.md", "Use `RunJob`.")
        self.assertEqual(self.build("Use `RunJob` with `JobModel`.", 5),
                         {"MainController", "RunJob", "JobModel"})
        self.assertEqual(self.used, {"app": 2})
        self.assertEqual(set(self.anchors["RunJob"]["related_doc_ids"]),
                         {d["id"] for d in self.docs.values()})
        self.assertTrue(self.anchors["JobModel"]["uses_reserve"])
        self.assertNotIn("uses_reserve", self.anchors["MainController"])

    def test_ties_context_exclusions_and_ambiguous_go_methods_cannot_spend_reserve(self):
        for folder in ("first", "second"):
            self.write(f"src/test/java/{folder}/OrderTest.java", "class OrderTest {}")
        self.write("internal/items.go", "package items\nfunc (a One) Submit() {}\n"
                   "func (b Two) Submit() {}\nfunc LabelItem() {}")
        self.write("internal/ignored/run.go", "package ignored\nfunc RunJob() {}")
        self.write("src/test/java/private/PrivateTest.java", "class PrivateTest {}")
        self.write("src/test/java/AbsentTest.java", "class AbsentTest {}")
        body = ("Use `OrderTest`, `Submit`, `RunJob`, `PrivateTest`.\n"
                "UI label `LabelItem`.\nThere is no `AbsentTest`.")
        self.assertEqual(self.build(body, 4), {"MainController"})
        self.assertEqual(self.used, {})
        for symbol in ("OrderTest", "Submit"):
            self.assertEqual(self.issues[symbol]["reason"], "ambiguous")
        self.assertNotIn("possible_contradiction", self.issues["AbsentTest"])
        self.assertEqual(self.issues["LabelItem"]["reason"], "context_only")

    def test_target_repo_override_and_no_cross_repo_curated_capture(self):
        config = CONFIG.replace("  - path: .\n    name: app",
                                "  - path: src/server\n    name: api\n"
                                "  - path: src/ui\n    name: web")
        config += "  code_anchor_cap_by_repo:\n    - api=2\n"
        for repo in ("server", "ui"):
            self.write(f"src/{repo}/src/main/java/MainController.java", "class MainController {}")
        self.write("src/server/src/main/java/OrderService.java", "class OrderService {}")
        self.write("src/server/src/models.java", "class OrderModel {}\nclass StockModel {}")
        self.write("src/ui/src/global/types/models.ts", "export type OrderModel = string;\n"
                   "export type StockModel = string;")
        self.write("src/server/docs/contracts/api.md", "Read `OrderModel`.")
        self.write("src/ui/docs/contracts/web.md", "Read `StockModel`.")
        self.build("Use `OrderModel`.", 1, config)
        self.assertEqual(self.used, {"api": 1, "web": 1})
        self.assertEqual(self.status["code_anchor_by_repo"], {"api": 3, "web": 2})
        self.assertEqual(self.anchors["StockModel"]["repo"], "web")
        self.assertEqual(self.anchors["OrderModel"]["repo"], "api")
        self.assertEqual(self.doc["code_anchors"], [self.anchors["OrderModel"]["id"]])

    def test_workspace_tie_survives_one_full_target_repo(self):
        config = CONFIG.replace("  - path: .\n    name: app",
                                "  - path: src/one\n    name: one\n"
                                "  - path: src/two\n    name: two")
        for name in ("one", "two"):
            self.write(f"src/{name}/src/main/java/MainController.java", "class MainController {}")
            self.write(f"src/{name}/internal/tasks.go", "package jobs\nfunc RunJob() {}")
            self.write(f"src/{name}/docs/contracts/local.md", "Use `RunJob`.")
        self.write("src/one/src/Job.java", "class Job {}")
        self.write("src/one/docs/contracts/priority.md", "---\nrelated_anchors:\n  - Job\n---\n")
        self.build("Use `RunJob`.", 1, config)
        self.assertEqual(self.issues["RunJob"]["reason"], "ambiguous")
        self.assertEqual(len(self.issues["RunJob"]["candidates"]), 2)
        self.assertFalse(self.doc["code_anchors"])
        self.assertEqual(self.anchors["RunJob"]["repo"], "two")
        self.assertEqual(self.used, {"one": 1, "two": 1})

    def test_ordinary_spare_capacity_is_used_first(self):
        self.write("src/Order.java", "class Order {}")
        self.write("src/widgets.tsx", "function Widget() {}")
        config = CONFIG.replace("code_anchor_cap_per_repo: 1", "code_anchor_cap_per_repo: 2")
        self.build("Use `Order` and `Widget`.", 1, config)
        self.assertEqual(self.used, {"app": 1})
        self.assertNotIn("uses_reserve", self.anchors["Order"])
        self.assertTrue(self.anchors["Widget"]["uses_reserve"])

    def test_invalid_reserve_is_rejected_before_rebuild(self):
        self.build("Use `MainController`.", 1)
        for value in ("-1", "true", "false", "1.5", "bad", ""):
            with self.subTest(value=value), self.assertRaisesRegex(
                    ValueError, "documented_anchor_reserve_per_repo"):
                self.build("Use `MainController`.", value)
        self.assertEqual(load_index(self.root)[0]["generated_at"], self.status["generated_at"])
