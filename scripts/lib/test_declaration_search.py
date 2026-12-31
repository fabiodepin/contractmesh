"""Retrieval hints from linked declarations must remain local and advisory."""
import json
import tempfile
import unittest
from pathlib import Path

from contractmesh.engine.preflight_change import preflight_change
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import load_index, search_documents

CONFIG = """name: demo
repos:
  - path: .
    name: demo
index:
  mode: allowlist
  include:
    - docs/**
    - src/**
  exclude:
    - src/main/java/private/**
  documented_anchor_reserve_per_repo: 3
"""
IMPORT = "import io.swagger.v3.oas.annotations.tags.Tag;\n"
CONTROLLER = "src/main/java/HarborController.java"
CONTRACT = "docs/contracts/routes.md"


class DeclarationSearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.write("contractmesh.yml", CONFIG)
        self.write(CONTRACT, "# Routes\n**Status: Partial**\nSee `HarborController`.\n")

    def write(self, path, body):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(body, encoding="utf-8")

    def sync(self):
        sync_index(self.root, quiet=True)
        self.args = self.root, *load_index(self.root)

    def contracts(self, query, **kwargs):
        hits, error = search_documents(*self.args, kind="contract", query=query, **kwargs)
        self.assertIsNone(error)
        return {h.path: h for h in hits}

    def test_annotation_only_returns_the_contract_as_advisory_evidence(self):
        self.write(CONTROLLER, IMPORT + """
@Tag(
    name = "Entrada marítima",
    description = "Receber navios, conferir manifestos (internacionais)."
)
@RequestMapping("/routes")
@RestController
public final class HarborController {}
""")
        self.sync()
        for query in ("entrada maritima", "conferir manifestos"):
            hit = self.contracts(query)[CONTRACT]
            self.assertEqual(hit.trust_level, "partial")
            self.assertIn("HarborController", hit.snippet)
            self.assertFalse(self.contracts(query, repo="other"))
        for query in ("maritima", "manifestos", "entrada navios", "entrada maritimas"):
            self.assertFalse(self.contracts(query), query)
        self.assertNotIn("maritima", json.dumps(self.args[1]))
        report, err = preflight_change(*self.args, task="Revisar entrada marítima")
        self.assertIsNone(err)
        intent = report["details"]["intent"]
        self.assertEqual([s["path"] for s in intent["suggestions"]], [CONTRACT])
        self.assertNotIn("plan_review", intent)
        self.assertFalse(intent["rules"])
        self.assertFalse(report["card"]["review"])
        # A policy update between syncs must also hide declaration-only evidence.
        (self.root / ".contractmeshignore").write_text(CONTROLLER + "\n")
        report, err = preflight_change(*self.args, task="Revisar entrada marítima")
        self.assertIsNone(err)
        self.assertFalse(report["details"]["intent"]["suggestions"])

    def test_do_not_borrow_from_comments_strings_methods_or_other_types(self):
        self.write(CONTROLLER, IMPORT + '''
@Tag(name = "Outro domínio")
class Other {}
// @Tag(name = "Sinal falso")
/* @Tag(name = "Apenas comentário") */
@Tag(name = "Texto variável" + SUFFIX)
public class HarborController {
    String x = "@Tag(name = \\"Texto interno\\")";
    @Tag(name = "Consulta secreta")
    void get() {}
    @Tag(name = "Tipo interno")
    static class Nested {}
}
''')
        self.write("src/main/java/private/HiddenController.java", IMPORT +
                   '@Tag(name = "Área oculta")\npublic class HiddenController {}')
        self.write("docs/contracts/extra.md", "# Other\nSee `HiddenController`.\n")
        self.sync()
        self.assertFalse(any("declaration_terms" in d for d in self.args[2].values()))
        self.write(CONTROLLER, 'import other.Tag;\n@Tag(name = "Área oculta")\nclass HarborController {}')
        self.sync()
        self.assertFalse(self.contracts("área oculta"))

    def test_specific_contract_survives_eight_competing_directories(self):
        self.write(CONTROLLER, IMPORT + '@Tag(name = "Harbor permits")\nclass HarborController {}')
        self.write(CONTRACT, "# Routes\n**Status: Partial**\nHarbor checks use `HarborController`.\n")
        for n in range(8):
            self.write(f"docs/zone{n}/README.md", """# Guide
| Area | Guide |
|---|---|
| Harbor | [Permits](../contracts/routes.md) |
""")
        self.sync()
        report, err = preflight_change(*self.args, task="Check harbor permits")
        self.assertIsNone(err)
        intent = report["details"]["intent"]
        self.assertEqual(len(intent["suggestions"]), 8)
        self.assertEqual(intent["suggestions"][0]["path"], CONTRACT)
        self.assertIn("HarborController", intent["suggestions"][0]["snippet"])
        self.assertFalse(intent["rules"])

    def test_reserve_schema_and_freshness(self):
        self.write("docs/contracts/boats.md", "# Boats\nSee `BoatRecord`.\n")
        path = "src/domain/BoatRecord.java"
        self.write(path, '@io.swagger.v3.oas.annotations.media.Schema(title = "Frota pesqueira")\n'
                         'public record BoatRecord(String id) {}')
        self.sync()
        query = "frota pesqueira"
        self.assertEqual(list(self.contracts(query)), ["docs/contracts/boats.md"])
        self.write(path, "public record BoatRecord(String id) {}")
        self.assertFalse(self.contracts(query))
        (self.root / path).unlink()
        self.assertFalse(self.contracts(query))

    def test_shared_inferred_link_needs_corroboration_and_boost_does_not_stack(self):
        self.write(CONTROLLER, IMPORT + '@Tag(name = "Harbor access", description = "Harbor access rules")\n'
                   'public class HarborController {}')
        self.write(CONTRACT, "# Routes\nSee `HarborController` for the harbor.\n")
        self.write("docs/contracts/other.md", "# Inventory\nAccess also uses `HarborController`.\n")
        self.sync()
        q = "harbor access"
        ranked = self.contracts(q)
        fields, = [d["declaration_terms"] for d in self.args[2].values() if "declaration_terms" in d]
        self.assertEqual(len(fields), 2)
        fields.pop()
        self.assertEqual(ranked[CONTRACT].score, self.contracts(q)[CONTRACT].score)
        for d in self.args[2].values():
            d.pop("declaration_terms", None)
        legacy = self.contracts(q)
        self.assertGreater(ranked[CONTRACT].score, legacy[CONTRACT].score)
        other = "docs/contracts/other.md"
        self.assertEqual(ranked[other].score, legacy[other].score)
