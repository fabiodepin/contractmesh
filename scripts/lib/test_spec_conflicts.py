"""Quantitative checks use only proposed outcomes and reviewed constraints."""
from __future__ import annotations

import unittest

from contractmesh.engine.pr_report import comparison_text
from contractmesh.engine.spec_conflicts import check_conflicts, is_authority
from contractmesh.engine.spec_extraction import extract


def compare(proposal, constraint, artifact="spec"):
    file = {"path": "feature.md", "change_spec": extract({"artifact": artifact}, proposal)}
    doc = {"id": "doc", "path": "rule.md", "kind": "contract", "trust_level": "confirmed"}
    return check_conflicts([file], [doc], {"rule.md": constraint}, [])


class ConflictTests(unittest.TestCase):
    def test_conditional_compares_only_the_response(self):
        for request, limit, count in (
            ("When clients send 5 items, return 13 items.", "Maximum 12 items.", 13),
            ("If clients send 500 items, the service shall return 12 items.", "Maximum 12 items.", 12),
            ("Quando pedirem 20 itens, retornar até 9 itens.", "Máximo 12 itens.", 9),
            ("Given a session, when clients send 90 items, then return 12 items.", "Maximum 12 items.", 12),
        ):
            with self.subTest(request=request):
                result = compare("FR-021: " + request, limit)
                self.assertEqual(result["conflict_check"]["comparisons"], 1)
                self.assertEqual([f["proposed"] for f in result["potential_conflicts"]],
                                 [count] if count > 12 else [])

    def test_conditional_inputs_and_unclear_outcomes_abstain(self):
        for text in (
            "When clients send 90 items", "When clients send 90 items, log the request",
            "When ready, do not return 90 items", "If ready, return 90 items?",
            "When ready, return 90 items or 10 items", "When ready, ask to return 90 items",
            "If ready, send 90 items to the parser and return 10 items",
        ):
            with self.subTest(text=text):
                result = compare("### Requirement 2: " + text, "Maximum 12 items.", "requirements")
                self.assertFalse(result["behavior_checked"])

    def test_delta_then_can_itself_start_with_a_condition(self):
        delta = ("## ADDED Requirements\n### Requirement: Response\n#### Scenario: Batch\n"
                 "- **THEN** when clients send 90 items, ")
        rule = "Maximum 12 items."
        safe = compare(delta + "return 10 items.", rule, "delta")
        self.assertEqual(safe["conflict_check"]["status"], "no_conflict_detected")
        self.assertFalse(compare(delta + "log the request.", rule, "delta")["behavior_checked"])

    def test_character_length_aliases_and_competing_limits(self):
        for text, limit in (
            ("Aceitar nomes de usuário com 6 caracteres.", "| `characters` | Minimum 8 |"),
            ("Accept display names with up to 6 characters.", "Mínimo 8 caracteres."),
        ):
            with self.subTest(text=text):
                proposal = "### Requirement 7: " + text
                result = compare(proposal, limit, "requirements")
                finding, = result["potential_conflicts"]
                self.assertEqual((finding["proposed"], finding["operator"], finding["limit"]), (6, "<", 8))
                self.assertEqual(finding["proposal"][0]["requirement_id"], "7")
                self.assertEqual(finding["evidence"][0]["text"], limit)
                for length in ("8", "9"):
                    ok = compare(proposal.replace("6", length), limit, "requirements")
                    self.assertEqual(ok["conflict_check"]["status"], "no_conflict_detected")
        ambiguous = compare("FR-001: Aceitar nomes com 6 caracteres.",
                            "Minimum 8 characters.\nMínimo 4 caracteres.")
        self.assertFalse(ambiguous["behavior_checked"])
        self.assertEqual(ambiguous["coverage"]["paths"][0]["gaps"][0]["reason"], "ambiguous_constraint")

    def test_dozen_conversion_keeps_each_original_citation(self):
        result = compare("FR-001: Return 3 dozen records.\nFR-002: Return 36 records.", "Maximum 35 records.")
        self.assertEqual(result["conflict_check"]["comparisons"], 1)
        conflict, = result["potential_conflicts"]
        self.assertEqual((conflict["proposed"], conflict["unit"]), (36, "records"))
        scaled, direct = conflict["proposal"]
        self.assertEqual(scaled["conversion"], {"count": 3, "multiplier": 12})
        self.assertIn("3 dozen", scaled["text"])
        self.assertNotIn("conversion", direct)
        for limit in (35, 36, 37):
            result = compare("FR-004: Retornar 3 dúzias de itens.", f"Máximo {limit} itens.")
            self.assertTrue(result["behavior_checked"])
            self.assertEqual(bool(result["potential_conflicts"]), limit < 36)

    def test_unrelated_units_and_unclear_scales_abstain(self):
        for request, limit in (
            ("Accept names with 4 bytes.", "Minimum 8 characters."),
            ("Accept orders with 5 items.", "Maximum 4 items."),
            ("Accept no names with 4 characters.", "Minimum 8 characters."),
            ("Não aceitar nomes com 4 caracteres.", "Minimum 8 characters."),
            ("Return 3 dozen.", "Maximum 2 dozen."),
            ("Return 3 dozen records or 2 dozen records.", "Maximum 35 records."),
            ("Return 3 dozen records.", "| records | Maximum 4 dozen |"),
            ("Return 3 dozen records.", "records must not exceed 4 dozen."),
            ("Return dozens of records.", "Maximum 35 records."),
            ("Return 3.5 dozen records.", "Maximum 35 records."),
            ("Return 100000000 dozen records.", "Maximum 35 records."),
            ("Return 3 dozen pages.", "Maximum 35 records."),
        ):
            with self.subTest(request=request):
                self.assertFalse(compare("FR-001: " + request, limit)["behavior_checked"])

    def test_multiple_claims_in_one_file_have_separate_coverage(self):
        result = compare("FR-001: Allow 60 items.\nFR-002: Accept 3 records.", "Maximum 80 items.")
        self.assertTrue(result["behavior_checked"])
        self.assertEqual(result["coverage"]["status"], "partial")
        path, = result["coverage"]["paths"]
        self.assertEqual(path["checks"], ["proposal"])
        self.assertEqual(path["gaps"], [{"reason": "no_matching_constraint", "unit": "records", "line": 2}])

        ambiguous = compare("FR-001: Allow 60 items.", "Maximum 80 items.\nMaximum 90 items.")
        self.assertEqual(ambiguous["coverage"]["status"], "not_assessed")
        row, = ambiguous["coverage"]["paths"]
        self.assertEqual(row["gaps"][0]["reason"], "ambiguous_constraint")

    def test_retention_uses_the_documented_scale_and_takes_only_the_outcome(self):
        contract = ("## Archiving\nRetention is measured in elapsed hours. One day equals 24 hours.\n"
                    "| `hours` | Minimum 96 |")
        request = "### Requirement 2: WHEN a file is saved, the system SHALL retain it for 3 days."
        result = compare(request, contract, "requirements")
        finding, = result["potential_conflicts"]
        self.assertEqual((finding["unit"], finding["proposed"], finding["limit"]), ("hours", 72, 96))
        self.assertEqual(comparison_text(finding), "3 × 24 = 72 < 96")
        claim, = finding["proposal"]
        self.assertEqual(claim["conversion"], {"count": 3, "unit": "days", "multiplier": 24})
        self.assertEqual([e["line"] for e in finding["evidence"]], [3, 2])
        for value in ("4 days", "5 days", "96 hours"):
            safe = compare(request.replace("3 days", value), contract, "requirements")
            self.assertEqual(safe["conflict_check"]["status"], "no_conflict_detected")
        pt = compare("FR-011: Reter registros por 2 dias.", "Um dia equivale a 24 horas.\nMáximo 36 horas.")
        self.assertEqual(comparison_text(pt["potential_conflicts"][0]), "2 × 24 = 48 > 36")

    def test_no_implicit_day_scale_or_mixed_decisions(self):
        claim = "FR-001: Retain records for 1 day."
        scale, limit = "One day equals 24 hours.", "Minimum 48 hours."
        for invalid in ("", "One day equals 8 hours.", "A business day equals 24 hours.",
                        "If archived, one day equals 24 hours.", "One day equals 24 hours except on weekends.",
                        "```\n" + scale + "\n```", "> " + scale, "## Examples\n" + scale + "\n## Policy",
                        "## Cache\n" + scale + "\n## Records", scale + "\nOne day equals 10 hours."):
            with self.subTest(invalid=invalid):
                result = compare(claim, invalid + "\n" + limit)
                self.assertFalse(result["behavior_checked"])
        docs = [{"id": path, "path": path, "kind": "contract", "trust_level": "confirmed"}
                for path in ("a.md", "b.md")]
        spec = {"path": "req", "change_spec": extract({"artifact": "spec"}, claim)}
        result = check_conflicts([spec], docs, {"a.md": scale, "b.md": limit}, [])
        self.assertFalse(result["behavior_checked"])
        refs = [{"doc_ids": ["b.md"], "locations": [{"path": "req"}]}]
        result = check_conflicts([spec], docs, {"a.md": scale + "\n" + limit, "b.md": limit}, refs)
        self.assertFalse(result["behavior_checked"])

    def test_conditional_or_approximate_durations_need_review(self):
        contract = "One day equals 24 hours.\nMinimum 96 hours."
        for text in ("Retain it for 2 business days.", "Retain it for 2 days úteis.",
                     "Retain it for 2 days or 5 days.", "Retain it for 2 days unless expired.",
                     "When clients retain it for 2 days, notify them.", "Do not retain it for 2 days.",
                     "Retain it for 1.5 days.", "Retain it for 999999999 days.", "Retain it for 2 days?",
                     "Retain it for 2 days and then 5 days.", "Retain it for up to 2 days."):
            with self.subTest(text=text):
                self.assertFalse(compare("FR-003: " + text, contract)["behavior_checked"])

    def test_completed_refund_changes_capacity_before_creation(self):
        rule = "Each box consumes 3 tokens."
        request = "FR-006: After refunding 2 tokens to a balance of 7 tokens, create 4 boxes."
        conflict, = compare(request, rule)["potential_conflicts"]
        self.assertEqual((conflict["proposed"], conflict["limit"]), (12, 9))
        self.assertEqual(conflict["proposal"][0]["balance"], {"initial": 7, "refund": 2})
        self.assertEqual(comparison_text(conflict), "4 × 3 = 12 > 9 (7 + 2)")
        for text in (request.replace("4 boxes", "3 boxes"),
                     "FR-006: Após reembolsar 2 tokens a um saldo de 7 tokens, criar 3 boxes."):
            self.assertEqual(compare(text, rule)["conflict_check"]["status"], "no_conflict_detected")

    def test_refunds_require_same_unit_order_and_unconditional_result(self):
        request = "After refunding 1 token to a balance of 2 tokens, create 3 boxes."
        for old, new in (("After", "Before"), ("After", "If"), ("1 token", "1 voucher"),
                         ("2 tokens", "2 credits"), ("3 boxes", "3 carts"), ("1 token", "1.5 tokens"),
                         ("1 token", "999999999 tokens"), ("create", "do not create"),
                         ("a balance", "the other user's balance"), ("3 boxes.", "3 boxes if approved."),
                         ("3 boxes.", "3 boxes or 2 boxes."), ("refunding", "possibly refunding")):
            text = request.replace(old, new)
            with self.subTest(text=text):
                self.assertFalse(compare("AC-001: " + text, "Each box consumes two tokens.")["behavior_checked"])

    def test_minimums_are_compared_in_the_right_direction(self):
        for statement, rule in (
            ("Accept 4 characters.", "Minimum 8 characters."),
            ("Aceitar 4 caracteres.", "Mínimo de 8 caracteres."),
            ("Allow 4 items.", "| `items` | Min. **8** and max. **50** |"),
            ("Accept 4 items.", "items >= 8"),
        ):
            with self.subTest(rule=rule):
                result = compare("FR-001: " + statement, rule)
                finding, = result["potential_conflicts"]
                self.assertEqual((finding["rule"], finding["operator"], finding["limit"]),
                                 ("lower_bound", "<", 8))
                self.assertFalse(compare("FR-001: " + statement.replace("4", "8"), rule)["potential_conflicts"])
        self.assertFalse(compare("FR-001: Reject 4 items.", "Minimum 8 items.")["behavior_checked"])

    def test_disjoint_ranges_conflict_but_touching_bounds_are_compatible(self):
        for proposal, rule, expected, boundary in (
            ("Return at least 120 items.", "Maximum 80 items.", "upper_bound", "120"),
            ("Aceitar até 4 caracteres.", "Mínimo de 80 caracteres.", "lower_bound", "4"),
        ):
            with self.subTest(proposal=proposal):
                result = compare("FR-001: " + proposal, rule)
                finding, = result["potential_conflicts"]
                self.assertEqual(finding["rule"], expected)
                touching = compare("FR-001: " + proposal.replace(boundary, "80"), rule)
                self.assertEqual(touching["conflict_check"]["status"], "no_conflict_detected")

    def test_table_bound_with_repeated_claim_and_equivalent_endpoints(self):
        result = compare("""- FR-012: Permit 120 items for browsing.
**Acceptance Scenarios**:
1. Given the app, when browseItems=true, then return up to 120 items.""",
                         """### Export
| `items` | Maximum 80 |
### Browse
| `items` | sim | Máx. **80** (`MAX_BROWSE_ITEMS`) |""")
        self.assertTrue(result["behavior_checked"])
        self.assertEqual(result["conflict_check"], {
            "status": "potential_conflict", "comparisons": 1, "advisory": True,
        })
        self.assertEqual(result["coverage"]["status"], "assessed")
        conflict, = result["potential_conflicts"]
        self.assertEqual((conflict["rule"], conflict["unit"]), ("upper_bound", "items"))
        self.assertEqual((conflict["proposed"], conflict["limit"]), (120, 80))
        self.assertEqual([s["line"] for s in conflict["proposal"]], [1, 3])
        self.assertEqual(conflict["proposal"][0]["requirement_id"], "FR-012")
        self.assertEqual([s["line"] for s in conflict["evidence"]], [4])

    def test_capacity_cost_and_available_quantity_are_distinct(self):
        result = compare("### Requirement 3: Create three workspaces when five credits remain.",
                         "Each workspace consumes two credits.", "requirements")
        conflict, = result["potential_conflicts"]
        self.assertEqual((conflict["rule"], conflict["unit"]), ("capacity", "credit"))
        self.assertEqual((conflict["count"], conflict["per_item"]), (3, 2))
        self.assertEqual((conflict["proposed"], conflict["limit"]), (6, 5))

    def test_concurrent_creations_and_exceptions(self):
        rule = "Creating a box with `plan` consumes one token except sandbox boxes."
        result = compare("FR-007: Allow both concurrent box creations to complete when one token remains.", rule)
        conflict, = result["potential_conflicts"]
        self.assertEqual((conflict["proposed"], conflict["limit"]), (2, 1))
        self.assertIn("except sandbox", conflict["evidence"][0]["text"])
        exempt = compare("FR-007: Create two sandbox boxes when one token remains.", rule)
        self.assertFalse(exempt["behavior_checked"])

    def test_delta_context_does_not_turn_inputs_into_claims(self):
        delta = """## MODIFIED Requirements
### Requirement: Allocation
#### Scenario: Competition
- **WHEN** two requests compete for one account token
- **THEN** both boxes are created
"""
        result = compare(delta, "Each box requires one token.", "delta")
        conflict, = result["potential_conflicts"]
        self.assertEqual(conflict["proposal"][0]["line"], 5)
        self.assertEqual(conflict["proposal"][0]["context"][0]["line"], 4)
        self.assertFalse(compare(delta.replace("MODIFIED", "REMOVED"),
                                 "Each box requires one token.", "delta")["behavior_checked"])

    def test_compatible_and_clamped_outcomes(self):
        for proposal, rule in (
            ("FR-001: Allow 80 items.", "At most 80 items."),
            ("FR-001: Retornar até 40 itens.", "Máximo de 80 itens."),
            ("FR-001: Create 2 boxes when 4 tokens remain.", "Each box consumes 2 tokens."),
            ("AC-001: WHEN clients send 120 items THEN return 80 items.", "items must not exceed 80."),
        ):
            with self.subTest(proposal=proposal):
                result = compare(proposal, rule)
                self.assertEqual(result["conflict_check"]["status"], "no_conflict_detected")
                self.assertTrue(result["behavior_checked"])
                self.assertFalse(result["potential_conflicts"])

    def test_unrelated_negated_and_ambiguous_requests_are_not_verdicts(self):
        for proposal, rule in (
            ("Never allow 120 items", "Maximum 80 items"),
            ("Do not allow 120 items", "Maximum 80 items"),
            ("Reject requests to return 120 items", "Maximum 80 items"),
            ("Allow 120 items", "Maximum 80 pages"),
            ("Allow 120 items", "Maximum 80 items\nMaximum 150 items"),
            ("When clients send 120 items", "Maximum 80 items"),
            ("Allow 120 items", "Default 80 items"),
            ("Allow 120 items", "## Examples\nMaximum 80 items"),
            ("Allow 120 items", "```\nMaximum 80 items\n```\n<!-- Maximum 40 items -->"),
            ("Allow 120 items", "---\ntitle: Maximum 80 items\n---"),
            ("Create two boxes when one token remains", "Each box consumes one credit"),
            ("Create two boxes when one token remains", "Each project consumes one token"),
        ):
            with self.subTest(proposal=proposal, rule=rule):
                result = compare("FR-001: " + proposal, rule)
                self.assertEqual(result["conflict_check"]["status"], "not_assessed")
                self.assertFalse(result["behavior_checked"])
                self.assertFalse(result["potential_conflicts"])

    def test_bugfix_observations_do_not_define_expected_behavior(self):
        result = compare("## Current Behavior\n1.1 Return 90 items.\n## Expected Behavior\n2.1 Return 50 items.",
                         "Maximum 60 items.", "bugfix")
        self.assertEqual(result["conflict_check"]["status"], "no_conflict_detected")

    def test_only_current_decisions_are_authoritative(self):
        for kind, trust, status in (
            ("contract", "draft", "draft"), ("adr", "accepted", "superseded"),
            ("contract", "confirmed", "retired"), ("code_anchor", "implementation", ""),
            ("known_gaps", "known_risk", ""), ("change_spec", "proposed", ""),
        ):
            self.assertFalse(is_authority({"kind": kind, "trust_level": trust, "status": status}))
