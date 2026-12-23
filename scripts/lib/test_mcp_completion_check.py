#!/usr/bin/env python3
"""MCP transport tests for completion_check (parity with engine, structured errors).

CONSTITUTION: engine_result == mcp_result must stay true for every fixture case.
If this test fails, the MCP has gained business semantics — fix the transport
layer, do not weaken the assertion. Run on every release (see release-checklist).
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from contractmesh.engine.index_policy import load_index_policy
from contractmesh.engine.obligations import (
    ObligationRegistry,
    completion_check,
    compute_completion_check,
    load_workspace_state,
)
from contractmesh.engine.obligations.registry_loader import load_obligation_registry
from contractmesh.paths import repo_root

FIXTURE = repo_root() / "tests" / "fixtures" / "obligations-workspace"


class TestMcpCompletionCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.workspace = FIXTURE
        cls.policy = load_index_policy(FIXTURE)
        cls.state = load_workspace_state(FIXTURE, policy=cls.policy)
        cls.registry = load_obligation_registry(FIXTURE)

    def _mcp(self, paths: list[str]) -> dict:
        return compute_completion_check(self.workspace, paths)

    def _engine(self, paths: list[str]) -> dict:
        from contractmesh.engine.obligations.paths import validate_paths_allowed

        normalized = validate_paths_allowed(paths, self.policy)
        result = completion_check(
            normalized,
            registry=self.registry,
            workspace=self.state,
            policy=self.policy,
        )
        return result.as_dict()

    def test_empty_input_passed(self) -> None:
        payload = self._mcp([])
        self.assertEqual(payload["status"], "passed")
        self.assertEqual(payload["obligations"], [])
        self.assertEqual(payload["applicable_obligations"], 0)
        self.assertEqual(payload["verification"], "no_applicable_obligations")
        self.assertEqual(payload["coverage"]["status"], "not_assessed")
        self.assertNotIn("error", payload)

    def test_engine_mcp_parity_passing_path(self) -> None:
        paths = ["src/pages/UserPage.tsx"]
        self.assertEqual(self._engine(paths), self._mcp(paths))

    def test_engine_mcp_parity_warning_path(self) -> None:
        paths = ["src/pages/OrphanPage.tsx"]
        self.assertEqual(self._engine(paths), self._mcp(paths))

    def test_engine_mcp_parity_non_applicable_path(self) -> None:
        paths = ["src/utils/Helper.ts"]
        self.assertEqual(self._engine(paths), self._mcp(paths))

    def test_coverage_is_separate_from_the_obligation_verdict(self):
        paths = ["src/utils/Helper.ts", "src/pages/UserPage.tsx"]
        result = self._mcp(paths)
        self.assertEqual(result, self._engine(paths))
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["coverage"]["status"], "partial")
        self.assertEqual(result["coverage"]["checked_paths"], 1)
        page, helper = result["coverage"]["paths"]
        self.assertEqual(page["checks"], ["obligation"])
        self.assertEqual(helper["checks"], [])
        self.assertEqual(helper["path"], paths[0])
        self.assertEqual(helper["gaps"], [{"reason": "no_applicable_check"}])

    def test_allowed_path_success_shape(self) -> None:
        payload = self._mcp(["src/pages/UserPage.tsx"])
        self.assertEqual(payload["status"], "passed")
        self.assertIn("can_mark_done", payload)
        self.assertIn("requires_ack", payload)
        self.assertIn("agent_policy", payload)

    def test_path_not_allowed_structured_error(self) -> None:
        payload = self._mcp(["secrets/credentials.env"])
        self.assertIn("error", payload)
        err = payload["error"]
        self.assertEqual(err["code"], "path_not_allowed")
        self.assertEqual(err["path"], "secrets/credentials.env")
        self.assertIn("IndexPolicy", err["message"])
        self.assertNotIn("traceback", json.dumps(payload).lower())

    def test_traversal_invalid_path(self) -> None:
        payload = self._mcp(["../outside.txt"])
        self.assertEqual(payload["error"]["code"], "invalid_path")

    def test_workspace_not_found(self) -> None:
        missing = FIXTURE / "__missing_workspace__"
        payload = compute_completion_check(missing, ["src/pages/UserPage.tsx"])
        self.assertEqual(payload["error"]["code"], "workspace_not_found")

    def test_registry_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            shutil.copytree(FIXTURE, ws, dirs_exist_ok=True)
            bad = ws / "docs" / "contracts" / "BROKEN.obligations.yml"
            bad.write_text("obligations:\n  - no_id_field\n", encoding="utf-8")
            payload = compute_completion_check(ws, ["src/pages/UserPage.tsx"])
            self.assertEqual(payload["error"]["code"], "registry_invalid")

    def test_mcp_json_round_trip_matches_engine(self) -> None:
        paths = ["src/pages/OrphanPage.tsx"]
        engine_json = json.dumps(self._engine(paths), sort_keys=True)
        mcp_json = json.dumps(self._mcp(paths), sort_keys=True)
        self.assertEqual(engine_json, mcp_json)


if __name__ == "__main__":
    unittest.main()
