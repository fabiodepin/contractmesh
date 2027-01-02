#!/usr/bin/env python3
"""Tests for contract obligations engine (v0 thin slice)."""

from __future__ import annotations

import inspect
import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from contractmesh.cli.main import main
from contractmesh.engine.index_policy import load_index_policy
from contractmesh.engine.obligations import (
    CompletionCheckError,
    ObligationRegistry,
    WorkspaceState,
    aggregate_completion_result,
    completion_check,
    compute_completion_check,
    evaluate_obligation,
    load_workspace_state,
    resolve_applicable_obligations,
    validate_paths_allowed,
)
from contractmesh.engine.obligations.models import COLLECTOR_TYPESCRIPT_IMPORT, Obligation, ReferenceCheck
from contractmesh.engine.preflight_change import preflight_change
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import load_index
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

    def test_only_real_static_references_count(self):
        page = "src/pages/UserPage.tsx"
        statement = 'import { AppShell } from "../components/AppShell";'
        for text, status in (
            ("/*\n" + statement + "\n*/", "failed"),
            ("const example = `\n" + statement + "\n`;", "failed"),
            ("const example = `${`\n" + statement + "\n`}`;", "failed"),
            ("const example = `\n" + statement, "unresolved"),
            ("/*\n" + statement, "unresolved"),
            ("const example = `${{name: '`'}.name}`;\n" + statement, "passed"),
            ("const example = `escaped \\`\n" + statement + "\n`;", "failed"),
            ("// " + statement, "failed"),
            ('/*\nexport * from "@/components/AppShell";\n*/', "failed"),
            ('const s = `\nimport "@/components/AppShell";\n`;', "failed"),
            ("/* example */ " + statement, "passed"),
            ('import { /* label */ AppShell } from "@/components/AppShell";', "passed"),
            ('import "../components/AppShell"; // setup', "passed"),
            ('import type { AppShell } from "@/components/AppShell";', "passed"),
            ('export { AppShell } from "@/components/AppShell";', "passed"),
        ):
            with self.subTest(text=text):
                state = WorkspaceState(files={**self.workspace.files, page: text})
                result = completion_check([page], registry=self.registry, workspace=state)
                self.assertEqual(result.obligations[0].status, status)

    def test_invalid_sidecars_fail_workspace_check_completion_and_preflight(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            shutil.copytree(FIXTURE, root, dirs_exist_ok=True)
            sidecar = root / SIDECAR.relative_to(FIXTURE)
            original = sidecar.read_text()
            sync_index(root, quiet=True)
            index = load_index(root)
            for field, before, after in (
                ("severity", "severity: warn", "severity: blok"),
                ("severity", "severity: warn", "severity: block\n    severity: warn"),
                ("evidence_mode", "structural", "structrual"),
                ("requires", "      requires:\n        - src/components/AppShell.tsx", ""),
                ("requires", "- src/components/AppShell.tsx", '- " "'),
                ("requires", "src/components/AppShell.tsx", "../outside.ts"),
                ("paths", "- src/pages/**", '- ""'),
                ("paths", "src/pages/**", "src/[z-a]/**"),
                ("type", "type: reference", "type: unknown"),
                ("check", "check:", "check: invalid"),
                ("revision", "revision: 1", "revision: 0"),
                ("id", "id: use-shared-shell", 'id: ""'),
            ):
                with self.subTest(field=field, after=after):
                    sidecar.write_text(original.replace(before, after))
                    out = io.StringIO()
                    with redirect_stdout(out):
                        self.assertEqual(main(["--workspace", str(root), "check"]), 1)
                    error = compute_completion_check(root, ["src/pages/UserPage.tsx"])["error"]
                    self.assertEqual(error["code"], "registry_invalid")
                    self.assertIn(SIDECAR.name, error["message"])
                    self.assertIn(field, error["message"])
                    self.assertIn(error["message"], out.getvalue())
                    _, pre_error = preflight_change(root, *index, paths=["src/pages/New.tsx"])
                    self.assertEqual(pre_error, error["message"])

    def test_registry_rejects_duplicate_ids_and_excluded_or_symlinked_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            shutil.copytree(FIXTURE, root, dirs_exist_ok=True)
            sidecar = root / SIDECAR.relative_to(FIXTURE)
            original = sidecar.read_text()
            sidecar.write_text(original + original.split("\n", 1)[1])
            error = compute_completion_check(root, [])["error"]
            self.assertIn("duplicate obligation id", error["message"])
            sidecar.write_text("obligations:\n  - id: never-read\n")
            ignored = root / ".contractmeshignore"
            ignored.write_text(sidecar.relative_to(root).as_posix() + "\n")
            self.assertIn("IndexPolicy", compute_completion_check(root, [])["error"]["message"])
            ignored.unlink()
            sidecar.unlink()
            sidecar.symlink_to(SIDECAR)
            self.assertIn("symlink", compute_completion_check(root, [])["error"]["message"])

    def test_preflight_matches_future_paths_without_claiming_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            shutil.copytree(FIXTURE, root, dirs_exist_ok=True)
            sidecar = root / SIDECAR.relative_to(FIXTURE)
            sidecar.write_text(sidecar.read_text().replace("severity: warn", "severity: block  # strict"))
            (sidecar.parent / "shell.md").write_text(
                "---\nid: FE-UI-SHELL-001\ntitle: Shared shell\nstatus: confirmed\n"
                "owner:\n  team: ui\n  service: app\n---\n# Shared shell\n")
            sync_index(root, quiet=True)
            index = load_index(root)
            page = "src/pages/Future.tsx"
            other = "src/components/Other.tsx"
            result, error = preflight_change(root, *index, paths=[other, page, page], task="Add a page")
            self.assertIsNone(error)
            rule, = result["details"]["obligations"]
            self.assertEqual(rule["matched_paths"], [page])
            self.assertEqual(rule["id"], "FE-UI-SHELL-001.use-shared-shell")
            self.assertEqual(rule["revision"], 1)
            self.assertEqual(rule["source"], SIDECAR.relative_to(FIXTURE).as_posix())
            self.assertEqual(rule["severity"], "block")
            self.assertEqual(rule["check"]["requires"], ["src/components/AppShell.tsx"])
            self.assertNotIn("status", rule)
            self.assertIn(rule["id"], result["card"]["text"])
            self.assertIn("src/components/AppShell.tsx", result["card"]["text"])
            self.assertTrue(any(c["external_id"] == rule["contract_id"] for c in result["details"]["contracts"]))
            for args in ({"task": "Add a page"}, {"paths": [other]}):
                unrelated, error = preflight_change(root, *index, **args)
                self.assertIsNone(error)
                self.assertFalse(unrelated["details"].get("obligations"))
            _, error = preflight_change(root, *index, paths=["private/secret.ts"])
            self.assertIn("not allowed", error)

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
