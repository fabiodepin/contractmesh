"""Offline regression cases for task, plan, completion and decision history."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from contractmesh.engine.decisions import import_reference, record_decision
from contractmesh.engine.intent import intent_context
from contractmesh.engine.intent_review import review_intent
from contractmesh.engine.obligations import compute_completion_check
from contractmesh.engine.preflight_change import preflight_change
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import fetch_hits, index_status, load_index

ROOT = Path(__file__).resolve().parents[2]
CID = "CM-CONTRACT-001"
GOOD = "Agents read confirmed contracts and decisions before editing code. PR checks follow."
BAD = "Find the rules a code change could break and the tests to run before you merge."


def assessment(packet, verdict="aligned"):
    check, = packet["checks"]
    return {"snapshot": packet["snapshot"], "assessments": [{
        "rule_id": check["rule_id"], "target": check["target"],
        "rule_quote": "Lead the product introduction", "target_quote": check["excerpt"],
        "verdict": verdict, "explanation": "The introduction puts agent guidance first."
    }]}


class IntentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for f in ["contractmesh.yml", "docs/contracts/product.md",
                  "docs/contracts/product.bindings.yml", "docs/adrs/001-agent-context.md"]:
            (self.root / f).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(ROOT / f, self.root / f)
        self.contract = self.root / "docs/contracts/product.md"
        self.readme = self.root / "README.md"
        self.readme.write_text(BAD)
        for f in ["docs/ai/notes.md", "contractmesh/engine/example.py", "scripts/lib/test_example.py"]:
            (self.root / f).parent.mkdir(exist_ok=True, parents=True)
            (self.root / f).write_text("class Example:\n    pass\n")
        self.sync()

    def sync(self):
        sync_index(self.root, quiet=True)
        self.args = self.root, *load_index(self.root)

    def test_self_index(self):
        status = index_status(self.root, deep=True)
        self.assertEqual(status["chunk_path_collisions"], 0)
        self.assertEqual(status["code_anchor_count"], 1)
        self.assertEqual(status["test_anchor_count"], 1)
        self.assertEqual(sum(d["path"] == "docs/ai/notes.md" for d in self.args[1]["documents"]), 1)

    def test_before_paths_exist(self):
        for kwargs in [dict(task="Melhorar a apresentacao do produto"), dict(task="Review README.md"),
                       dict(category="positioning"), dict(paths=["README.md"])]:
            result, err = preflight_change(*self.args, **kwargs)
            self.assertIsNone(err)
            self.assertEqual(result["card"]["review"], [CID])
            self.assertTrue(result["agent_policy"]["review_plan_before_editing"])
            self.assertEqual(result["details"]["adrs"][0]["external_id"], "ADR-CM-001")
            self.assertIn("before implementation", result["card"]["text"])
        other, _ = preflight_change(*self.args, task="Debug a counter in readmeParser")
        self.assertEqual(other["card"]["review"], [])
        self.assertEqual(other["details"]["intent"]["rules"][0]["matches"], [{"always": True}])
        self.assertFalse(other["agent_policy"]["requires_confirmation"])

    def test_contextual_short_form_only_expands_task_selectors(self):
        sidecar = self.contract.with_suffix(".bindings.yml")
        sidecar.write_text(sidecar.read_text().replace("        - README\n",
                                                       "        - identidade visual|logotipo\n"))
        self.sync()
        for task in ("Mudar o logo do portal", "Desenhar uma nova LOGO", "Mostrar seu logo",
                     "Exibir logo da empresa", "Usar o logo que o cliente enviou"):
            report, err = preflight_change(*self.args, task=task)
            self.assertIsNone(err)
            rule, = [r for r in report["details"]["intent"]["rules"] if r["required_review"]]
            self.assertEqual(rule["matches"][0]["task_alias"], "logo")
            self.assertEqual(review_intent(*self.args, task=task, plan=GOOD)["status"], "pending")
        for task in ("Resolver logo que possível", "Logo após salvar", "Vou logo de manhã",
                     "Trocar o logon", "Mudar o logotipoExtra", "Atualizar o catálogo"):
            self.assertFalse(any(r["required_review"] for r in
                                 intent_context(*self.args, task=task)["rules"]), task)
        self.assertFalse(any(r["required_review"] for r in
                             intent_context(*self.args, category="o logo")["rules"]))

    def configure_compounds(self):
        sidecar = self.contract.with_suffix(".bindings.yml")
        sidecar.write_text(sidecar.read_text().replace(
            "      tasks:\n", "      symbols:\n        - AtlasController\n"
            "      tasks:\n        - entrada Atlas|entrada com Atlas\n"
            "        - Atlas login|Cloud login\n        - logotipo\n"))
        with (self.root / "contractmesh.yml").open("a") as stream:
            stream.write('  intent_compounds:\n    - "Atlas Cloud"\n    - Logo Azul\n')
        self.sync()

    def test_compounds_bound_each_occurrence_without_disabling_other_selectors(self):
        self.configure_compounds()
        for task in ("entrada Atlas Cloud", "entrada com ATLAS   CLOÚD", "entrada Atlas-Cloud",
                     "entrada Atlas_Cloud", "Atlas Cloud login", "entrada Atlas Cloud e entrada Atlas Cloud",
                     "Trocar o logo azul"):
            report, err = preflight_change(*self.args, task=task)
            self.assertIsNone(err)
            self.assertFalse(report["card"]["review"], task)
            self.assertNotIn("plan_review", report["details"]["intent"])
            self.assertEqual(review_intent(*self.args, task=task, plan=GOOD)["status"], "not_assessed")
        task = "entrada Atlas Cloud"
        for scope in (dict(paths=["README.md"]), dict(category="positioning"), dict(symbols=["AtlasController"])):
            report, err = preflight_change(*self.args, task=task, **scope)
            self.assertIsNone(err)
            rule, = [r for r in report["details"]["intent"]["rules"] if r["required_review"]]
            self.assertFalse(any("task_phrase" in m for m in rule["matches"]))
        for task in ("entrada Atlas", "entrada Atlas Cloud e entrada Atlas", "entrada Atlas e entrada Atlas Cloud",
                     "entrada Atlas Cloud e Atlas login", "entrada Atlas Cloud e product pitch",
                     "entrada Atlas Cloudy", "entrada Atlas. Cloud login", "entrada Atlas, Cloud",
                     "entrada Atlas\nCloud", "Trocar o logo azul e o logo do site"):
            self.assertTrue(any(r["required_review"] for r in intent_context(*self.args, task=task)["rules"]), task)

    def test_compounds_apply_to_search_and_allow_the_whole_name(self):
        self.configure_compounds()
        task = "entrada Atlas Cloud"
        hits, err = fetch_hits(*self.args, query=task)
        self.assertIsNone(err)
        self.assertNotIn(CID, [h.get("external_id") for h in hits["hits"]])
        sidecar = self.contract.with_suffix(".bindings.yml")
        sidecar.write_text(sidecar.read_text().replace("        - logotipo\n", "        - Atlas Cloud\n"))
        self.sync()
        hits, _ = fetch_hits(*self.args, query=task)
        self.assertEqual(hits["hits"][0]["external_id"], CID)
        packet = review_intent(*self.args, task=task, plan=GOOD)
        self.assertEqual(packet["status"], "pending")
        self.assertEqual(packet["rules"][-1]["matches"], [{"task_phrase": "Atlas Cloud"}])

    def test_compound_changes_invalidate_plans_and_invalid_settings_are_rejected(self):
        self.configure_compounds()
        manifest = self.root / "contractmesh.yml"
        initial = manifest.read_text()
        task = "entrada Atlas Cloud"
        manifest.write_text(initial.split("  intent_compounds:")[0])
        packet = review_intent(*self.args, task=task, plan=GOOD)
        self.assertEqual(packet["status"], "pending")
        data = self.inline_plan(task=task)
        unchanged = self.inline_plan(task="README")
        manifest.write_text(initial)
        with self.assertRaisesRegex(ValueError, "Stale"):
            review_intent(*self.args, task=task, plan_review=data)
        with self.assertRaisesRegex(ValueError, "Stale"):
            review_intent(*self.args, task="README", plan_review=unchanged)
        after = review_intent(*self.args, task=task, paths=["docs/ai/notes.md"], baseline=packet["baseline"])
        self.assertEqual(after["versions"], packet["versions"])
        self.assertTrue(after["baseline_changed"])
        self.assertEqual(after["status"], "conflict")
        for setting in (" Atlas Cloud", "\n    - Atlas", "\n    - A|B C",
                        "\n    - Atlas Cloud\n    - ÁTLAS cloud"):
            manifest.write_text(initial.split("  intent_compounds:")[0] + "  intent_compounds:" + setting + "\n")
            with self.assertRaisesRegex(ValueError, "intent_compounds"):
                intent_context(*self.args, task=task)
            with self.assertRaisesRegex(ValueError, "intent_compounds"):
                sync_index(self.root, quiet=True)

    def test_search_reuses_scoped_terms_without_prefix_guessing(self):
        sidecar = self.contract.with_suffix(".bindings.yml")
        sidecar.write_text(sidecar.read_text().replace("        - README\n",
                                                       "        - logotipo|folheto digital\n"))
        with self.contract.open("a") as stream:
            stream.write("\n## Logo\nOnly the designer may replace a logo.\n")
        self.sync()
        for task in ("Mudar o logo do portal", "Desenhar o folheto digital"):
            result, error = fetch_hits(*self.args, query=task)
            self.assertIsNone(error)
            hit = result["hits"][0]
            self.assertEqual(hit["external_id"], CID)
            self.assertIn("Lead the product introduction", hit["chunk"]["text"])
        for task in ("Enviar logo que possível", "Logo após salvar", "Alterar o logon",
                     "Corrigir logo a fila", "Trocar folheto impresso", "Logo mais"):
            result, _ = fetch_hits(*self.args, query=task)
            self.assertNotIn(CID, [h.get("external_id") for h in result["hits"]], task)
        sidecar.write_text(sidecar.read_text().replace("logotipo|folheto digital", "outro"))
        self.sync()
        result, _ = fetch_hits(*self.args, query="folheto digital")
        self.assertEqual(result["count"], 0)

    def test_plan_and_actual(self):
        proposed = review_intent(*self.args, task="Novo README", plan=GOOD)
        self.assertEqual(proposed["status"], "pending")
        reviewed = review_intent(*self.args, task="Novo README", plan=GOOD, feedback=assessment(proposed))
        self.assertEqual(reviewed["status"], "agent_aligned")
        bad = review_intent(*self.args, task="Novo README", plan=BAD)
        self.assertEqual(bad["status"], "review")
        self.readme.write_text(f"# Product\n\n<!-- {GOOD} -->\n```\n{GOOD}\n```\n{BAD}\n\n{GOOD}")
        result = compute_completion_check(self.root, ["README.md"], baseline=proposed["baseline"])
        self.assertFalse(result["can_mark_done"])
        self.assertEqual(result["intent_review"]["checks"][0]["excerpt"], BAD)
        self.assertEqual(result["status"], "warning")
        self.readme.write_text(GOOD)
        packet = review_intent(*self.args, paths=["README.md"])
        self.assertTrue(compute_completion_check(self.root, ["README.md"], feedback=assessment(packet))["can_mark_done"])
        self.readme.unlink()
        self.assertTrue(review_intent(*self.args, paths=["README.md"])["checks"][0]["missing_file"])

    def inline_plan(self, plan=GOOD, **scope):
        pre, err = preflight_change(*self.args, **scope)
        self.assertIsNone(err)
        key = pre["details"]["intent"]["plan_review"]["preflight"]
        return {"preflight": key, "plan": plan, "assessments": [{
            "rule_id": CID + "#2", "rule_quote": "Lead the product introduction",
            "target_quote": plan, "verdict": "aligned", "explanation": "Agent context comes first.",
        }]}

    def test_inline_matches_packet_and_keeps_after_edit_independent(self):
        scope = dict(task="README", paths=["docs/ai/notes.md", "README.md"])
        data = self.inline_plan(**scope)
        inline = review_intent(*self.args, **scope, plan_review=data)
        packet = review_intent(*self.args, **scope, plan=GOOD)
        normal = review_intent(*self.args, **scope, plan=GOOD, feedback=assessment(packet))
        for key in ("baseline", "snapshot", "status", "pending", "stage", "agent_policy"):
            self.assertEqual(inline[key], normal[key])
        self.assertEqual(inline["status"], "agent_aligned")
        self.assertTrue(inline["advisory"])
        self.assertEqual(inline["checks"][0]["agent_assessment"]["target"], "plan")
        self.assertFalse(compute_completion_check(self.root, ["README.md"],
                         baseline=inline["baseline"])["can_mark_done"])
        with self.assertRaises(ValueError):
            review_intent(*self.args, **scope, feedback=data)

    def test_inline_checks_inputs_quotes_and_decision_versions(self):
        scope = dict(task="README", symbols=["Example"])
        data = self.inline_plan(**scope)
        for other in ({"task": "New README"}, {"symbols": []}, {"paths": ["README.md"]},
                      {"category": "positioning"}):
            with self.assertRaisesRegex(ValueError, "Stale"):
                review_intent(*self.args, **(scope | other), plan_review=data)
        for other in ({"plan": GOOD}, {"draft": GOOD}, {"feedback": {}}):
            with self.assertRaises(ValueError):
                review_intent(*self.args, **scope, **other, plan_review=data)
        row, = data["assessments"]
        for invalid in ({"plan": BAD}, {"approved_by": "agent"}, {"assessments": []},
                        {"assessments": [row, row]}, {"assessments": [None]},
                        {"assessments": [dict(row, target="README.md")]},
                        {"assessments": [dict(row, rule_quote="made up")]}):
            with self.assertRaises(ValueError):
                review_intent(*self.args, **scope, plan_review=data | invalid)
        self.assertEqual(review_intent(*self.args, **scope, baseline="old",
                                       plan_review=data)["status"], "conflict")
        self.contract.write_text(self.contract.read_text() + "\nMore background.\n")
        self.sync()
        with self.assertRaisesRegex(ValueError, "Stale"):
            review_intent(*self.args, **scope, plan_review=data)

    def test_inline_recovers_only_symbols_derived_from_the_same_files(self):
        scope = dict(task="README", paths=["contractmesh/engine/example.py"])
        data = self.inline_plan(**scope)
        pre, _ = preflight_change(*self.args, **scope)
        inferred = pre["details"]["symbols"]
        self.assertTrue(inferred)
        implicit = review_intent(*self.args, **scope, plan_review=data)
        explicit = review_intent(*self.args, **scope, symbols=inferred, plan_review=data)
        self.assertEqual(implicit["status"], "agent_aligned")
        self.assertEqual(implicit, explicit)
        other = self.inline_plan(**scope, symbols=["IndependentSymbol"])
        with self.assertRaisesRegex(ValueError, "Stale"):
            review_intent(*self.args, **scope, plan_review=other)

    def test_inline_preserves_signals_and_requires_all_rules(self):
        scope = dict(task="README")
        data = self.inline_plan(BAD, **scope)
        self.assertEqual(review_intent(*self.args, **scope, plan_review=data)["status"], "review")
        data = self.inline_plan(**scope)
        for verdict, expected in (("uncertain", "review"), ("conflict", "conflict")):
            data["assessments"][0]["verdict"] = verdict
            self.assertEqual(review_intent(*self.args, **scope, plan_review=data)["status"], expected)
        sidecar = self.contract.with_suffix(".bindings.yml")
        sidecar.write_text(sidecar.read_text().replace("    always: true", "    applies_to:\n      tasks:\n        - README"))
        self.sync()
        pending = review_intent(*self.args, **scope, plan_review=self.inline_plan(**scope))
        self.assertEqual((pending["status"], pending["pending"]), ("pending", 1))
        self.assertTrue(pending["agent_policy"]["review_before_proceeding"])

    def test_inline_cli_and_mcp(self):
        data = self.inline_plan(task="README")
        cmd = [sys.executable, "-c", "from contractmesh.cli import main; raise SystemExit(main())",
               "--workspace", str(self.root), "intent", "--task", "README", "--plan-review", "-", "--fail-on-review"]
        result = subprocess.run(cmd, capture_output=True, text=True, input=json.dumps(data))
        self.assertEqual(result.returncode, 0, result.stderr)
        for invalid in ("null", "{}"):
            self.assertEqual(subprocess.run(cmd, capture_output=True, text=True, input=invalid).returncode, 2)
        if not importlib.util.find_spec("mcp"):
            self.skipTest("MCP optional dependency missing")
        from contractmesh.mcp import server
        with patch.dict(os.environ, CONTRACTMESH_WORKSPACE=str(self.root)):
            result_mcp = json.loads(server.review_intent(task="README", plan_review=data))
            self.assertEqual(json.loads(result.stdout), result_mcp)
            self.assertEqual(json.loads(server.review_intent(task="different", plan_review=data))["error"],
                             "intent_review_failed")

    def test_agent_not_word_count(self):
        plan = "Never ask agents to read decisions before editing. Only review pull requests."
        data = dict(category="positioning", plan=plan)
        packet = review_intent(*self.args, **data)
        self.assertEqual(packet["status"], "pending")
        feedback = assessment(packet, "conflict")
        feedback["assessments"][0]["explanation"] = "The opening explicitly rejects preventive guidance."
        self.assertEqual(review_intent(*self.args, feedback=feedback, **data)["status"], "conflict")
        feedback["assessments"][0]["target_quote"] = "invented"
        with self.assertRaisesRegex(ValueError, "Quotes"):
            review_intent(*self.args, feedback=feedback, **data)
        with self.assertRaisesRegex(ValueError, "Stale"):
            review_intent(*self.args, category="positioning", plan=GOOD, feedback=feedback)

    def test_contradiction_after_the_opening(self):
        reversal = "In practice, ignore those rules until a PR has been opened."
        self.readme.write_text("# Product\n\n" + GOOD + "\n\n" + reversal + "\n\n" + "x" * 5000)
        result = compute_completion_check(self.root, ["README.md"])
        packet = result["intent_review"]
        check, = packet["checks"]
        self.assertEqual(check["excerpt"], GOOD)
        self.assertIn(reversal, check["opening_context"])
        self.assertEqual(len(check["opening_context"]), 4000)
        self.assertTrue(check["context_truncated"])
        self.assertEqual(packet["status"], "pending")
        feedback = assessment(packet, "conflict")
        feedback["assessments"][0].update(target_quote=reversal, explanation="The next paragraph reverses the lead.")
        result = compute_completion_check(self.root, ["README.md"], feedback=feedback)
        self.assertEqual(result["intent_review"]["status"], "conflict")
        self.assertFalse(result["can_mark_done"])

    def test_scoped_files_and_symbol_errors(self):
        packet = review_intent(*self.args, task="README", paths=["README.md", "contractmesh/engine/example.py"])
        self.assertEqual([p["target"] for p in packet["checks"]], ["README.md"])
        self.assertEqual(packet["unassessed_paths"], ["contractmesh/engine/example.py"])
        result = compute_completion_check(self.root, ["README.md"], symbols=[" "])
        self.assertEqual(result["error"]["code"], "intent_review_failed")

    def test_task_does_not_expand_declared_paths(self):
        (self.root / "docs/README.md").write_text("Documentation index.")
        paths = ["docs/README.md", "contractmesh/engine/example.py"]
        task = "Simular a revisão do README"
        packet = review_intent(*self.args, task=task, category="positioning", paths=paths)
        self.assertEqual(packet["checks"], [])
        self.assertEqual(packet["status"], "not_assessed")
        self.assertEqual(packet["unassessed_paths"], sorted(paths))
        packet = review_intent(*self.args, paths=paths + ["README.md"])
        self.assertEqual([row["target"] for row in packet["checks"]], ["README.md"])
        self.assertEqual(review_intent(*self.args, task=task, plan=BAD)["status"], "review")

    def test_stale_or_incomplete_feedback(self):
        args = dict(paths=["README.md"])
        packet = review_intent(*self.args, **args)
        valid = assessment(packet)
        self.assertEqual(review_intent(*self.args, feedback=valid, **args)["status"], "review")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            review_intent(*self.args, feedback={**valid, "assessments": valid["assessments"] * 2}, **args)
        with self.assertRaisesRegex(ValueError, "snapshot"):
            review_intent(*self.args, feedback={**valid, "approved_by": "bot"}, **args)
        self.readme.write_text(BAD + "\n\nchanged after the excerpt")
        with self.assertRaisesRegex(ValueError, "Stale"):
            review_intent(*self.args, feedback=valid, **args)

    def test_unrelated_and_excluded(self):
        other = review_intent(*self.args, paths=["docs/ai/notes.md"])
        self.assertEqual(other["status"], "not_assessed")
        self.assertEqual(other["unassessed_paths"], ["docs/ai/notes.md"])
        for path in [".workspace/visibilidade/textos.md", "../README.md", "/README.md"]:
            with self.assertRaises(ValueError):
                review_intent(*self.args, paths=[path])
        self.readme.unlink()
        self.readme.symlink_to(self.contract)
        with self.assertRaisesRegex(ValueError, "symlink"):
            review_intent(*self.args, paths=["README.md"])

    def test_governance_change(self):
        packet = review_intent(*self.args, task="README", plan=GOOD)
        original = self.contract.read_text()
        self.contract.write_text(original.replace("Lead the product", "Ignore the product"))
        with self.assertRaisesRegex(ValueError, "Stale"):
            review_intent(*self.args, paths=["README.md"])
        self.sync()
        result = review_intent(*self.args, paths=["README.md"], baseline=packet["baseline"])
        self.assertEqual(result["status"], "conflict")
        self.assertTrue(result["baseline_changed"])
        self.contract.write_text(original.replace("status: confirmed", "status: draft"))
        self.sync()
        with self.assertRaisesRegex(ValueError, "confirmed"):
            intent_context(*self.args)

    def test_invalid_scope(self):
        binding = self.contract.with_suffix(".bindings.yml")
        initial = binding.read_text()
        for value in [initial.replace("tasks:", "taskss:"), initial.replace("always: true", "always: unknown"),
                      initial.replace('"2":', '"5":'), initial + "\nid: OTHER\n"]:
            binding.write_text(value)
            with self.assertRaises(ValueError):
                intent_context(*self.args)

    def test_provider_exports(self):
        gh = "https://github.com/example/demo/issues/5"
        bb = "https://bitbucket.org/example/demo/pull-requests/1"
        self.assertEqual(import_reference({"number": 5, "html_url": gh}), gh)
        self.assertEqual(import_reference({"id": 1, "links": {"html": {"href": bb}}}), bb)
        self.assertEqual(import_reference({"key": "APP-42", "self": "https://example.test/rest/api/3/issue/42"}),
                         "https://example.test/browse/APP-42")
        for item in [{"number": 4, "html_url": gh}, {"number": 5, "html_url": gh + "?token=private"},
                     {"number": 5, "html_url": gh.replace("github.com", "example.test")}]:
            with self.assertRaises(ValueError):
                import_reference(item)

    def test_manual_history_never_grants_approval(self):
        args = dict(cid=CID, approver="reviewer", approved_on="2026-01-02", reason="Example",
                    references=["https://example.test/browse/CM-12"], adr_ids=["ADR-CM-001"])
        log = self.contract.with_suffix(".decisions.jsonl")
        record_decision(*self.args, **args)
        self.assertFalse(log.exists())
        with self.assertRaises(ValueError):
            record_decision(*self.args, **{**args, "adr_ids": ["unrelated"]}, write=True)
        record_decision(*self.args, **args, write=True)
        with self.assertRaisesRegex(ValueError, "already"):
            record_decision(*self.args, **args, write=True)
        history = intent_context(*self.args)["decisions"][CID]["history"]
        self.assertEqual(history["status"], "declared")
        self.assertFalse(history["identity_verified"])
        self.assertEqual(history["records"][0]["references"][0]["key"], "CM-12")
        self.contract.write_text(self.contract.read_text() + "\nNew purpose.\n")
        self.sync()
        self.assertEqual(intent_context(*self.args)["decisions"][CID]["history"]["status"], "stale")

    def test_cli_import_discards_ticket_content(self):
        url = "https://github.com/example/demo/pull/24"
        export = self.root / "ticket.json"
        export.write_text(json.dumps({"html_url": url, "number": 24, "body": "unrelated content"}))
        cmd = [sys.executable, "-c", "from contractmesh.cli import main; raise SystemExit(main())",
               "--workspace", str(self.root), "decision", "--contract", CID, "--approver", "example-reviewer",
               "--date", "2026-01-01", "--reason", "Example", "--from-json", str(export)]
        preview = json.loads(subprocess.check_output(cmd, text=True))
        self.assertFalse(preview["written"])
        self.assertEqual(preview["record"]["references"], [url])
        path = self.root / preview["path"]
        self.assertFalse(path.exists())
        result = json.loads(subprocess.check_output(cmd + ["--write"], text=True))
        self.assertTrue(result["written"])
        self.assertEqual(json.loads(path.read_text()), preview["record"])
        self.assertNotIn("unrelated content", path.read_text())

    def test_standalone_draft_and_category(self):
        plan = review_intent(*self.args, category="positioning", plan=GOOD)
        draft = review_intent(*self.args, category="positioning", draft=GOOD)
        self.assertEqual(draft["stage"], "draft")
        self.assertNotEqual(plan["snapshot"], draft["snapshot"])
        self.assertEqual(review_intent(*self.args, category="positioning", draft=BAD)["status"], "review")
        with self.assertRaises(ValueError):
            review_intent(*self.args, category="positioning", draft=GOOD, paths=["README.md"])

    def test_no_bindings_preserves_ordinary_search(self):
        path = self.root / "contractmesh.yml"
        path.write_text(path.read_text().split("preflight:")[0])
        self.sync()
        result, err = preflight_change(*self.args, task="engineering decisions")
        self.assertIsNone(err)
        self.assertTrue(result["details"]["intent"]["suggestions"])
        self.assertFalse(result["details"]["intent"]["rules"])
        self.assertNotIn("intent_review", compute_completion_check(self.root, ["README.md"]))

    def test_suggestion_budget_counts_only_current_permitted_evidence(self):
        binding = self.contract.with_suffix(".bindings.yml")
        binding.write_text(binding.read_text().replace("        - README\n", "        - zircon\n"))
        paths = [f"docs/sample{i:02}.md" for i in range(15)]
        for path in paths:
            (self.root / path).write_text("# Notes\nZircon reserve.\n")
        self.sync()
        (self.root / paths[0]).write_text("# Replaced")
        (self.root / paths[1]).unlink()
        (self.root / ".contractmeshignore").write_text(paths[2] + "\n")
        for doc in self.args[1]["documents"]:
            if doc["path"] in paths[3:6]:
                chunk = self.root / self.args[2][doc["id"]]["chunk_path"]
                chunk.write_text("not a valid chunk")
        for task, limit in (("zircon", 1), ("zircon reserve", 3), ("zircon", 8), ("zircon reserve", 20)):
            result, error = preflight_change(*self.args, task=task, limit=limit)
            self.assertIsNone(error)
            intent = result["details"]["intent"]
            self.assertEqual(result["card"]["review"], [CID])
            self.assertIn("plan_review", intent)
            self.assertEqual([s["path"] for s in intent["suggestions"]], paths[6:6 + min(limit, 8)])
        # Once eligible sources run out, return only those that remain.
        for path in paths[8:]:
            (self.root / path).unlink()
        result, error = preflight_change(*self.args, task="zircon")
        self.assertIsNone(error)
        self.assertEqual([s["path"] for s in result["details"]["intent"]["suggestions"]], paths[6:8])

    def test_cli_and_server(self):
        cmd = [sys.executable, "-c", "from contractmesh.cli import main; raise SystemExit(main())",
               "--workspace", str(self.root), "intent", "--after", "--path", "README.md", "--fail-on-review"]
        result = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        if not importlib.util.find_spec("mcp"):
            self.skipTest("MCP optional dependency missing")
        from contractmesh.mcp import server
        with patch.dict(os.environ, CONTRACTMESH_WORKSPACE=str(self.root)):
            self.assertEqual(json.loads(result.stdout), json.loads(server.review_intent(paths=["README.md"])))
            self.assertIn(CID, json.loads(server.preflight_change(task="README"))["card"]["review"])
            self.assertFalse(json.loads(server.completion_check(["README.md"]))["can_mark_done"])
