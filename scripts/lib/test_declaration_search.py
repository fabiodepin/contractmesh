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

    def test_exact_labels_preserve_order_but_ignore_accents_case_and_spacing(self):
        self.write(CONTROLLER, IMPORT + """
@Tag(name = "Entrada marítima", description = "Controle portuário")
public class HarborController {}
""")
        self.sync()

        def score(query):
            return self.contracts(query)[CONTRACT].score

        exact = score("Entrada marítima")
        self.assertEqual(exact, score("  ENTRADA   maritima  "))
        self.assertEqual(exact, score("Entrada mari\u0301tima"))
        for query in ("marítima entrada", "entrada_marítima", "entrada marítima extra",
                      "entrada de marítima", "entrada marítima marítima", "controle portuário"):
            self.assertLess(score(query), exact, query)
        self.assertNotIn("declaration_label_keys", json.dumps(self.args[1]))
        keys, = [d["declaration_label_keys"] for d in self.args[2].values() if "declaration_label_keys" in d]
        self.assertEqual(len(keys), 1)
        self.assertRegex(keys[0], r"^[a-f0-9]{64}$")
        self.assertNotIn("Entrada marítima", json.dumps(self.args[2], ensure_ascii=False))
        for d in self.args[2].values():
            d.pop("declaration_label_keys", None)
        # Older indexes have unordered term sets, never evidence of an exact label.
        self.assertLess(score("Entrada marítima"), exact)
        self.assertEqual(score("Entrada marítima"), score("marítima entrada"))

    def test_short_variants_rank_below_exact_labels_and_above_keyword_matches(self):
        self.write(CONTROLLER, IMPORT + '@Tag(name = "Acesso marítimo")\nclass HarborController {}')
        self.write(CONTRACT, "# Routes\n**Status: Partial**\nAcesso via `HarborController`.\n")
        self.write("docs/contracts/catalog.md", "# Catalog\nAcesso ao setor marítimo.\n")
        self.sync()

        def score(query):
            return self.contracts(query)[CONTRACT].score

        exact = score("Acesso marítimo")
        keywords = score("acesso sem marítimo")
        for query in ("MARITIMO acesso", " acesso   com   mari\u0301timo ", "acesso with marítimo"):
            self.assertLess(score(query), exact, query)
            self.assertGreater(score(query), keywords, query)
            report, err = preflight_change(*self.args, task=query)
            self.assertIsNone(err)
            intent = report["details"]["intent"]
            self.assertEqual(intent["suggestions"][0]["path"], CONTRACT)
            self.assertEqual(intent["suggestions"][0]["trust_level"], "partial")
            self.assertFalse(intent["rules"])
        for query in ("acesso ou marítimo", "acesso without marítimo", "acesso de marítimo",
                      "acesso não marítimo", "marítimo com acesso", "acesso com marítimo extra",
                      "marítimo acesso acesso", "marítimo/acesso", "marítimo_acesso",
                      "marítimo, acesso", "marítimo acesso 2", "remover acesso com marítimo"):
            self.assertEqual(score(query), keywords, query)

    def test_variants_need_contract_evidence_and_a_complete_current_name(self):
        self.write(CONTROLLER, IMPORT + '@Tag(name = "Harbor access")\nclass HarborController {}')
        self.sync()

        def scores():
            return [self.contracts(q)[CONTRACT].score for q in ("access harbor", "harbor without access")]

        # A symbol mention alone has no independent body term.
        reverse, keywords = scores()
        self.assertEqual(reverse, keywords)
        self.write(CONTRACT, "# Routes\nHarbor entry uses `HarborController`.\n")
        for field in ('description = "Harbor access"', 'name = "Harbor access rules"',
                      'name = "Harbor-access"', 'name = "Harbor harbor access"'):
            self.write(CONTROLLER, IMPORT + f'@Tag({field})\nclass HarborController {{}}')
            self.sync()
            reverse, keywords = scores()
            self.assertEqual(reverse, keywords, field)
        self.write(CONTROLLER, IMPORT + '@Tag(name = "Harbor access")\nclass HarborController {}')
        self.sync()
        reverse, keywords = scores()
        self.assertGreater(reverse, keywords)
        blocked = self.contracts("access harbor", suggestion_filter=lambda d: d["path"] != CONTROLLER)
        self.write(CONTROLLER, "class HarborController {}")
        self.assertEqual(self.contracts("access harbor")[CONTRACT].score, blocked[CONTRACT].score)
        self.assertLess(blocked[CONTRACT].score, keywords)

    def test_label_breaks_excerpt_ties_without_overriding_a_closer_passage(self):
        self.write(CONTROLLER, IMPORT + '@Tag(name = "Harbor access")\nclass HarborController {}')
        body = """# Rules
## Overview
Harbor maps.
Harbor routes.
## Operations
Access via `HarborControllerLegacy`.
Access via `HarborController`.
"""
        self.write(CONTRACT, body)
        self.sync()
        for q in ("access harbor", "harbor with access", "harbor access"):
            hit = self.contracts(q)[CONTRACT]
            self.assertEqual(hit.heading, "Operations")
            self.assertEqual(hit.snippet, "Access via `HarborController`.")
        self.write(CONTRACT, body + "## Policy\nHarbor access requires a permit.\n")
        self.sync()
        self.assertEqual(self.contracts("access harbor")[CONTRACT].heading, "Policy")

    def test_exact_match_beats_earlier_partial_anchor_without_stacking(self):
        self.write(CONTRACT, """---
related_anchors:
  - HarborController
  - BoatRecord
---
# Routes
""")
        self.write(CONTROLLER, IMPORT + '@Tag(name = "Frota pesqueira regional")\nclass HarborController {}')
        path = "src/domain/BoatRecord.java"
        self.write(path, '@io.swagger.v3.oas.annotations.media.Schema(title = "Frota pesqueira")\n'
                         'public record BoatRecord(String id) {}')
        self.sync()
        q = "frota pesqueira"
        score = self.contracts(q)[CONTRACT].score
        self.assertGreater(score, self.contracts("pesqueira frota")[CONTRACT].score)
        self.write(CONTROLLER, IMPORT + '@Tag(name = "Frota pesqueira")\nclass HarborController {}')
        self.sync()
        self.assertEqual(score, self.contracts(q)[CONTRACT].score)
        self.write(path, "public record BoatRecord(String id) {}")
        self.write(CONTROLLER, IMPORT + '@Tag(description = "Frota pesqueira")\nclass HarborController {}')
        self.assertFalse(self.contracts(q))
        self.sync()
        self.assertLess(self.contracts(q)[CONTRACT].score, score)

    def test_exact_label_promotes_only_the_corroborated_contract(self):
        self.write(CONTROLLER, IMPORT + '@Tag(name = "Harbor access")\npublic class HarborController {}')
        self.write(CONTRACT, "# Entry\n**Status: Partial**\nHarbor entry uses `HarborController`.\n")
        self.write("docs/contracts/tickets.md", "# Harbor tickets\nAccess via `harbor_pass`.\n")
        self.write("docs/contracts/catalog.md", "# Directory\nRelated: `HarborController`.\n")
        self.sync()
        hits = self.contracts("harbor access")
        self.assertEqual(next(iter(hits)), CONTRACT)
        self.assertNotIn("docs/contracts/catalog.md", hits)
        self.assertEqual(hits[CONTRACT].trust_level, "partial")
        self.assertLess(self.contracts("harbor access tickets")[CONTRACT].score,
                        self.contracts("access harbor")[CONTRACT].score)
        self.assertEqual(next(iter(self.contracts("harbor access tickets"))), "docs/contracts/tickets.md")

    def test_shared_label_in_another_repo_requires_an_explicit_link(self):
        self.write("contractmesh.yml", CONFIG.replace("path: .\n    name: demo", "path: api\n    name: api")
                   .replace("src/**", "api/**"))
        self.write("api/" + CONTROLLER, IMPORT + '@Tag(name = "Harbor access")\nclass HarborController {}')
        body = "# Routes\nHarbor entry uses `HarborController`.\n"
        self.write("api/" + CONTRACT, body)
        self.write(CONTRACT, body)
        self.sync()
        direct = self.contracts("harbor access")
        reversed_terms = self.contracts("access harbor")
        self.assertGreater(direct["api/" + CONTRACT].score, reversed_terms["api/" + CONTRACT].score)
        self.assertEqual(direct[CONTRACT].score, reversed_terms[CONTRACT].score)
        self.assertGreater(reversed_terms["api/" + CONTRACT].score, reversed_terms[CONTRACT].score)
        self.write(CONTRACT, "---\nrelated_anchors:\n  - HarborController\n---\n" + body)
        self.sync()
        self.assertGreater(self.contracts("harbor access")[CONTRACT].score, direct[CONTRACT].score)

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
