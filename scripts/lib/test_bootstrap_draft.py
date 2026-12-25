"""Assisted contract generation from policy-checked evidence."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from contractmesh.cli.main import main
from contractmesh.engine.bootstrap_draft import bootstrap_draft, bootstrap_verify, save_draft
from contractmesh.engine.bootstrap_suggest import suggest_bootstrap
from contractmesh.engine.build_search_index import parse_front_matter
from contractmesh.engine.draft_verification import verify_rules
from contractmesh.engine.sync import sync_index
from contractmesh.engine.trust_metadata import infer_trust
from contractmesh.engine.workspace_paths import workspace_layout
from contractmesh.engine.workspace_search import load_index
from scripts.lib.test_bootstrap import CONFIG, JAVA_TEST, REQUEST, SERVICE

CODE = "api/src/main/java/pkg/BatchService.java"
TEST = "api/src/test/java/pkg/BatchServiceTest.java"


class GuardEvidenceTests(unittest.TestCase):
    def check(self, lines, claim, refs=None):
        refs = range(1, len(lines) + 1) if refs is None else refs
        rule = {"text": claim, "citations": [f"S1:{n}" for n in refs]}
        return verify_rules([rule], {"path": CODE, "kind": "code"}, lines)["rules"][0]

    def test_only_the_cited_bound_can_supply_a_suggestion(self):
        lines = ["static final int MIN_COST = 3;", "static final int MAX_COST = 20;",
                 "if (cost < MIN_COST) throw new TooSmall();", "if (cost > MAX_COST) {",
                 "    throw new TooBig();", "}"]
        for claim, declaration, missing, expected in (
            ("Reject cost above 19.", 2, [4, 5], "contradicted"),
            ("Rejeitar cost acima de 20.", 2, [4, 5], "supported"),
            ("Reject cost below 3.", 1, [3], "supported"),
            ("Never reject cost below 3.", 1, [3], "contradicted"),
        ):
            with self.subTest(claim=claim):
                check = self.check(lines, claim, [declaration])
                self.assertEqual((check["status"], check["evidence"]), ("insufficient_evidence", []))
                tip = check["citation_suggestion"]
                self.assertEqual(tip["missing_citations"], [f"S1:{n}" for n in missing])
                self.assertEqual((tip["trust_level"], tip["status_if_cited"]), ("inferred", expected))
                self.assertEqual(self.check(lines, claim, [declaration, *missing])["status"], expected)
        for refs in ([1], [1, 3], [1, 4], [1, 2]):
            wrong = self.check(lines, "Reject cost above 20.", refs)
            self.assertEqual(wrong["status"], "insufficient_evidence")
            self.assertNotIn("citation_suggestion", wrong)
        both = self.check(lines, "Reject cost above 20.")
        self.assertEqual(both["evidence"], ["S1:2", "S1:4", "S1:5"])
        self.assertEqual(both["unchecked_citations"], ["S1:1", "S1:3", "S1:6"])
        inclusive = self.check(lines, "cost >= 20 triggers TooBig.", [2, 4, 5])
        self.assertEqual(inclusive["reason"], "operator_mismatch")

    def test_distinct_constants_can_disambiguate_but_repeated_uses_cannot(self):
        lines = ["static final int MAX_COUNT = 7;", "static final int MAX_OTHER = 5;",
                 "if (count > MAX_COUNT) throw new Invalid();",
                 "if (count > MAX_OTHER) throw new Invalid();"]
        claim = "Reject count above 7."
        only = self.check(lines, claim, [1])
        self.assertEqual(only["citation_suggestion"]["missing_citations"], ["S1:3"])
        repeated = self.check([*lines, lines[2]], claim, [1])
        self.assertNotIn("citation_suggestion", repeated)
        self.assertEqual(self.check(lines, claim)["reason"], "ambiguous_evidence")

    def test_length_examples_evaluate_a_point_against_the_guard(self):
        for op, size in ((">", 9), (">=", 8), ("<", 7), ("<=", 8), ("==", 8), ("!=", 9)):
            lines = ["static final int MAX_LENGTH = 0x8;", "void validate(String label) {",
                     f"    if (label.length() {op} MAX_LENGTH) {{", "        throw new Invalid();", "    }", "}"]
            for example, expected in (
                (f"A label of {size} characters passes validation.", "contradicted"),
                (f"A label with {size} characters fails validation.", "supported"),
                (f"Um label com {size} caracteres passa na validação.", "contradicted"),
                (f"Uma label de {size} caracteres falha na validação.", "supported"),
            ):
                with self.subTest(op=op, example=example):
                    result = self.check(lines, example, [1, 3, 4])
                    self.assertEqual(result["status"], expected)
                    self.assertEqual(result["evidence"], ["S1:1", "S1:3", "S1:4"])

    def test_length_needs_an_applicable_cited_throw(self):
        lines = ["static final int MAX_LENGTH = 8;", "void validate(String name) {",
                 "    if (name.length() > MAX_LENGTH) throw new Invalid();", "}"]
        claim = "A name of 9 characters passes validation."
        for text, refs in (
            (claim, [1]), (claim, [3]), (claim.replace("name", "id"), [1, 3]),
            (claim.replace("9", "8"), [1, 3]), (claim.replace("9", "7").replace("passes", "fails"), [1, 3]),
            (claim.replace("characters", "bytes"), [1, 3]), (claim.replace("9", "9.5"), [1, 3]),
            (claim[:-1] + " unless archived.", [1, 3]), (claim.replace("passes", "never passes"), [1, 3]),
        ):
            with self.subTest(text=text, refs=refs):
                result = self.check(lines, text, refs)
                self.assertEqual((result["status"], result["evidence"]), ("insufficient_evidence", []))
        for changed in (
            [*lines[:2], lines[2].replace("throw new Invalid()", "return"), "}"],
            [*lines[:2], lines[2].replace("name.length()", "name.trim().length()"), "}"],
            [*lines[:2], "    if (strict) {", lines[2], "    }", "}"],
            [*lines[:2], "    try {", lines[2], "    } catch (Invalid ignored) {}", "}"],
            [*lines[:2], lines[2], lines[2], "}"],
        ):
            self.assertEqual(self.check(changed, claim)["status"], "insufficient_evidence")


class AssistedDraftTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.put("contractmesh.yml", CONFIG)
        self.put(CODE, SERVICE + "\n// no source here\n")
        self.put(TEST, JAVA_TEST)
        self.put("other/src/main/java/pkg/BatchService.java", SERVICE)
        self.folder = workspace_layout(self.root).bootstrap_drafts_dir
        self.group = self.index()[CODE]
        self.context = bootstrap_draft(self.root, self.group)
        self.proposal = {
            **self.context["proposal_template"],
            "title": "Maximum batch size",
            "rules": [{"text": "Reject a batch above 40 items.", "citations": ["S1:4", "S1:5", "S2:7"]}],
            "questions": ["Does this limit apply to imports?"],
            "test_plan": ["Try 40 and 41 items."],
        }

    def put(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def index(self):
        sync_index(self.root, force=True, quiet=True)
        manifest, local = load_index(self.root)
        data = suggest_bootstrap(self.root, manifest, local=local)
        return {g["path"]: g["id"] for g in data["review_groups"]}

    def cli(self, *args, stdin="", code=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), patch("sys.stdin", io.StringIO(stdin)):
            actual = main(["--workspace", str(self.root), "bootstrap", "--draft", self.group, *args])
        self.assertEqual(actual, code, err.getvalue())
        return err.getvalue() if code else json.loads(out.getvalue())

    def preview(self, **overrides):
        return bootstrap_draft(self.root, self.group, proposal={**self.proposal, **overrides})

    def test_context_is_read_only_scoped_and_excludes_raw_code(self):
        self.assertEqual(self.cli("--repo", "api"), self.context)
        self.assertEqual([(s["id"], s["path"]) for s in self.context["sources_consulted"]],
                         [("S1", CODE), ("S2", TEST)])
        self.assertEqual(self.context["trust_level"], "draft")
        self.assertNotIn("private message", json.dumps(self.context))
        self.assertNotIn(str(self.root), json.dumps(self.context))
        self.assertNotIn("other/", json.dumps(self.context))
        self.assertFalse(self.folder.exists())
        self.assertEqual(self.context, bootstrap_draft(self.root, self.group))

    def test_verification_checks_each_claim_independently_of_valid_line_numbers(self):
        refs = ["S1:2", "S1:4", "S1:5"]
        rows = [
            ("Reject size above 40.", refs, "supported"),
            ("size > 41 triggers BusinessException", refs, "contradicted"),
            ("size >= 40 triggers BusinessException", refs, "contradicted"),
            ("size > 40 triggers AnotherException", refs, "contradicted"),
            ("Rejeitar size acima de 40.", refs, "supported"),
            ("Reject rows above 40.", refs, "insufficient_evidence"),
            ("Reject size above 40.", ["S1:2", "S1:5", "S2:7"], "insufficient_evidence"),
            ("Reject size above 40.", ["S1:4", "S1:5", "S2:7"], "insufficient_evidence"),
            ("Reject size above 40 except for owners.", refs, "insufficient_evidence"),
            ("Never reject size above 40.", refs, "contradicted"),
        ]
        preview = self.preview(rules=[{"text": text, "citations": citations} for text, citations, _ in rows])
        report = preview["verification"]
        self.assertEqual(report["status"], "contradicted")
        self.assertEqual([row["status"] for row in report["rules"]], [expected for _, _, expected in rows])
        self.assertEqual(report["rules"][0]["evidence"], refs)
        self.assertEqual(report["rules"][7]["reason"], "missing_definition")
        self.assertIn("contradicted", preview["markdown"])
        self.assertEqual(preview["trust_level"], "draft")
        self.assertNotIn("private message", json.dumps(report))

    def test_negative_claim_needs_an_exact_cited_rejection(self):
        refs = ["S1:2", "S1:4", "S1:5"]
        claims = ["Never reject size above 40.", "Do not reject size above 40",
                  "Nunca rejeitar size acima de 40.", "Não rejeite size acima de 40"]
        result = self.preview(rules=[{"text": text, "citations": refs} for text in claims])
        for rule in result["verification"]["rules"]:
            self.assertEqual((rule["status"], rule["reason"]), ("contradicted", "negated_guard"))
            self.assertEqual(rule["evidence"], refs)
        self.assertEqual(result["trust_level"], "draft")

    def test_negative_claim_cannot_infer_absence_or_ignore_qualifiers(self):
        refs = ["S1:2", "S1:4", "S1:5"]
        claims = ["Never reject size above 41", "Never reject size below 40",
                  "Never reject count above 40", "Never reject size above 40 except for admins",
                  "Never not reject size above 40", "Não deixar de rejeitar size acima de 40",
                  "Nunca rejeitar size acima de 40 se houver vagas"]
        rules = [{"text": text, "citations": refs} for text in claims]
        rules.extend({"text": "Never reject size above 40.", "citations": [r for r in refs if r != missing]}
                     for missing in refs)
        result = self.preview(rules=rules)
        for rule in result["verification"]["rules"]:
            self.assertEqual(rule["status"], "insufficient_evidence")
            self.assertFalse(rule["evidence"])

    def test_negated_lower_bound_needs_a_unique_throw_and_definition(self):
        definition = "static final int MIN_SIZE = 10 + 30;"
        guard = "if (size < MIN_SIZE) throw new BatchException();"
        primary = {"kind": "implementation", "path": CODE}
        for lines, expected in (
            ([definition, guard], "contradicted"),
            ([definition, guard, guard], "insufficient_evidence"),
            ([definition, definition, guard], "insufficient_evidence"),
            ([definition, "if (size < MIN_SIZE) return;"], "insufficient_evidence"),
            ([definition, "return Math.max(size, MIN_SIZE);"], "insufficient_evidence"),
            ([definition, guard.replace("<", "<=")], "insufficient_evidence"),
            ([definition.replace("+", "*"), guard], "insufficient_evidence"),
        ):
            with self.subTest(lines=lines):
                refs = [f"S1:{i}" for i in range(1, len(lines) + 1)]
                rules = [{"text": text, "citations": refs} for text in
                         ("Never reject size below 40.", "Não rejeitar size abaixo de 40.")]
                result = verify_rules(rules, primary, lines)
                self.assertEqual([r["status"] for r in result["rules"]], [expected, expected])

    def test_suggestion_requires_resubmission_and_keeps_blind_review_separate(self):
        rule = {"text": "Reject size above 41.", "citations": ["S1:2"]}
        proposal = {**self.proposal, "rules": [rule]}
        preview = self.cli("--proposal", "-", stdin=json.dumps(proposal))
        check, = preview["verification"]["rules"]
        self.assertEqual((check["status"], check["evidence"]), ("insufficient_evidence", []))
        self.assertEqual(check["unchecked_citations"], ["S1:2"])
        tip = check["citation_suggestion"]
        self.assertEqual(tip["missing_citations"], ["S1:4", "S1:5"])
        self.assertEqual((tip["status_if_cited"], tip["reason"]), ("contradicted", "value_mismatch"))
        self.assertEqual(tip["trust_level"], "inferred")
        self.assertIn("Suggested citations", preview["markdown"])
        self.assertNotIn("private message", json.dumps(preview))
        self.assertNotIn(CODE + ":4", preview["markdown"])
        blind = bootstrap_verify(self.root, self.group, proposal)
        self.assertEqual(blind["rules"][0]["citations"], ["S1:2"])
        self.assertNotIn("citation_suggestion", json.dumps(blind))
        review = {"snapshot": blind["snapshot"], "findings": [
            {"rule": 1, "verdict": "contradicted", "citations": ["S1:4"], "explanation": "Check guard."}]}
        with self.assertRaisesRegex(ValueError, "only citations"):
            bootstrap_verify(self.root, self.group, proposal, review=review)
        rule["citations"].extend(tip["missing_citations"])
        corrected = self.preview(rules=[rule])["verification"]["rules"][0]
        self.assertEqual(corrected["status"], "contradicted")
        self.assertNotIn("citation_suggestion", corrected)
        self.put(CODE, SERVICE.replace("= 40", "= 41"))
        self.index()
        with self.assertRaisesRegex(ValueError, "snapshot"):
            self.preview(rules=[rule])

    def test_suggestion_can_support_a_rule_without_changing_the_verdict(self):
        result = self.preview(language="pt-BR", rules=[
            {"text": "Rejeitar size acima de 40.", "citations": ["S1:4", "S1:5"]}])
        rule, = result["verification"]["rules"]
        self.assertEqual(rule["status"], "insufficient_evidence")
        self.assertEqual(rule["citation_suggestion"]["missing_citations"], ["S1:2"])
        self.assertEqual(rule["citation_suggestion"]["status_if_cited"], "supported")
        self.assertIn("Citações sugeridas", result["markdown"])

    def test_suggestions_ignore_ambiguous_unrelated_and_incomplete_evidence(self):
        definition = "static final int MAX_SIZE = 40;"
        guard = "if (size > MAX_SIZE) throw new BatchException();"
        for lines, refs, kind in (
            ([definition, guard, guard], ["S1:1"], "code"),
            ([definition, definition, guard], ["S1:1"], "code"),
            ([definition, guard.replace("size", "total")], ["S1:1"], "code"),
            ([definition, guard.replace("MAX_SIZE", "40")], ["S1:1"], "code"),
            ([definition, "if (size > MAX_SIZE) return;"], ["S1:1"], "code"),
            ([definition, guard, "return 42;"], ["S1:3"], "code"),
            ([definition, guard], ["S1:1"], "test"),
            ([definition, guard], ["S1:1"] + [f"S2:{i}" for i in range(1, 10)], "code"),
        ):
            with self.subTest(lines=lines, refs=refs):
                rules = [{"text": "Reject size above 41.", "citations": refs}]
                check, = verify_rules(rules, {"path": CODE, "kind": kind}, lines)["rules"]
                self.assertEqual(check["status"], "insufficient_evidence")
                self.assertNotIn("citation_suggestion", check)

    def test_declaration_alone_cannot_verify_behavior(self):
        result = self.preview(rules=[
            {"text": text, "citations": ["S1:2"]} for text in
            ("MAX_SIZE = 40", "MAX_SIZE = 41", "Reject size above 40.", "MAX_ROWS = 40")
        ])
        self.assertEqual([item["status"] for item in result["verification"]["rules"]],
                         ["supported", "contradicted", "insufficient_evidence", "insufficient_evidence"])

    def test_multiline_limits_require_all_citations_and_a_complete_literal(self):
        for rhs, expected in (("40\n + 10", ["contradicted", "supported", "insufficient_evidence"]),
                              ("40\n * 2", ["contradicted", "contradicted", "insufficient_evidence"]),
                              ("40\n * count", ["insufficient_evidence"] * 3),
                              ("\n 050", ["supported", "contradicted", "insufficient_evidence"])):
            with self.subTest(rhs=rhs):
                self.put(CODE, SERVICE.replace("MAX_SIZE = 40", "MAX_SIZE = " + rhs))
                self.group = self.index()[CODE]
                template = self.cli()["proposal_template"]
                refs = ["S1:2", "S1:3", "S1:5", "S1:6"]
                proposal = {**template, "title": "Batch size", "rules": [
                    {"text": "Reject size above 40.", "citations": refs},
                    {"text": "Reject size above 50.", "citations": refs},
                    {"text": "Reject size above 40.", "citations": ["S1:2", "S1:5", "S1:6"]},
                ]}
                report = self.cli("--proposal", "-", stdin=json.dumps(proposal))["verification"]
                self.assertEqual([rule["status"] for rule in report["rules"]], expected)
                self.assertEqual(report["rules"][2]["reason"], "missing_definition")
                self.assertEqual(report["rules"][0]["evidence"], [] if "count" in rhs else refs)

    def test_annotation_requires_the_exact_field_annotation_and_constant(self):
        path = "api/src/main/java/BulkRequest.java"
        self.put(path, REQUEST)
        group = self.index()[path]
        proposal = {**bootstrap_draft(self.root, group)["proposal_template"], "title": "Items", "rules": [
            {"text": text, "citations": ["S1:2", "S1:4", "S1:5"]} for text in (
                "items @Size(max=80)", "items @Size(max=81)", "items @Size(min=80)", "other @Size(max=80)")
        ]}
        preview = bootstrap_draft(self.root, group, proposal=proposal)
        self.assertEqual([item["status"] for item in preview["verification"]["rules"]],
                         ["supported", "contradicted", "insufficient_evidence", "insufficient_evidence"])
        proposal["rules"] = [{"text": "items @NotEmpty", "citations": ["S1:3", "S1:5"]}]
        check = bootstrap_draft(self.root, group, proposal=proposal)["verification"]["rules"][0]
        self.assertEqual(check["status"], "supported")

    def test_independent_review_is_blind_bound_to_rules_and_never_promotes(self):
        proposal = {**self.proposal, "rules": [
            {"text": "Reject size above 45.", "citations": ["S1:2", "S1:4", "S1:5", "S2:7"]},
            {"text": "MAX_SIZE = 40", "citations": ["S1:2"]},
        ]}
        self.put("proposal.json", json.dumps(proposal))
        args = ("--proposal", str(self.root / "proposal.json"), "--verify")
        brief = self.cli(*args)
        self.assertEqual(brief, bootstrap_verify(self.root, self.group, proposal))
        for hidden in ("verification", "observations", "private message", "Maximum batch size", "Try 40 and 41"):
            self.assertNotIn(hidden, json.dumps(brief))
        first = {"rule": 1, "verdict": "supported", "citations": ["S1:4"], "explanation": "Looks correct."}
        second = {**first, "rule": 2, "citations": ["S1:2"]}
        review = {"snapshot": brief["snapshot"], "findings": [second, first]}
        result = self.cli(*args, "--review", "-", stdin=json.dumps(review))
        self.assertTrue(result["requires_human_review"])
        self.assertEqual(result["trust_level"], "draft")
        self.assertEqual(result["verification"]["status"], "contradicted")
        self.assertEqual(result["verification"]["rules"][0]["unchecked_citations"], ["S2:7"])
        self.assertEqual([f["disagreement"] for f in result["reviewer_findings"]], [True, False])
        self.assertFalse(self.folder.exists())
        proposal["rules"][0]["text"] = "Reject size above 40."
        with self.assertRaisesRegex(ValueError, "snapshot"):
            bootstrap_verify(self.root, self.group, proposal, review=review)
        for invalid in ([first], [first, first], [first, {**second, "citations": ["S1:4"]}],
                        [{**first, "citations": ["S2:7"]}, second], [first, {**second, "verdict": "confirmed"}],
                        [{**first, "rule": True}, second], [first, {**second, "status": "passed"}]):
            with self.subTest(invalid=invalid):
                self.cli(*args, "--review", "-", stdin=json.dumps({**review, "findings": invalid}), code=1)
        self.cli(*args, "--save", code=1)
        self.cli("--proposal", "-", "--verify", "--review", "-", code=1)
        self.assertFalse(self.folder.exists())

    def test_markdown_has_draft_authority_evidence_and_no_automatic_promotion(self):
        preview = self.preview()
        self.assertEqual(self.cli("--proposal", "-", stdin=json.dumps(self.proposal)), preview)
        self.assertFalse(self.folder.exists())
        self.assertFalse(preview["tests_executed"])
        md = preview["markdown"]
        meta, body = parse_front_matter(md)
        self.assertEqual(meta["id"], preview["id"])
        self.assertEqual(infer_trust("contract", meta["status"]), ("contract", "draft"))
        self.assertEqual(meta["owner"], {"team": "TODO", "service": "TODO"})
        self.assertEqual(meta["related_anchors"], ["BatchService"])
        for text in (CODE + ":4", CODE + ":5", TEST + ":7", self.group,
                     "## Proposed rules", "Does this limit apply", "Try 40 and 41"):
            self.assertIn(text, body)
        self.assertNotIn("private message", md)
        self.assertFalse((self.root / "docs").exists())

    def test_unknown_group_repo_and_untrusted_cached_report(self):
        self.put(".contractmesh/generated/bootstrap-suggestions/suggestions.json", '{"contracts": []}')
        self.assertEqual(self.cli(), self.context)
        for key in ("../bad", "GROUP-0000000000000000"):
            with self.assertRaises(ValueError):
                bootstrap_draft(self.root, key)
        with self.assertRaises(ValueError):
            bootstrap_draft(self.root, self.group, repo="other")

    def test_rejects_unsupported_claims_and_hostile_fields(self):
        for fields in ({"status": "confirmed"}, {"owner": {}}, {"trust_level": "confirmed"},
                       {"id": "../escape"}, {"markdown": "override"}, {"rules": []},
                       {"rules": [{"text": "missing citations"}]}, {"title": "claim\nstatus: confirmed"},
                       {"language": []}, {"questions": "none"}, {"test_plan": [""]}, {"title": " "}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.preview(**fields)
        safe = self.preview(questions=["<script> [example](target)"])
        self.assertNotIn("<script>", safe["markdown"])
        self.assertNotIn("[example](target)", safe["markdown"])

    def test_requires_primary_source_on_every_rule_and_real_lines(self):
        result = self.preview(rules=self.proposal["rules"] + [{"text": "Boundary", "citations": ["S1:4"]}])
        self.assertEqual(result["rules_without_test_citations"], [2])
        self.assertIn("No test cited for this rule", result["markdown"])
        for citations in ([], ["S2:7"], ["S1:4", "S3:1"], ["S1:0"], ["S1:10"], ["S1:11"],
                          ["S1:9999"], ["S1:8"], ["../../secret:1"], [None], ["S1:4\n"]):
            with self.subTest(citations=citations), self.assertRaises(ValueError):
                self.preview(rules=self.proposal["rules"] + [{"text": "Another rule", "citations": citations}])

    def test_stale_after_reindex_or_policy_change(self):
        self.put(CODE, SERVICE + "// same candidate, changed file\n")
        with self.assertRaises(ValueError):
            self.preview()
        self.assertEqual(self.index()[CODE], self.group)
        with self.assertRaisesRegex(ValueError, "snapshot"):
            self.preview()
        self.put(".contractmeshignore", "BatchService.java\n")
        with self.assertRaises(ValueError):
            self.preview()

    def test_changed_untagged_dto_invalidates_draft(self):
        path = "api/src/main/java/BulkRequest.java"
        self.put(path, REQUEST)
        group = self.index()[path]
        context = bootstrap_draft(self.root, group)
        proposal = {**self.proposal, "snapshot": context["proposal_template"]["snapshot"],
                    "rules": [{"text": "Items are required", "citations": ["S1:3"]}]}
        self.assertNotIn("related_anchors:", bootstrap_draft(self.root, group, proposal=proposal)["markdown"])
        self.put(path, REQUEST + "// changed\n")
        with self.assertRaisesRegex(ValueError, "snapshot"):
            bootstrap_draft(self.root, group, proposal=proposal)

    def test_test_only_group_discloses_evidence_limit(self):
        (self.root / CODE).unlink()
        group = self.index()[TEST]
        context = bootstrap_draft(self.root, group)
        proposal = {**self.proposal, "language": "pt-BR", "snapshot": context["proposal_template"]["snapshot"],
                    "rules": [{"text": "Espera recusa", "citations": ["S1:7"]}]}
        result = bootstrap_draft(self.root, group, proposal=proposal)
        self.assertIn("Apenas expectativas de testes", result["markdown"])
        self.assertEqual(result["verification"]["rules"][0]["reason"], "test_only")
        self.assertNotIn("related_anchors:", result["markdown"])

    def test_save_is_explicit_and_never_overwrites_or_indexes_output(self):
        self.put("proposal.json", json.dumps(self.proposal))
        args = ("--proposal", str(self.root / "proposal.json"), "--save")
        result = self.cli(*args)
        target = self.root / result["saved_to"]
        self.assertEqual(target.parent, self.folder)
        self.assertEqual(target.read_text(), self.preview()["markdown"])
        target.write_text("manual review", encoding="utf-8")
        self.assertIn("already exists", self.cli(*args, code=1))
        self.assertEqual(target.read_text(), "manual review")
        self.index()
        manifest, _ = load_index(self.root)
        self.assertFalse(any(d["kind"] == "contract" for d in manifest["documents"]))
        self.assertFalse((self.root / "docs").exists())

    def test_symlinked_destination_and_malformed_cli_input(self):
        self.folder.parent.mkdir(parents=True, exist_ok=True)
        self.folder.symlink_to(self.root / "other", target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink"):
            save_draft(self.root, self.preview())
        for args, data in [(("--save",), ""), (("--proposal", "-", "--dry-run", "--save"), "{}"),
                           (("--proposal", "-"), "invalid"), (("--proposal", "-"), "null"),
                           (("--agent",), ""), (("--proposal", "-"), "a" * 65537)]:
            self.assertTrue(self.cli(*args, stdin=data, code=1))
        self.assertFalse(list((self.root / "other").glob("*.md")))

    @unittest.skipUnless(find_spec("mcp"), "optional MCP dependency")
    def test_mcp_cli_parity_and_never_writes(self):
        from contractmesh.mcp import server
        with patch.object(server, "_workspace", return_value=self.root):
            self.assertEqual(json.loads(server.bootstrap_draft(self.group)), self.context)
            self.assertEqual(json.loads(server.bootstrap_verify(self.group, self.proposal)),
                             bootstrap_verify(self.root, self.group, self.proposal))
            self.assertEqual(json.loads(server.bootstrap_verify(self.group, self.proposal, review={}))["error"],
                             "invalid_draft_review")
            self.assertEqual(json.loads(server.bootstrap_draft(self.group, proposal=self.proposal)), self.preview())
            self.assertEqual(json.loads(server.bootstrap_draft(self.group, proposal={}))["error"], "invalid_draft")
            self.assertFalse(self.folder.exists())
