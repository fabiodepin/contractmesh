"""Quantitative checks use only proposed outcomes and reviewed constraints."""
from __future__ import annotations

import unittest

from contractmesh.engine.spec_conflicts import check_conflicts, is_authority
from contractmesh.engine.spec_extraction import extract


def compare(proposal, constraint, artifact="spec"):
    file = {"path": "feature.md", "change_spec": extract({"artifact": artifact}, proposal)}
    doc = {"id": "doc", "path": "rule.md", "kind": "contract", "trust_level": "confirmed"}
    return check_conflicts([file], [doc], {"rule.md": constraint}, [])


class ConflictTests(unittest.TestCase):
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
