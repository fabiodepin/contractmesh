"""Client settings are copyable, workspace-specific and independent of the caller's cwd."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from contractmesh.cli.main import main
from contractmesh.cli.mcp_config import cli_executable, render_config


class McpConfigTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.ws = self.root / "équipe 🚀"
        self.ws.mkdir()
        (self.ws / "contractmesh.yml").write_text("name: example\n", encoding="utf-8")
        self.cli = self.root / "my tools" / "contractmesh"
        self.cli.parent.mkdir()
        self.cli.touch(mode=0o755)
        for ctx in (patch.object(sys, "argv", [str(self.cli)]),
                    patch.dict(os.environ, CONTRACTMESH_WORKSPACE="", WORKSPACE_ROOT="")):
            ctx.start()
            self.addCleanup(ctx.stop)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = main(list(args))
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_json_clients_keep_paths_as_separate_arguments_and_preserve_files(self):
        old = self.ws / ".cursor/mcp.json"
        old.parent.mkdir()
        old.write_text('{"mcpServers":{"other":{}}}', encoding="utf-8")
        before = {p: p.read_bytes() for p in self.ws.rglob("*") if p.is_file()}
        os.environ["CONTRACTMESH_WORKSPACE"] = str(self.root)
        for client in ("cursor", "claude-code", "claude-desktop"):
            with self.subTest(client=client):
                code, out, err = self.run_cli("--workspace", str(self.ws), "mcp", "config", "--client", client)
                self.assertEqual((code, err), (0, ""))
                server = {"command": str(self.cli), "args": ["--workspace", str(self.ws), "mcp"]}
                if client == "claude-code":
                    server["type"] = "stdio"
                self.assertEqual(json.loads(out), {"mcpServers": {"contractmesh": server}})
        self.assertEqual(before, {p: p.read_bytes() for p in self.ws.rglob("*") if p.is_file()})
        self.assertFalse((self.ws / ".contractmesh").exists())

    def test_codex_toml_from_a_nested_directory(self):
        sub = self.ws / "src"
        sub.mkdir()
        with patch.object(Path, "cwd", return_value=sub):
            code, out, err = self.run_cli("mcp", "config", "--client", "codex")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("[mcp_servers.contractmesh]\n"))
        if sys.version_info >= (3, 11):
            import tomllib

            entry = tomllib.loads(out)["mcp_servers"]["contractmesh"]
            self.assertEqual(entry["command"], str(self.cli))
            self.assertEqual(entry["args"], ["--workspace", str(self.ws), "mcp"])

    @unittest.skipUnless(sys.version_info >= (3, 11), "tomllib requires Python 3.11")
    def test_codex_escapes_paths_without_shell_quoting(self):
        import tomllib

        path = Path('C:\\demo "a"\t🚀\x7f')
        server = tomllib.loads(render_config("codex", self.cli, path))["mcp_servers"]["contractmesh"]
        self.assertEqual(server["args"][1], str(path))

    def test_no_server_start_for_usage_errors_or_missing_workspace(self):
        with patch("contractmesh.cli.main.cmd_mcp") as start:
            for args in ((), ("--client", "other")):
                code, out, err = self.run_cli("mcp", "config", *args)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("--client", err)
            code, out, err = self.run_cli("--workspace", str(self.root), "mcp", "config", "--client", "cursor")
            self.assertEqual((code, out), (1, ""))
            self.assertIn("contractmesh init --here", err)
            start.assert_not_called()

    def test_plain_mcp_still_starts_server_and_help_needs_no_workspace(self):
        with patch("contractmesh.cli.main.cmd_mcp", return_value=0) as start:
            code, out, err = self.run_cli("mcp", "config", "--help")
            self.assertEqual((code, err), (0, ""))
            for name in ("cursor", "claude-desktop", "claude-code", "codex"):
                self.assertIn(name, out)
            start.assert_not_called()
            self.assertEqual(self.run_cli("--workspace", str(self.ws), "mcp"), (0, "", ""))
            start.assert_called_once()

    def test_module_invocation_uses_interpreter_install_or_fails_cleanly(self):
        with patch.object(sys, "argv", ["main.py"]), patch("sysconfig.get_path", return_value=str(self.cli.parent)):
            if os.name == "nt":
                self.cli = self.cli.rename(self.cli.with_suffix(".exe"))
            self.assertEqual(cli_executable(), self.cli)
            self.cli.unlink()
            code, out, err = self.run_cli("--workspace", str(self.ws), "mcp", "config", "--client", "cursor")
            self.assertEqual((code, out), (1, ""))
            self.assertIn("pipx install", err)
