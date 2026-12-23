"""Vue package evidence is scoped to each reference and never creates links."""
import tempfile
import unittest
from pathlib import Path

from contractmesh.cli.symbols import symbol_report
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import load_index

CONFIG = """name: demo
repos:
  - path: apps/web
    name: ui
  - path: api
    name: api
  - path: portal
    name: portal
docs:
  contracts:
    - docs/contracts
index:
  mode: allowlist
  include:
    - apps/web/**
    - api/**
    - portal/**
  exclude:
    - apps/web/private/**
  drift: true
"""


def component(name, package="toolkit"):
    return (f"<template><{name} /></template>\n"
            f"<script setup>import {name} from '{package}'</script>")


class TestVueEvidence(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        for folder in ("api", "portal"):
            (self.root / folder).mkdir()
        self.write("contractmesh.yml", CONFIG)
        self.write(".contractmeshignore", "apps/web/ignored/**\n")

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def doc(self, body, name="ui", root="apps/web"):
        self.write(f"{root}/docs/contracts/{name}.md", body)

    def build(self):
        self.assertTrue(sync_index(self.root, quiet=True))
        manifest, _ = load_index(self.root)
        self.docs = {Path(d["path"]).stem: d for d in manifest["documents"] if d["kind"] == "contract"}
        report = symbol_report(self.root)
        self.review = report["symbol_review"]
        self.issues = {(Path(i["document"]).stem, i["symbol"]): i for i in report["issues"]}

    def test_script_setup_alias_default_named_lines_and_no_links(self):
        self.write("apps/web/src/Root.vue", """<template>
  <Card><template #tools><Picker /></template></Card>
  <Banner />
</template>
<script lang="ts" setup>
import Card, {
  DatePicker as Picker,
  Banner,
  type Response
} from '@demo/widgets'
</script>""")
        self.doc("Use `Picker`, `Card`, `Banner`, `Response` and `DatePicker`.")
        self.build()
        self.assertEqual(self.review["explained"], 3)
        for name, line, tag, kind in [("Card", 6, 2, "default"), ("Picker", 7, 2, "named"),
                                      ("Banner", 8, 3, "named")]:
            row = self.issues["ui", name]
            self.assertEqual(row["category"], "external")
            self.assertEqual(row["classification_source"], "inferred")
            self.assertEqual(row["packages"], ["@demo/widgets"])
            item, = row["evidence_selection"]["top"]
            self.assertEqual((item["line"], item["template_line"], item["import_kind"]), (line, tag, kind))
            self.assertEqual(item["path"], "apps/web/src/Root.vue")
            self.assertEqual(item["repo"], "ui")
        self.assertFalse(self.docs["ui"]["code_anchors"])
        self.assertFalse(self.docs["ui"]["test_anchors"])
        self.assertFalse(sync_index(self.root, quiet=True))

    def test_only_live_import_and_tag_in_the_same_component(self):
        self.write("apps/web/src/Shell.vue", """<script setup lang="ts">
import { Unused, Ghost, Wrong, Demo, Text, Tag, type Format } from "vendor-ui"
import type Data from 'types'
import Local from './Local.vue'
import Linked from '@/views/Linked'
import Nearby from '@components/Nearby'
import Scoped from '@lib/Scoped.vue'
// import Fake from "pkg"
/*
import Dead from "pkg"
*/
const markup = `
import StringOnly from 'pkg'
<Unused />
`
</script>
<template>
  <!-- <Ghost/> -->
  <WrongName/><dead/><Dead/><Data/><Fake/><Format/><Local/><Nearby/><Linked/><Scoped/><StringOnly/>
  <div title="<Demo/>">{{ '<Text/>' }}</div>
</template>
<style>/* <Tag /> */</style>""")
        self.write("apps/web/src/Elsewhere.vue", "<template><Unused/></template>")
        self.write("apps/web/src/Fake.vue", "<!-- " + component("Comment") + " -->")
        self.write("apps/web/src/Legacy.vue", component("Legacy").replace("script setup", "script"))
        self.write("apps/web/src/Sample.vue", component("Sample").replace("template", "div"))
        symbols = ("Unused Ghost Wrong Demo Text Tag Format Data Local Nearby Linked Scoped Fake Dead "
                   "StringOnly Comment Legacy Sample").split()
        self.doc("Use " + ", ".join(f"`{s}`" for s in symbols))
        self.build()
        self.assertEqual(self.review["by_reason"]["unclassified"], len(symbols))

    def test_policy_and_examples_are_excluded(self):
        for path in ("outside/Hidden.vue", "apps/web/private/Hidden.vue", "apps/web/ignored/Hidden.vue",
                     "apps/web/tests/Hidden.vue", "apps/web/src/Hidden.spec.vue",
                     "apps/web/src/Hidden.test.vue", "apps/web/src/Hidden.stories.vue",
                     "apps/web/src/stories/Hidden.vue", "apps/web/src/Hidden.story.vue"):
            self.write(path, component("Hidden"))
        (self.root / "apps/web/src/Link.vue").symlink_to(self.root / "outside/Hidden.vue")
        self.doc("Use `Hidden`.")
        self.build()
        self.assertEqual(self.issues["ui", "Hidden"]["category"], "unclassified")

    def test_remote_evidence_requires_an_unambiguous_document_cue(self):
        self.write("apps/web/src/orders/Box.vue", component("Button", "library/button"))
        self.write("portal/src/admin/Box.vue", component("Button", "elsewhere"))
        self.doc("Use `Button`.", "local")
        self.doc("Use `Button`.", "other", "api")
        self.doc("**ui** renders `Button`.", "named", "api")
        self.doc("UI files in `apps/web/src/orders/`.\n\nUse `Button`.", "path", "api")
        self.doc("**ui** and **portal** render `Button`.", "both", "api")
        self.doc("See `apps/web/src/order/`.\nUse `Button`.", "prefix", "api")
        self.doc("**ui** is mentioned here.\nUse `Button`.", "unrelated", "api")
        self.doc("**portal** renders `Button`. See `apps/web/src/orders/`.", "disagree", "api")
        self.build()
        for doc in ("other", "both", "prefix", "unrelated", "disagree"):
            self.assertEqual(self.issues[doc, "Button"]["category"], "unclassified", doc)
        for doc in ("local", "named", "path"):
            row = self.issues[doc, "Button"]
            self.assertEqual(row["packages"], ["library/button"])
            self.assertEqual(row["evidence_selection"]["scope"], "repository" if doc == "local" else "module")
            self.assertEqual(row["evidence_selection"]["candidate_count"], 1)

    def test_conflicting_providers_stay_pending_but_equal_files_stay_tied(self):
        self.write("apps/web/src/One.vue", component("Table", "widgets"))
        self.write("apps/web/src/Two.vue", component("Table", "widgets/table"))
        self.write("apps/web/src/Three.vue", component("Choice", "one"))
        self.write("apps/web/src/Four.vue", component("Choice", "two"))
        self.doc("Use `Table` and `Choice`.")
        self.build()
        self.assertEqual(self.issues["ui", "Choice"]["category"], "unclassified")
        self.assertEqual(self.issues["ui", "Table"]["evidence_selection"]["status"], "tied")

    def test_does_not_override_context_local_declarations_or_explicit_review(self):
        for name in ("Panel", "Caption", "Help", "Widget"):
            self.write(f"apps/web/src/Use{name}.vue", component(name))
        self.write("apps/web/src/Local.tsx", "export function Panel() {}")
        self.doc("---\nrelated_anchors:\n  - Widget\n---\nUse `Panel`.\nUI label `Caption`.\nThere is no `Help`.")
        self.build()
        self.assertEqual(len(self.docs["ui"]["code_anchors"]), 1)
        self.assertNotIn(("ui", "Panel"), self.issues)
        self.assertEqual(self.issues["ui", "Caption"]["category"], "label")
        self.assertEqual(self.issues["ui", "Help"]["category"], "absence")
        self.assertEqual(self.issues["ui", "Widget"]["review_reasons"], ["explicit_unresolved"])

    def test_ordinary_imports_and_translations_keep_their_evidence(self):
        self.write("apps/web/src/Api.ts", "import { Clock } from 'dates'\nt('Cancel')")
        self.write("apps/web/src/Layout.vue", component("Clock"))
        self.write("apps/web/src/Footer.vue", component("Cancel"))
        self.doc("Use `Clock` and `Cancel`.")
        self.build()
        self.assertEqual(self.issues["ui", "Clock"]["packages"], ["dates"])
        self.assertEqual(self.issues["ui", "Cancel"]["category"], "translation")
