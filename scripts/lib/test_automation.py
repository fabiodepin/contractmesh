"""End-to-end tests for opt-in workspace automation."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from contractmesh.cli.automation import BEGIN, END, HOOK_NAMES
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import _run_build
from contractmesh.paths import templates_dir


class AutomationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="contractmesh automation ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        shutil.copytree(templates_dir() / "basic", self.root, dirs_exist_ok=True)
        self.state = self.root / ".contractmesh/cache/sync.sha256"
        self.manifest = self.root / ".contractmesh/index/search-index.manifest.json"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

    def command(self, *args, success=True):
        result = subprocess.run(args, cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def cli(self, *args, **kwargs):
        return self.command(sys.executable, "-c", "from contractmesh.cli import main; raise SystemExit(main())", "--workspace", ".", *args, **kwargs)

    def test_refresh_and_reuse(self):
        self.assertEqual(self.cli("sync", "--quiet").stdout, "")
        self.assertIn("up to date", self.cli("sync").stdout)
        for name in ("src/.env", "unrelated.md"):
            (self.root / name).write_text("ignored")
        self.assertFalse(sync_index(self.root))
        new = self.root / "docs/untracked.md"
        new.write_text("new")
        self.assertTrue(sync_index(self.root, quiet=True))
        new.write_text("new behavior")
        self.assertTrue(sync_index(self.root, quiet=True))
        new.unlink()
        self.assertTrue(sync_index(self.root, quiet=True))
        (self.root / ".contractmeshignore").write_text("src/**\n")
        self.assertTrue(sync_index(self.root, quiet=True))
        self.assertFalse(sync_index(self.root))
        self.assertIn("rebuilt", self.cli("sync", "--force").stdout)

    def test_repo_scoped_include_under_shared_parent(self):
        shutil.copytree(templates_dir() / "monorepo", self.root, dirs_exist_ok=True)
        for repo in ("services/billing-api", "services/inventory-api", "apps/admin-web"):
            (self.root / repo / "src").mkdir(parents=True, exist_ok=True)
        sync_index(self.root, quiet=True)
        (self.root / "services/unrelated.py").touch()
        self.assertFalse(sync_index(self.root))
        (self.root / "services/billing-api/src/new.py").touch()
        self.assertTrue(sync_index(self.root, quiet=True))

    def test_concurrent_sync_builds_once(self):
        args = [sys.executable, "-c", "from contractmesh.cli import main; raise SystemExit(main())",
                "--workspace", ".", "sync"]
        processes = [subprocess.Popen(args, cwd=self.root, env=self.env, text=True,
                                      stdout=subprocess.PIPE) for _ in range(2)]
        outputs = [p.communicate(timeout=30)[0] for p in processes]
        self.assertEqual([p.returncode for p in processes], [0, 0])
        self.assertEqual(sum("index rebuilt" in output for output in outputs), 1)
        self.assertEqual(sum("index up to date" in output for output in outputs), 1)

    def test_cache_recovery(self):
        sync_index(self.root, quiet=True)
        old = time.time() - 90000
        os.utime(self.manifest, (old, old))
        self.assertTrue(sync_index(self.root, quiet=True))
        next(p for p in (self.manifest.parent / "chunks").rglob("*") if p.is_file()).unlink()
        self.assertTrue(sync_index(self.root, quiet=True))
        self.manifest.write_text("{")
        self.assertTrue(sync_index(self.root, quiet=True))
        (self.root / "contractmesh.yml").write_text("name: invalid\n")
        self.cli("sync", success=False)
        self.assertTrue(self.manifest.is_file())

    def test_changed_mid_build(self):
        def change(*args, **kwargs):
            _run_build(*args, **kwargs)
            (self.root / "docs/new.md").touch()
        with patch("contractmesh.engine.workspace_search._run_build", side_effect=change):
            with self.assertRaisesRegex(ValueError, "changed during indexing"):
                sync_index(self.root, quiet=True)
        self.assertFalse(self.state.exists())
        self.assertTrue(sync_index(self.root, quiet=True))

    def test_agents_preserves_existing_content(self):
        path = self.root / "AGENTS.md"
        self.cli("agents", "init")
        self.assertIn("completion_check", path.read_text())
        self.assertIn("bootstrap_review", path.read_text())
        self.assertIn("bootstrap_draft", path.read_text())
        self.assertIn("review_pull_request", path.read_text())
        self.assertIn("assessments", path.read_text())
        self.assertIn("direct_suggestions", path.read_text())
        path.write_bytes(b"My instructions\r\n")
        self.cli("agents", "init")
        first = path.read_bytes()
        self.assertTrue(first.startswith(b"My instructions\r\n"))
        self.cli("agents", "init")
        self.assertEqual(path.read_bytes(), first)
        path.write_text(f"before\n{BEGIN}\nold\n{END}\nafter")
        self.cli("agents", "init")
        self.assertTrue(path.read_text().endswith(f"{END}\nafter"))
        self.assertNotIn("\nold\n", path.read_text())
        for bad in (BEGIN, END, BEGIN + BEGIN + END, END + BEGIN):
            path.write_text(bad)
            self.cli("agents", "init", success=False)
            self.assertEqual(path.read_text(), bad)

    def test_hooks_conflicts(self):
        self.command("git", "init", "-q")
        path = self.root / ".git/hooks/post-rewrite"
        path.parent.mkdir(exist_ok=True)
        path.write_text("custom")
        self.cli("hooks", "install", success=False)
        self.assertFalse((path.parent / "post-commit").exists())
        self.cli("hooks", "uninstall", success=False)
        self.assertEqual(path.read_text(), "custom")
        self.command("git", "config", "core.hooksPath", ".hooks")
        self.cli("hooks", "install", success=False)
        self.assertFalse((self.root / ".hooks").exists())

    def test_git_events(self):
        self.command("git", "init", "-q", "-b", "main")
        self.command("git", "config", "user.name", "Automation Test")
        self.command("git", "config", "user.email", "test@example.invalid")
        self.cli("hooks", "install")
        self.cli("hooks", "install")
        self.assertEqual(self.cli("hooks", "status").stdout.count(": active"), len(HOOK_NAMES))
        initial = self.state.read_bytes()
        self.command("git", "add", "contractmesh.yml", "src", "docs")
        self.command("git", "commit", "-qm", "base")
        self.command("git", "checkout", "-qb", "feature")
        doc = self.root / "docs/change.md"
        doc.write_text("new")
        self.command("git", "add", "docs")
        self.command("git", "commit", "-qm", "change")
        self.assertNotEqual(self.state.read_bytes(), initial)
        self.assertFalse(sync_index(self.root))
        self.command("git", "checkout", "-q", "main")
        self.assertFalse(sync_index(self.root))
        self.command("git", "merge", "-q", "--ff-only", "feature")
        self.assertFalse(sync_index(self.root))
        (self.root / "contractmesh.yml").write_text("invalid")
        result = self.command("git", "commit", "--allow-empty", "-qm", "warn")
        self.assertIn("sync failed", result.stderr)
        self.cli("hooks", "uninstall")
        self.assertEqual(self.cli("hooks", "status").stdout.count(": missing"), len(HOOK_NAMES))
