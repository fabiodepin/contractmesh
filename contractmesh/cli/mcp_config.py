"""Copyable stdio settings for the current CLI installation and workspace."""
from __future__ import annotations

import json
import os
import sys
import sysconfig
from pathlib import Path

CLIENTS = ("cursor", "claude-code", "claude-desktop", "codex")


def cli_executable() -> Path:
    """Keep the invoked pipx/venv launcher even when another version is on PATH."""
    launcher = Path(sys.argv[0])
    if launcher.name.lower() not in ("contractmesh", "contractmesh.exe"):
        # Direct Python module invocation. Look in this interpreter's scripts directory.
        name = "contractmesh.exe" if os.name == "nt" else "contractmesh"
        launcher = Path(sysconfig.get_path("scripts")) / name
    if not launcher.is_file() or not os.access(launcher, os.X_OK):
        raise FileNotFoundError(
            "Cannot locate the ContractMesh CLI. Install it with pipx install 'contractmesh[mcp]'."
        )
    return launcher.absolute()


def render_config(client: str, executable: Path, workspace: Path) -> str:
    command = str(executable)
    args = ["--workspace", str(workspace), "mcp"]
    if client == "codex":
        # JSON strings and arrays here are valid TOML basic strings and arrays.
        # Keep non-BMP characters literal, as TOML rejects UTF-16 surrogate pairs.
        def encode(value: str | list[str]) -> str:
            return json.dumps(value, ensure_ascii=False).replace("\x7f", r"\u007f")

        return f"[mcp_servers.contractmesh]\ncommand = {encode(command)}\nargs = {encode(args)}"

    server = {"command": command, "args": args}
    if client == "claude-code":
        server["type"] = "stdio"
    return json.dumps({"mcpServers": {"contractmesh": server}}, indent=2, ensure_ascii=False)
