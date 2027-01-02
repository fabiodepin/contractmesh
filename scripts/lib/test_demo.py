"""Exercise the actual bundled example without a model, Git or an existing index."""
import os
from pathlib import Path
import tempfile
import unittest

from contractmesh.cli.demo import TASK, create_catalog
from contractmesh.cli.agent_hooks import handle_codex
from scripts.lib.test_cli import cli


class DemoTests(unittest.TestCase):
    def test_demo_outside_workspace_never_changes_callers_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "contractmesh.yml").write_text("invalid: [")
            result = cli("demo", cwd=project, env=dict(os.environ, CONTRACTMESH_WORKSPACE=tmp))
            self.assertEqual(result.returncode, 0, result.stderr)
            for phrase in (TASK, "ADR-CACHE-001", "Paused before", "Tenant B received tenant A",
                           "450/450", "two loads for three requests"):
                self.assertIn(phrase, result.stdout)
            self.assertEqual(list(project.iterdir()), [project / "contractmesh.yml"])
            self.assertEqual((project / "contractmesh.yml").read_text(), "invalid: [")

    def test_prompt_evidence_and_scope_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            create_catalog(root)
            for task, required in ((TASK, True), ("Improve catalog performance", True),
                                   ("Acelere as exportações repetidas do catálogo", True),
                                   ("Translate the catalog exports button", False),
                                   ("Fix styling of the catalog page", False),
                                   ("Ajuste a cor do botão de exportação do catálogo", False)):
                event = dict(cwd=str(root), session_id="demo", turn_id="test",
                             hook_event_name="UserPromptSubmit", prompt=task)
                context = handle_codex(root, event)["hookSpecificOutput"]["additionalContext"]
                self.assertEqual("Required APP-CATALOG-001#1" in context, required, task)
                if required:
                    self.assertIn("Accepted ADR ADR-CACHE-001", context)
