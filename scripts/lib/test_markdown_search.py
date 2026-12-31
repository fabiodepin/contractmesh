"""End-to-end retrieval of business vocabulary that is absent from titles."""
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from contractmesh.engine.intent_review import review_intent
from contractmesh.engine.preflight_change import preflight_change
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import fetch_hits, load_index, search_documents


class MarkdownSearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.write("contractmesh.yml", """name: sample
repos:
  - path: .
    name: museum
index:
  mode: allowlist
  include:
    - docs/**
  exclude:
    - docs/private/**
""")
        self.write("docs/contracts/loans.md", """# Regras de empréstimo
**Status: Partial**
## Contexto
O acervo inclui peças em trânsito.
## Resumo
| Categoria | Conta |
|---|---|
| **Trânsito** | Todas as peças despachadas hoje |
""")
        self.write("docs/guide.md", """# Notas da operação
| Classe | Conta |
|---|---|
| Trânsito | Apenas as remessas sem recibo |

Registrar a devolução no balcão.
<!-- materialinvisivel -->
~~~
exemploinvisivel
~~~
""")
        self.write("docs/private/ignored.md", "# Fora de escopo\nTrânsito e confidencialxyz.\n")
        self.write("docs/other.md", "# Outros\nIntransitório e retransito.\n")
        self.sync()

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text, encoding="utf-8")

    def sync(self):
        sync_index(self.root, quiet=True)
        self.args = (self.root, *load_index(self.root))

    def search(self, query, **kwargs):
        hits, err = search_documents(*self.args, query=query, **kwargs)
        self.assertIsNone(err)
        return hits

    def test_query_recovers_both_definitions_and_their_chunks(self):
        expected = {"docs/contracts/loans.md", "docs/guide.md"}
        for query in ("trânsito", "Transito", "TRÂNSITO", "tra\u0302nsito",
                      "Como calcular a quantidade em trânsito?"):
            hits = self.search(query)
            self.assertEqual({hit.path for hit in hits}, expected)
            self.assertTrue(all("Trânsito" in hit.snippet for hit in hits))
            result, err = fetch_hits(*self.args, query=query)
            self.assertIsNone(err)
            self.assertEqual({h["path"] for h in result["hits"]}, expected)
            self.assertTrue(all("Trânsito" in h["chunk"]["text"] for h in result["hits"]))
            contract, = [hit for hit in hits if hit.kind == "contract"]
            self.assertEqual(contract.heading, "Resumo")
            self.assertEqual(contract.trust_level, "partial")
        self.assertNotIn("body_terms", json.dumps(self.args[1]))

    def test_body_hits_are_suggestions_only(self):
        report, err = preflight_change(*self.args, task="Conferir o trânsito")
        self.assertIsNone(err)
        suggestions = report["details"]["intent"]["suggestions"]
        self.assertEqual({s["kind"] for s in suggestions}, {"contract", "doc"})
        self.assertTrue(all(s["chunk_id"] and "Trânsito" in s["snippet"] for s in suggestions))
        self.assertFalse(report["card"]["review"])
        self.assertFalse(report["agent_policy"].get("review_plan_before_editing"))
        self.assertEqual(review_intent(*self.args, task="Conferir o trânsito", plan="Exibir a soma")["status"],
                         "not_assessed")
        self.write("docs/guide.md", "# Notas\nSem dados.\n")
        report, _ = preflight_change(*self.args, task="Conferir o trânsito")
        self.assertEqual([s["path"] for s in report["details"]["intent"]["suggestions"]],
                         ["docs/contracts/loans.md"])
        self.sync()
        self.assertFalse(self.search("trânsito", kind="doc"))

    def test_navigation_rows_stay_searchable_without_outvoting_definitions(self):
        directory = """# Catálogo
| Assunto | Referência |
|---|---|
| [Trânsito](loans.md#resumo) | Manual |
| **Restauro** | [Procedimento](./work.md) |
| Seguro | As peças precisam de laudo |
"""
        for name in ("docs/contracts/README.md", "docs/Index.md"):
            self.write(name, directory)
        self.write("docs/pricing.md", "# Tarifas\nSeguro e restauro.\n")
        self.sync()
        transit = self.search("trânsito")
        self.assertIn("docs/contracts/loans.md", {h.path for h in transit[:2]})
        self.assertGreater(transit[1].score, transit[2].score)
        self.assertEqual({h.path for h in transit[2:]}, {"docs/contracts/README.md", "docs/Index.md"})
        for name in ("docs/contracts/README.md", "docs/Index.md"):
            labels = {q: next(h.score for h in self.search(q) if h.path == name)
                      for q in ("restauro", "seguro")}
            self.assertGreater(labels["seguro"], labels["restauro"])

    def test_scope_word_boundaries_and_hidden_examples(self):
        self.assertEqual([h.path for h in self.search("devolucao")], ["docs/guide.md"])
        for q in ("exemploinvisivel", "materialinvisivel", "confidencialxyz", "transit"):
            self.assertFalse(self.search(q), q)
        for opts in ({"kind": "code_anchor"}, {"kind": "change_spec"}, {"repo": "elsewhere"}):
            self.assertFalse(self.search("transito", **opts))
        self.assertFalse(self.search("", symbol="transito"))
        self.assertFalse(self.search("", gap="EX-KG-123"))
        self.assertEqual(len(self.search("transito", limit=1)), 1)

    def test_proposed_departure_is_advisory_and_never_infers_approval(self):
        for task in ("Remover peças despachadas do trânsito",
                     "Decisão já aprovada pela gestão, retirar peças despachadas",
                     "Show only peças despachadas"):
            report, err = preflight_change(*self.args, task=task)
            self.assertIsNone(err)
            intent = report["details"]["intent"]
            advice = intent["behavior_review"]
            self.assertEqual(advice["path"], "docs/contracts/loans.md")
            self.assertEqual(advice["trust_level"], "partial")
            self.assertTrue(advice["advisory"])
            self.assertIn("peças despachadas", advice["current_behavior"])
            self.assertIn("already authorized", advice["guidance"])
            self.assertIn("until the owner decides", advice["guidance"])
            self.assertNotIn("plan_review", intent)
            self.assertFalse(report["agent_policy"]["requires_confirmation"])
            self.assertFalse(report["card"]["review"])
            self.assertFalse(intent["rules"])

    def test_behavior_advice_requires_fresh_relevant_partial_evidence(self):
        for task in ("Listar peças despachadas", "Remove the extra columns",
                     "Atualizar cores sem alterar peças despachadas",
                     "Update colors without changing peças despachadas",
                     "Retirar peças", "Remover remessas sem recibo"):
            report, err = preflight_change(*self.args, task=task)
            self.assertIsNone(err)
            self.assertNotIn("behavior_review", report["details"]["intent"])
        self.write("docs/contracts/loans.md", "# Regra revista\nOutro comportamento.\n")
        report, _ = preflight_change(*self.args, task="Remover peças despachadas")
        self.assertNotIn("behavior_review", report["details"]["intent"])

    def test_match_beyond_chunk_budget(self):
        target = "| Retiradas | Somente após a assinatura |"
        self.write("docs/catalog.md", "# Inventário\n| Item | Regra |\n|---|---|\n"
                   + "| Entregas | Conferir no balcão |\n" * 160 + target + "\n")
        self.sync()
        result, err = fetch_hits(*self.args, query="retiradas", max_chars_per_chunk=90)
        self.assertIsNone(err)
        hit, = result["hits"]
        self.assertTrue(result["truncated"])
        self.assertIn(target, hit["chunk"]["text"])
        self.assertGreater(hit["chunk"]["offset"], 4000)
        self.assertLessEqual(result["chars_used"], 90)
        tiny, _ = fetch_hits(*self.args, query="retiradas", max_total_chars=2)
        self.assertLessEqual(tiny["chars_used"], 2)

    def test_legacy_local_index_still_supports_metadata(self):
        for local in self.args[2].values():
            local.pop("body_terms", None)
            local.pop("table_labels", None)
        self.assertFalse(self.search("transito"))
        self.assertEqual(self.search("loans")[0].path, "docs/contracts/loans.md")

    def test_mcp_snippet_and_read_respect_scope(self):
        if not importlib.util.find_spec("mcp"):
            self.skipTest("MCP optional dependency missing")
        from contractmesh.mcp import server
        with patch.dict(os.environ, CONTRACTMESH_WORKSPACE=str(self.root)):
            hits = json.loads(server.search_docs(query="trânsito", kind="doc"))["hits"]
            self.assertEqual(len(hits), 1)
            self.assertIn("sem recibo", hits[0]["snippet"])
            result = json.loads(server.fetch_hits(query="trânsito", kind="doc"))
            self.assertIn("sem recibo", result["hits"][0]["chunk"]["text"])
