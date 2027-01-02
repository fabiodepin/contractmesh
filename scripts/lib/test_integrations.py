from pathlib import Path
import tempfile
import unittest

from scripts.lib.test_cli import cli
from contractmesh import __version__


class IntegrationTests(unittest.TestCase):
    def test_standalone_exports_preserve_existing_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            for kind, file in (("superpowers", "SKILL.md"), ("spec-kit", "extension.yml")):
                dest = Path(tmp) / kind
                result = cli("integrations", kind, str(dest), cwd=Path(tmp))
                self.assertEqual(result.returncode, 0, result.stderr)
                text = (dest / file).read_text()
                if kind == "spec-kit":
                    self.assertIn('version: "' + __version__ + '"', text)
                    self.assertIn("before_plan:", text)
                    self.assertTrue((dest / "commands/decisions.md").is_file())
                else:
                    self.assertIn("name: contractmesh-decisions", text)
                (dest / file).write_text("user content")
                self.assertNotEqual(cli("integrations", kind, str(dest)).returncode, 0)
                self.assertEqual((dest / file).read_text(), "user content")
