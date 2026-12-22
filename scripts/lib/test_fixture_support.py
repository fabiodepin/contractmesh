#!/usr/bin/env python3
"""Shared helpers for tests against tests/fixtures/basic-workspace/."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from contractmesh.engine.workspace_search import _run_build, load_index
from contractmesh.paths import repo_root, templates_dir

ROOT = repo_root()
LIB = ROOT / "contractmesh" / "engine"
FIXTURE = ROOT / "tests" / "fixtures" / "basic-workspace"
MANIFEST = FIXTURE / ".contractmesh" / "index" / "search-index.manifest.json"


def ensure_basic_fixture_git(fixture: Path | None = None) -> None:
    """Create deterministic local Git history for Git-aware tests."""
    ws = fixture or FIXTURE

    if not shutil_which("git"):
        return

    git_dir = ws / ".git"

    if not git_dir.is_dir():
        subprocess.run(
            ["git", "init"],
            cwd=ws,
            check=True,
            capture_output=True,
            text=True,
        )

    # Do not depend on the developer or CI runner's global Git configuration.
    subprocess.run(
        ["git", "config", "user.email", "test@contractmesh.local"],
        cwd=ws,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "ContractMesh Test"],
        cwd=ws,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "config", "commit.gpgsign", "false"],
        cwd=ws,
        check=True,
        capture_output=True,
        text=True,
    )

    subprocess.run(
        ["git", "add", "-A"],
        cwd=ws,
        check=True,
        capture_output=True,
        text=True,
    )

    status = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=ws,
        check=True,
        capture_output=True,
        text=True,
    )

    if status.stdout.strip():
        subprocess.run(
            ["git", "commit", "-m", "fixture snapshot"],
            cwd=ws,
            check=True,
            capture_output=True,
            text=True,
        )

    count_result = subprocess.run(
        ["git", "rev-list", "--count", "HEAD"],
        cwd=ws,
        capture_output=True,
        text=True,
    )

    commit_count = (
        int(count_result.stdout.strip())
        if count_result.returncode == 0 and count_result.stdout.strip()
        else 0
    )

    if commit_count < 2:
        subprocess.run(
            [
                "git",
                "commit",
                "--allow-empty",
                "-m",
                "fixture second commit",
            ],
            cwd=ws,
            check=True,
            capture_output=True,
            text=True,
        )


def shutil_which(cmd: str) -> str | None:
    from shutil import which

    return which(cmd)


def ensure_basic_fixture_index() -> Path:
    if str(LIB) not in sys.path:
        sys.path.insert(0, str(LIB))

    ws = FIXTURE.resolve()
    os.environ["CONTRACTMESH_WORKSPACE"] = str(ws)

    ensure_basic_fixture_git(ws)

    if not MANIFEST.is_file():
        subprocess.run(
            [
                sys.executable,
                "-m",
                "contractmesh.engine.build_search_index",
                str(ws),
                "app=.",
            ],
            check=True,
            cwd=ROOT,
        )

    return ws


def fixture_manifest_path() -> Path:
    return MANIFEST


def build_feature_manifest() -> dict:
    """Exercise optional indexing without changing the shared basic fixture."""
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        shutil.copytree(templates_dir() / "basic", ws, dirs_exist_ok=True)
        config = ws / "contractmesh.yml"
        config.write_text(
            config.read_text(encoding="utf-8").replace(
                "index:\n", "index:\n  structural_graph: true\n  drift: true\n", 1
            ),
            encoding="utf-8",
        )
        (ws / "src" / "ExampleTicker.java").write_text(
            "import java.time.Clock;\npublic class ExampleTicker { private Clock clock; }\n",
            encoding="utf-8",
        )
        contract = ws / "docs" / "contracts" / "example-contract.md"
        contract.write_text(
            contract.read_text(encoding="utf-8").replace(
                "related_anchors:\n", "related_anchors:\n  - MissingService\n", 1
            ),
            encoding="utf-8",
        )
        _run_build(ws, quiet=True)
        manifest, _ = load_index(ws)
        return manifest
