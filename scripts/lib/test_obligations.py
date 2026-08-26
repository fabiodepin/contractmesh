#!/usr/bin/env python3
"""Tests for contract obligations engine (v0 thin slice)."""

from __future__ import annotations

import inspect
import json
import unittest
from pathlib import Path

from contractmesh.engine.index_policy import load_index_policy
from contractmesh.engine.obligations import (
    CompletionCheckError,
    ObligationRegistry,
    WorkspaceState,
    aggregate_completion_result,
    completion_check,
    evaluate_obligation,
    load_workspace_state,
    resolve_applicable_obligations,
    validate_paths_allowed,
)
from contractmesh.engine.obligations.models import COLLECTOR_TYPESCRIPT_IMPORT, Obligation, ReferenceCheck
from contractmesh.paths import repo_root

FIXTURE = repo_root() / "tests" / "fixtures" / "obligations-workspace"
SIDECAR = FIXTURE / "docs" / "contracts" / "FE-UI-SHELL-001.obligations.yml"


class TestObligationsEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.policy = load_index_policy(FIXTURE)
        cls.workspace = load_workspace_state(FIXTURE, policy=cls.policy)
        cls.registry = ObligationRegistry.from_sidecar(
            SIDECAR,
            contract_id="FE-UI-SHELL-001",
        )
        cls.v0_registry = ObligationRegistry.fe_ui_shell_v0()

    def test_empty_paths_returns_passed(self) -> None:
        result = completion_check([], registry=self.v0_registry, workspace=self.workspace)
        self.assertEqual(result.status, "passed")
        self.assertTrue(result.can_mark_done)
        self.assertFalse(result.requires_ack)
        self.assertEqual(result.obligations, ())
        self.assertEqual(result.applicable_obligations, 0)
        self.assertEqual(result.verification, "no_applicable_obligations")
        payload = result.as_dict()
        self.assertEqual(payload["verification"], "no_applicable_obligations")
        self.assertEqual(payload["applicable_obligations"], 0)

    def test_same_input_same_output(self) -> None:
        paths = ["src/pages/UserPage.tsx"]
        first = completion_check(paths, registry=self.v0_registry, workspace=self.workspace)
        second = completion_check(paths, registry=self.v0_registry, workspace=self.workspace)
        self.assertEqual(first.as_dict(), second.as_dict())

    def test_applicable_path_resolves_obligation(self) -> None:
        applicable = resolve_applicable_obligations(
            ["src/pages/UserPage.tsx"],
            self.v0_registry,
        )
        self.assertEqual(len(applicable), 1)
        obligation, matched = applicable[0]
        self.assertEqual(obligation.normalized_id(), "FE-UI-SHELL-001.use-shared-shell")
        self.assertEqual(matched, ("src/pages/UserPage.tsx",))

    def test_non_applicable_path_returns_no_obligations(self) -> None:
        applicable = resolve_applicable_obligations(
            ["src/utils/Helper.ts"],
            self.v0_registry,
        )
        self.assertEqual(applicable, [])
        result = completion_check(
            ["src/utils/Helper.ts"],
            registry=self.v0_registry,
            workspace=self.workspace,
        )
        self.assertEqual(result.status, "passed")
        self.assertEqual(result.obligations, ())
        self.assertEqual(result.applicable_obligations, 0)
        self.assertEqual(result.verification, "no_applicable_obligations")

    def test_reference_present_passes(self) -> None:
        result = completion_check(
            ["src/pages/UserPage.tsx"],
            registry=self.v0_registry,
            workspace=self.workspace,
        )
        self.assertEqual(result.status, "passed")
        self.assertFalse(result.requires_ack)
        self.assertEqual(result.applicable_obligations, 1)
        self.assertEqual(result.verification, "evaluated")
        evaluation = result.obligations[0]
        self.assertEqual(evaluation.status, "passed")
        self.assertTrue(evaluation.evidence)
        self.assertEqual(evaluation.evidence[0].type, "reference_found")

    def test_missing_reference_warns(self) -> None:
        result = completion_check(
            ["src/pages/OrphanPage.tsx"],
            registry=self.v0_registry,
            workspace=self.workspace,
        )
        self.assertEqual(result.status, "warning")
        self.assertTrue(result.can_mark_done)
        self.assertTrue(result.requires_ack)
        evaluation = result.obligations[0]
        self.assertEqual(evaluation.status, "failed")
        self.assertEqual(evaluation.evidence[0].type, "missing_reference")

    def test_unresolved_never_becomes_passed(self) -> None:
        human = Obligation(
            id="FE-UI-SHELL-001.human-check",
            revision=1,
            contract_id="FE-UI-SHELL-001",
            applies_when_paths=("src/pages/**",),
            check=ReferenceCheck(requires=("src/components/AppShell.tsx",)),
            severity="warn",
            evidence_mode="human",
        )
        registry = ObligationRegistry.from_obligations([human])
        result = completion_check(
            ["src/pages/UserPage.tsx"],
            registry=registry,
            workspace=self.workspace,
        )
        self.assertEqual(result.obligations[0].status, "unresolved")
        self.assertNotEqual(result.obligations[0].status, "passed")
        self.assertEqual(result.status, "warning")

    def test_evidence_carries_required_provenance_fields(self) -> None:
        result = completion_check(
            ["src/pages/OrphanPage.tsx"],
            registry=self.v0_registry,
            workspace=self.workspace,
        )
        evidence = result.obligations[0].evidence[0].as_dict()
        self.assertEqual(evidence["obligation_id"], "FE-UI-SHELL-001.use-shared-shell")
        self.assertEqual(evidence["revision"], 1)
        self.assertEqual(evidence["check_type"], "reference")
        self.assertEqual(evidence["path"], "src/pages/OrphanPage.tsx")
        self.assertEqual(evidence["collector"], COLLECTOR_TYPESCRIPT_IMPORT)
        self.assertEqual(evidence["trust_level"], "implementation")

    def test_caller_cannot_send_agent_policy(self) -> None:
        params = inspect.signature(completion_check).parameters
        self.assertNotIn("agent_policy", params)
        with self.assertRaises(TypeError):
            completion_check(
                ["src/pages/UserPage.tsx"],
                registry=self.v0_registry,
                workspace=self.workspace,
                agent_policy={"can_mark_done": True},  # type: ignore[call-arg]
            )

    def test_deterministic_ordering(self) -> None:
        registry = ObligationRegistry.from_obligations(
            [
                Obligation(
                    id="Z.last",
                    revision=1,
                    contract_id="FE-UI-SHELL-001",
                    applies_when_paths=("src/pages/**",),
                    check=ReferenceCheck(requires=("src/components/AppShell.tsx",)),
                ),
                Obligation(
                    id="A.first",
                    revision=1,
                    contract_id="FE-UI-SHELL-001",
                    applies_when_paths=("src/pages/**",),
                    check=ReferenceCheck(requires=("src/components/AppShell.tsx",)),
                ),
            ]
        )
        result = completion_check(
            ["src/pages/OrphanPage.tsx", "src/pages/UserPage.tsx"],
            registry=registry,
            workspace=self.workspace,
        )
        ids = [item.id for item in result.obligations]
        self.assertEqual(ids, sorted(ids))
        for evaluation in result.obligations:
            paths = [item.path for item in evaluation.evidence]
            self.assertEqual(paths, sorted(paths))

    def test_sidecar_registry_matches_v0_fixture(self) -> None:
        obligation = self.registry.obligations[0]
        self.assertEqual(obligation.normalized_id(), "FE-UI-SHELL-001.use-shared-shell")
        self.assertEqual(obligation.revision, 1)
        self.assertEqual(obligation.check.requires, ("src/components/AppShell.tsx",))

    def test_block_failed_aggregates_to_blocked(self) -> None:
        block_ob = Obligation(
            id="FE-UI-SHELL-001.must-block",
            revision=1,
            contract_id="FE-UI-SHELL-001",
            applies_when_paths=("src/pages/**",),
            check=ReferenceCheck(requires=("src/components/AppShell.tsx",)),
            severity="block",
            evidence_mode="structural",
        )
        evaluation = evaluate_obligation(
            block_ob,
            ("src/pages/OrphanPage.tsx",),
            self.workspace,
        )
        result = aggregate_completion_result([evaluation])
        self.assertEqual(result.status, "blocked")
        self.assertFalse(result.can_mark_done)

    def test_aggregate_all_passed(self) -> None:
        evaluation = evaluate_obligation(
            self.v0_registry.obligations[0],
            ("src/pages/UserPage.tsx",),
            self.workspace,
        )
        result = aggregate_completion_result([evaluation])
        self.assertEqual(result.status, "passed")
        self.assertTrue(result.can_mark_done)
        self.assertFalse(result.requires_ack)

    def test_json_snapshot_stable(self) -> None:
        result = completion_check(
            ["src/pages/OrphanPage.tsx"],
            registry=self.v0_registry,
            workspace=self.workspace,
        )
        payload = result.as_dict()
        serialized = json.dumps(payload, sort_keys=True)
        again = json.dumps(completion_check(
            ["src/pages/OrphanPage.tsx"],
            registry=self.v0_registry,
            workspace=self.workspace,
        ).as_dict(), sort_keys=True)
        self.assertEqual(serialized, again)

    def test_failed_takes_precedence_over_unresolved(self) -> None:
        block_ob = Obligation(
            id="FE-UI-SHELL-001.must-block",
            revision=1,
            contract_id="FE-UI-SHELL-001",
            applies_when_paths=("src/pages/**",),
            check=ReferenceCheck(requires=("src/components/AppShell.tsx",)),
            severity="block",
            evidence_mode="structural",
        )
        evaluation = evaluate_obligation(
            block_ob,
            ("src/pages/OrphanPage.tsx", "src/pages/__missing__.tsx"),
            self.workspace,
        )
        self.assertEqual(evaluation.status, "failed")
        types = {item.type for item in evaluation.evidence}
        self.assertIn("missing_reference", types)
        self.assertIn("unresolved", types)
        result = aggregate_completion_result([evaluation])
        self.assertEqual(result.status, "blocked")
        self.assertFalse(result.can_mark_done)

    def test_workspace_state_respects_index_policy(self) -> None:
        self.assertIn("src/pages/UserPage.tsx", self.workspace.files)
        self.assertNotIn("secrets/credentials.env", self.workspace.files)
        unrestricted = WorkspaceState.from_directory(FIXTURE)
        self.assertIn("secrets/credentials.env", unrestricted.files)

    def test_path_outside_policy_is_rejected(self) -> None:
        with self.assertRaises(CompletionCheckError) as ctx:
            completion_check(
                ["secrets/credentials.env"],
                registry=self.v0_registry,
                workspace=self.workspace,
                policy=self.policy,
            )
        self.assertEqual(ctx.exception.code, "path_not_allowed")
        self.assertEqual(ctx.exception.path, "secrets/credentials.env")

    def test_invalid_path_is_structured_error(self) -> None:
        with self.assertRaises(CompletionCheckError) as ctx:
            validate_paths_allowed(["../outside.txt"], self.policy)
        self.assertEqual(ctx.exception.code, "invalid_path")

    def test_policy_validation_before_evaluation(self) -> None:
        with self.assertRaises(CompletionCheckError):
            completion_check(
                ["secrets/credentials.env"],
                registry=self.v0_registry,
                workspace=self.workspace,
                policy=self.policy,
            )
        # Policy-only paths must fail before obligation evaluation runs.
        applicable = resolve_applicable_obligations(
            ["secrets/credentials.env"],
            self.v0_registry,
        )
        self.assertEqual(applicable, [])


if __name__ == "__main__":
    unittest.main()
