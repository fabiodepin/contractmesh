"""Regression tests for scoped declarations found in the second pass."""
import tempfile
import unittest
from pathlib import Path

from contractmesh.cli.symbols import symbol_report
from contractmesh.engine.index_explain import explain_index_path
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import load_index

CONFIG = """name: sample
repos:
  - path: api
    name: api
  - path: web
    name: web
  - path: kiosk
    name: kiosk
docs:
  contracts:
    - docs/contracts
index:
  mode: allowlist
  include:
    - api/**
    - web/**
    - kiosk/**
  exclude:
    - web/private/**
  drift: true
"""


class ScopedDeclarationsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for name in ("api", "web", "kiosk"):
            (self.root / name).mkdir()

    def write(self, path, text):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        return file

    def doc(self, repo, body, stem="base"):
        self.write(f"{repo}/docs/contracts/{stem}.md", body)

    def build(self, extra=""):
        self.write("contractmesh.yml", CONFIG + extra)
        self.assertTrue(sync_index(self.root, quiet=True))
        manifest, _ = load_index(self.root)
        self.by_id = {d["id"]: d for d in manifest["documents"]}
        self.assertEqual(len(self.by_id), len(manifest["documents"]))
        self.docs = {(d["repo"], Path(d["path"]).stem): d for d in self.by_id.values()
                     if d["kind"] == "contract"}
        self.report = symbol_report(self.root)
        self.issues = {(i["repo"], i["symbol"]): i for i in self.report["issues"]}

    def linked(self, repo, name, stem="base"):
        doc = self.docs[repo, stem]
        decision = doc["symbol_resolutions"][name]
        anchor = self.by_id[decision["anchor_id"]]
        self.assertIn(anchor["id"], doc["code_anchors"])
        self.assertIn(doc["id"], anchor["related_doc_ids"])
        self.assertEqual(decision["qualified"], anchor["symbol"])
        self.assertIn(anchor["path"], decision["evidence"])
        return anchor

    def test_java_members_must_belong_to_the_named_type(self):
        self.write("api/src/Request.java", """class Request {
    char end = '}';
    // static class Comment {}
    String sample = "class Text {}";
    static class Body {}
    void send() { class Local {} }
}
class Other { static class Extra {} }
""")
        self.doc("api", "Use `Request.Body`, `Request.Extra`, `Request.Comment`, `Request.Text`, `Request.Local`.")
        self.build()
        self.assertEqual(self.linked("api", "Request.Body")["line_start"], 5)
        self.assertEqual(self.report["symbol_review"]["pending"], 4)

    def test_nested_java_type_reuses_the_short_name_even_when_qualified_comes_first(self):
        self.write("api/src/Envelope.java", """public class Envelope {
    public static class Section {}
}""")
        self.doc("api", "Use `Envelope.Section` and `Section`.")
        self.build("  code_anchor_cap_per_repo: 1\n")
        anchor = self.linked("api", "Envelope.Section")
        self.assertEqual(anchor["symbol"], "Section")
        self.assertEqual(self.docs["api", "base"]["code_anchors"], [anchor["id"]])
        self.assertEqual(self.report["symbol_review"]["pending"], 0)

    def test_go_fields_constants_and_generic_ties(self):
        self.write("api/internal/job.go", """package queue
type Job struct {
    Key string
    Detail struct { Hidden int }
}
const ExportSuffix = "ok"
type Response[T any] struct { Value T }
func run() {
    const PrivateConst = 1
}
""")
        self.write("api/internal/other/result.go", "package other\ntype Response[T any] struct { Value T }")
        self.doc("api", "See `Job.Key`, `ExportSuffix`, `Response`, `Job.Hidden`, `PrivateConst`.")
        self.doc("web", "See `Job.Key` and `ExportSuffix`.")
        self.build()
        self.assertEqual(self.linked("api", "Job.Key")["line_start"], 3)
        self.assertEqual(self.linked("api", "ExportSuffix")["line_start"], 6)
        issue = self.issues["api", "Response"]
        self.assertEqual(issue["reason"], "ambiguous")
        self.assertEqual(len(issue["candidates"]), 2)
        self.assertEqual(self.report["symbol_review"]["pending"], 5)
        self.assertFalse(self.docs["web", "base"]["code_anchors"])

    def test_go_binding_context_and_budget(self):
        self.write("api/internal/job.go", """package queue
type Job struct { Key string }
const First = 1
const Second = 2
const Third = 3
""")
        self.doc("api", "---\nrelated_anchors:\n  - Second\n---\nUse `First`. UI label `Third`.")
        self.build("  code_anchor_cap_per_repo: 1\n  documented_anchor_reserve_per_repo: 1\n")
        self.assertTrue(self.linked("api", "Second")["uses_reserve"])
        self.assertEqual(self.issues["api", "First"]["reason"], "capacity")
        self.assertEqual(self.issues["api", "Third"]["category"], "label")

    def test_generic_binding_does_not_resolve_other_documents(self):
        for folder in ("queue", "http"):
            self.write(f"api/internal/{folder}/result.go", f"package {folder}\ntype Result[T any] struct {{ Value T }}")
        self.doc("api", "Use `Result`.")
        self.doc("api", "Use `Result`.", "other")
        self.build("""symbol_bindings:
  - document: api/docs/contracts/base.md
    symbol: Result
    target: api/internal/queue/result.go
    evidence: The contract specifies the queue package.
""")
        self.assertEqual(self.docs["api", "base"]["symbol_resolutions"]["Result"]["source"], "configured")
        self.assertFalse(self.docs["api", "other"]["code_anchors"])
        self.assertEqual(self.issues["api", "Result"]["reason"], "ambiguous")

    def test_typescript_class_needs_the_right_method_and_repo(self):
        for repo in ("web", "kiosk"):
            self.write(f"{repo}/src/orders.ts", "class OrdersService {\n  async submit() {}\n}\n")
        self.doc("api", "**web:** `OrdersService.submit`.")
        self.doc("api", "Call `OrdersService.submit`.", "unscoped")
        self.doc("api", "**web** and **kiosk** use `OrdersService.submit`.", "conflict")
        self.doc("api", "**web** calls `OrdersService.remove`.", "wrong")
        self.doc("api", "**web** calls `OrdersService.submit`.\n`OrdersService.submit`.", "mixed")
        self.doc("api", "**web** calls `OrdersService.submit` and `OrdersService.remove`.", "partial")
        self.write("web/src/unrelated.ts", """class OrdersService {
    run() { submit() }
    /* submit() {} */
}""")
        self.build()
        anchor = self.linked("api", "OrdersService")
        self.assertEqual(anchor["path"], "web/src/orders.ts")
        self.assertIn("submit", self.docs["api", "base"]["symbol_resolutions"]["OrdersService"]["evidence"])
        for stem in ("unscoped", "conflict", "wrong", "mixed", "partial"):
            self.assertFalse(self.docs["api", stem]["code_anchors"])

    def test_local_types_and_module_exports_are_document_scoped(self):
        self.write("web/src/options.ts", "type ViewOptions = { count: number }\nlet x: ViewOptions\n")
        self.write("web/src/SearchUtils.ts", "export async function openSearch() {}\n")
        self.write("web/src/SearchStore.ts", """export const useSearchStore = defineStore('search', {
    actions: {
        runSearch() {}
    }
})""")
        self.doc("web", "Use `ViewOptions`.\n`openSearch` is in `SearchUtils.ts`.\n**`runSearch`** (`SearchStore`).")
        self.doc("web", "Mention `SearchUtils.ts` and `SearchStore`.", "weak")
        self.doc("web", "Use `runSearch`.\n`SearchStore` and `SearchUtils.ts`.\nCall `openSearch`.", "separate")
        self.doc("api", "See `ViewOptions`.")
        self.build()
        self.assertEqual(self.linked("web", "ViewOptions")["line_start"], 1)
        self.assertEqual(self.linked("web", "SearchUtils")["symbol"], "openSearch")
        self.assertEqual(self.linked("web", "SearchStore")["symbol"], "useSearchStore")
        self.assertFalse(self.docs["api", "base"]["code_anchors"])
        self.assertFalse(self.docs["web", "weak"]["code_anchors"])
        self.assertFalse(self.docs["web", "separate"]["code_anchors"])
        info = explain_index_path(self.root, "web/src/SearchUtils.ts")
        self.assertEqual(info["referenced_symbols"], ["openSearch"])

    def test_module_ties_remain_open_and_do_not_create_aliases(self):
        for folder in ("a", "b"):
            self.write(f"web/src/{folder}/OrderUtils.ts", "export function findOrder() {}")
        self.doc("web", "Use `findOrder` from `OrderUtils.ts`.")
        self.build()
        issue = self.issues["web", "OrderUtils"]
        self.assertEqual(issue["reason"], "ambiguous")
        self.assertEqual(len(issue["candidates"]), 2)
        self.assertFalse(self.docs["web", "base"]["code_anchors"])

    def test_static_vue_import_needs_a_component_in_the_same_repo(self):
        self.write("web/src/Layout.vue", """<template><SideMenu/><StubBox/><OtherMenu/><FakeMenu/></template>
<script setup>
import SideMenu from '@/SideMenu.vue'
import StubBox from './StubBox.vue'
import OtherMenu from '../../kiosk/src/OtherMenu.vue'
const FakeMenu = defineAsyncComponent(() => import('./FakeMenu.vue'))
</script>""")
        self.write("web/src/SideMenu.vue", "<template><span/></template>")
        self.write("web/src/StubBox.vue", "<!-- <template></template> -->")
        self.write("kiosk/src/OtherMenu.vue", "<template><span/></template>")
        self.write("web/src/FakeMenu.vue", "<template><span/></template>")
        self.doc("web", "Use `SideMenu`, `StubBox`, `OtherMenu` and `FakeMenu`.")
        self.build()
        self.assertEqual(self.report["symbol_review"]["pending"], 3)
        anchor = self.linked("web", "SideMenu")
        info = explain_index_path(self.root, anchor["path"])
        self.assertEqual(info["referenced_symbols"], ["SideMenu"])

    def test_async_vue_import_requires_live_tag_and_exact_eligible_target(self):
        for repo in ("web", "kiosk"):
            self.write(f"{repo}/src/Shell.vue", """<template><QuickMenu/><Disabled/><WrongCase/><Secret/><Alias/></template>
<script setup lang="ts">
import { defineAsyncComponent } from 'vue'
const QuickMenu = defineAsyncComponent(() => import('./QuickMenu.vue'))
const Unused = defineAsyncComponent(() => import('./Unused.vue'))
// const Disabled = defineAsyncComponent(() => import('./Disabled.vue'))
const WrongCase = defineAsyncComponent(() => import('./Wrongcase.vue'))
const Secret = defineAsyncComponent(() => import('../private/Secret.vue'))
const Alias = defineAsyncComponent(() => import('./Other.vue'))
</script>""")
            for name in ("QuickMenu", "Disabled", "Unused", "Wrongcase", "Other"):
                self.write(f"{repo}/src/{name}.vue", "<template><span/></template>")
        self.write("web/private/Secret.vue", "<template><span/></template>")
        self.doc("web", "Use `QuickMenu`, `Unused`, `Disabled`, `Secret`, `WrongCase`, `Alias`.")
        self.doc("api", "**web** renders `QuickMenu`.")
        self.doc("api", "Use `QuickMenu`.", "weak")
        self.build()
        target = self.linked("web", "QuickMenu")
        self.assertEqual(target["path"], "web/src/QuickMenu.vue")
        self.assertEqual(self.linked("api", "QuickMenu"), target)
        self.assertEqual(len(target["related_doc_ids"]), 2)
        self.assertFalse(self.docs["api", "weak"]["code_anchors"])
        self.assertEqual(self.report["symbol_review"]["pending"], 6)
        self.assertFalse(sync_index(self.root, quiet=True))
