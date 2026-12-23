"""Scope and provenance of display text in document diagnostics."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from contractmesh.cli.symbols import doctor_symbols, symbol_report
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import load_index

CONFIG = """name: demo
repos:
  - name: api
    path: api
  - name: viewer
    path: viewer
docs:
  contracts:
    - docs/contracts
index:
  mode: allowlist
  include:
    - api/**
    - viewer/**
  exclude:
    - api/private/**
    - viewer/private/**
  drift: true
"""


class DisplayEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "viewer").mkdir()
        self.write("contractmesh.yml", CONFIG)

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def build(self, body):
        self.write("api/docs/contracts/page.md", body)
        self.assertTrue(sync_index(self.root, quiet=True))
        self.report = symbol_report(self.root)
        self.issues = {i["symbol"]: i for i in self.report["issues"] if i["document"].endswith("/page.md")}
        docs = load_index(self.root)[0]["documents"]
        self.doc = next(d for d in docs if d["path"] == "api/docs/contracts/page.md")

    def check(self, name, category):
        row = self.issues[name]
        self.assertEqual(row["category"], category, row)
        self.assertEqual(row["review_status"], "explained")
        self.assertEqual(row["classification_source"], "inferred")
        self.assertTrue(row["evidence"])
        return row

    def pending(self, *names):
        for name in names:
            self.assertEqual(self.issues[name]["category"], "unclassified", name)
            self.assertEqual(self.issues[name]["review_status"], "pending", name)

    def test_context_precedes_unrelated_fields_and_keeps_absence_separate(self):
        self.write("viewer/src/entity.go", "package app\ntype Screen struct { Enabled bool }")
        self.write("api/docs/contracts/other.md", "**Não** entra `Enabled` (campo inexistente na UI desta tela).")
        self.build("""| `task.status` | `Enabled` (case-insensitive) |
`status` DB = `Enabled`. Also `task.status` ≠ `Enabled`.
A sentinela `Root` (ignorada na conversão).
**Sentinela `Root`:** removida.
Em ambiente (`Stage`) use `path=/srv/Stage/assets`.
Estilos em `base.css` (espelho de `EmptyCard`).
""")
        for name in ("Enabled", "Root", "Stage"):
            self.check(name, "literal")
        self.check("EmptyCard", "design_reference")
        other = next(i for i in self.report["issues"] if i["document"].endswith("other.md"))
        self.assertEqual(other["category"], "absence")
        self.assertIn("document line 1", other["evidence"])
        self.assertEqual(self.report["categories"]["mixed"], 1)
        self.assertFalse(self.doc["code_anchors"])

    def test_ordinary_mention_and_explicit_anchor_keep_code_eligible(self):
        self.write("api/src/App.java", "class EmptyCard {}\nclass Root {}")
        self.build("""---
related_anchors:
  - Root
---
Visual (espelho de `EmptyCard`). Render `EmptyCard`.
Sentinel `Root` ignored.
Sentinel `Extra` on another screen.
On workstation (`Prod`) see `/tmp/Production/log`.
`status` | `Panel`
""")
        self.assertEqual(len(self.doc["code_anchors"]), 2)
        self.pending("Extra", "Prod", "Panel")

    def test_exact_consumer_with_document_cue(self):
        self.write("api/src/Keys.java", 'class Keys { boolean test(String v) { return "First".equals(v) || "Next".equals(v); }}')
        self.write("api/src/read.go", r'''package app
import "strings"
func parse(line string) bool { return strings.HasPrefix(line, "Ready ") }
func update() { key.SetStringValue("BuildName", version) }
''')
        self.write("api/src/Panel.vue", """<template>
  <slot :name="col.key + 'RowFilter'" />
</template>""")
        self.build(r"""Field `outcome` values: `First`, `Next`.
Command `tool -l` (`Ready` + timestamp).
Use `BuildName` under `HKCU\Software\App`.
The slots `*RowFilter` receive props.""")
        for name in ("First", "Next", "Ready", "BuildName", "RowFilter"):
            row = self.check(name, "configuration" if name == "BuildName" else "literal")
            self.assertIn("api/src/", row["evidence"])
            self.assertEqual(row["evidence_selection"]["top"][0]["repo"], "api")
        self.assertFalse(self.doc["code_anchors"])

    def test_literals_need_local_code_and_consistent_mentions(self):
        self.write("viewer/src/Keys.java", '"Remote".equals(value);')
        self.write("api/src/Keys.java", '// "Comment".equals(value);\n"Shared".equals(v);\n"Plain".equals(v);')
        self.write("api/src/Panel.vue", """<template><!-- <slot :name="x + 'MockFilter'"/> --></template>""")
        self.write("api/src/read.go", 'package app\n// strings.HasPrefix(line, "Status ")')
        self.build("""The `key` values: `Comment`, `Remote`, `Shared`.
Call `Shared` and `Plain`.
Use slots `*MockFilter`.
Run `tool -v` (`Status` + word).""")
        self.pending("Comment", "Remote", "Shared", "Plain", "MockFilter", "Status")

    def test_scope_uses_menu_in_named_repository_not_matching_backend_translation(self):
        self.write("viewer/src/locale/pt_BR.json", '{"page":{"cardMenu":{"edit":"Editar","save":"Salvar"}}}')
        self.write("api/src/locale/pt.json", '{"audit":{"edit":"Editar"}}')
        self.write("viewer/src/Card.vue", """<template><div /></template>
<script setup>
const labels = {
  edit: 'page.cardMenu.edit',
  save: 'page.cardMenu.save'
}
</script>""")
        self.build("**UI (viewer):** menu com ações (`Editar` / `Salvar`).")
        for name, key in [("Editar", "edit"), ("Salvar", "save")]:
            row = self.check(name, "translation")
            top, = row["evidence_selection"]["top"]
            self.assertEqual((top["scope"], top["repo"]), ("module", "viewer"))
            self.assertEqual(top["catalog_key"], "page.cardMenu." + key)
            self.assertEqual(top["catalog_paths"], ["viewer/src/locale/pt_BR.json"])
            self.assertEqual(top["line"], 4 if key == "edit" else 5)
            self.assertIn(top["catalog_key"], row["evidence"])
        self.assertFalse(self.doc["code_anchors"])
        self.assertFalse(sync_index(self.root, quiet=True))

    def test_namespace_and_consumers_preserve_key_ties(self):
        self.write("api/src/i18n/es.json", json.dumps({
            "print": {"open": "Inicio", "owner": "Grupo", "parentOwner": "Grupo"},
            "audit": {"other": "Inicio"},
        }))
        self.write("api/src/Report.java", """class Report {
void setup() {
    JsonNode block = dictionary.path("print");
    text(block, "open", "Inicio");
    text(block, "owner", "Grupo");
    text(block, "parentOwner", "Grupo");
}
}""")
        self.build("PDF header meta: `Inicio` + `Grupo`. Dictionary `print`.")
        first = self.check("Inicio", "translation")
        self.assertIn("print.open", first["evidence"])
        tied = self.check("Grupo", "label")["evidence_selection"]
        self.assertEqual(tied["status"], "tied")
        self.assertEqual({e["catalog_key"] for e in tied["top"]}, {"print.owner", "print.parentOwner"})
        self.assertEqual(tied["candidate_count"], 2)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            doctor_symbols(self.root, False)
        for key in ("print.owner", "print.parentOwner"):
            self.assertIn(key + " in api/src/i18n/es.json", output.getvalue())

    def test_catalog_value_alone_cannot_identify_a_translation(self):
        self.write("api/src/locale/en.json", '{"status":{"pending":"Pending"},"print":{"save":"Save","open":"Open"}}')
        self.write("api/src/Report.java", """class Report {
// JsonNode block = dictionary.path("print");
String value = text(block, "open", "Open");
}""")
        self.build("Models `Pending` and `Sales`.\nPDF header meta: `Open` + `Save`. Dictionary `print`.")
        self.pending("Pending", "Sales", "Open", "Save")

    def test_localized_tabs_presets_and_audit_fields(self):
        self.write("api/src/locales/en.json", json.dumps({
            "label": {"template": "Summary", "forecast": "Current", "yes": "Yes"},
            "history": {"fields": {"Teams": "Teams"}},
        }))
        self.write("api/src/fields.ts", "const opts = { name: t('label.template'), labelKey: 'label.forecast' }")
        self.write("api/src/Event.java", 'String on = text("label", "yes");\nlog.change("Teams", old, next);')
        self.build("""(`Summary`, `Summary 2`, …)
`-1h` then `Current` / `+1h`
(seleção única, default `Current`)
Previous viewer. Booleanos → `Yes`/`No`.
Auditar em `profiles` (`Teams`).""")
        for s in ("Summary", "Current", "Yes", "Teams"):
            self.check(s, "translation")
        self.assertFalse(self.doc["code_anchors"])

    def test_policy_comments_and_broken_catalogs_are_not_evidence(self):
        allowed = self.write("api/private/locale/en.json", '{"label":{"key":"Hidden"}}')
        (self.root / "api/src/locale").mkdir(parents=True)
        (self.root / "api/src/locale/linked.json").symlink_to(allowed)
        self.write("api/src/config.json", '{"label":{"key":"ConfigName"}}')
        self.write("api/src/locale/bad.json", '{"label":{"key":"Broken"}')
        self.write("api/src/locale/dup.json", '{"label":{"key":"Other","key":"Duplicate","real":"Valid"}}')
        self.write("api/src/locale/es.json", '{"label":{"hidden":"Secret","fake":"Phantom"}}')
        self.write("api/src/fields.ts", """const a = [{ name: t('label.key') }, { name: t('label.real') }]
// name: t('label.fake')
const fake = "name: t('label.fake')"
""")
        self.write("api/private/hidden.vue", "<template/><script setup>const x = {name: t('label.hidden')}</script>")
        self.write("api/src/fields.spec.ts", "const o = { name: t('label.hidden') }")
        names = ["Hidden", "ConfigName", "Broken", "Duplicate", "Secret", "Phantom"]
        self.build("\n".join(f"(`{name}`, `{name} 2`)" for name in names + ["Valid"]))
        self.pending(*names)
        self.check("Valid", "translation")

    def test_real_types_conflicts_and_explicit_references(self):
        self.write("api/src/locale/fr.json", '{"label":{"default":"Bilan","menu":"Bureau","title":"Dossier"}}')
        self.write("api/src/menu.ts", """const defaults = [
 { name: t('label.default') }, { name: t('label.menu') }, { name: t('label.title') }
]""")
        self.write("api/src/Model.java", "class Dossier {}")
        self.build("""---
related_anchors:
  - Bureau
---
(`Bilan`, `Bilan 2`)
Use the `Bilan` class.
(`Bureau`, `Bureau 2`)
(`Dossier`, `Dossier 2`)""")
        self.pending("Bilan", "Bureau")
        self.assertIn("explicit_unresolved", self.issues["Bureau"]["review_reasons"])
        self.assertEqual(len(self.doc["code_anchors"]), 1)

    def test_same_key_in_multiple_languages_is_one_consumer(self):
        for language in ("de", "en"):
            self.write(f"api/locale/{language}.json", '{"label":{"tab":"Start"}}')
        self.write("api/src/Tab.ts", "const opts = { name: t('label.tab') }")
        self.build("(`Start`, `Start 2`, …)")
        selection = self.check("Start", "translation")["evidence_selection"]
        self.assertEqual(selection["candidate_count"], 1)
        self.assertEqual(selection["top"][0]["catalog_paths"], ["api/locale/de.json", "api/locale/en.json"])

    def test_conflicting_scopes_keys_or_missing_remote_consumer(self):
        for repo in ("viewer", "api"):
            self.write(f"{repo}/locale/en.json", '{"cardMenu":{"edit":"Edit","save":"Save","open":"Open"}}')
        self.write("api/src/actions.ts", """const options = {
  edit: 'cardMenu.edit', save: 'cardMenu.save', open: 'cardMenu.open'
}""")
        self.write("viewer/src/actions.ts", "const options = {edit: 'cardMenu.edit', open: 'cardMenu.open'}")
        self.write("api/locale/es.json", '{"label":{"first":"Resumen","second":"Resumen"}}')
        self.write("api/src/Tabs.ts", "const a = [{name: t('label.first')}, {name: t('label.second')}]")
        self.build("""UI (viewer) UI (api) menu actions (`Edit`).
UI (viewer) menu actions (`Save` / `Open`).
UI (api) menu actions (`Open`).
(`Resumen`, `Resumen 2`)
""")
        self.pending("Edit", "Save", "Open", "Resumen")

    def test_configured_explanation_retains_automatic_inference(self):
        self.write("contractmesh.yml", CONFIG + """symbol_rules:
  - document: api/docs/contracts/page.md
    symbol: Ready
    category: label
    evidence: The toolbar displays this value.
""")
        self.write("api/src/Keys.java", 'boolean selected = "Ready".equals(value);')
        self.build("The `state` values: `Ready`.")
        row = self.issues["Ready"]
        self.assertEqual((row["classification_source"], row["category"]), ("configured", "label"))
        self.assertEqual(row["inference"]["category"], "literal")
        self.assertNotIn("reviewed_by", row)
