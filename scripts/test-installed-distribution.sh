#!/usr/bin/env bash
# Smoke-test a local release artifact without importing the source checkout.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
version="$(cat "$root/VERSION")"
case "${1:-}" in
  wheel) artifact="$root/dist/contractmesh-$version-py3-none-any.whl[mcp]" ;;
  sdist) artifact="$root/dist/contractmesh-$version.tar.gz" ;;
  *) echo "Expected wheel or sdist" >&2; exit 2 ;;
esac

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
unset PYTHONPATH CONTRACTMESH_WORKSPACE CONTRACTMESH_TOOL_ROOT
python -m venv "$tmp/venv"
export PATH="$tmp/venv/bin:$PATH"
cd "$tmp"
python -m pip install "$artifact"
python -m pip check
python -I - "$version" <<'PY'
from importlib.metadata import version
import sys
import contractmesh

expected = sys.argv[1]
reported = contractmesh.__version__
installed = version("contractmesh")
if expected != reported or expected != installed:
    sys.exit(f"Expected {expected}, module reports {reported}, metadata reports {installed}")
print(f"Testing {installed} from {contractmesh.__file__}")
PY

contractmesh --help > /dev/null
if [[ "$1" == wheel ]]; then
  contractmesh self check
fi
for template in basic monorepo; do
  (
    mkdir "$template"
    cd "$template"
    contractmesh init --here --template "$template" --with-examples
    cmp .contractmeshignore "$root/contractmesh/templates/$template/.contractmeshignore"
    contractmesh sync
    contractmesh check
    contractmesh doctor --symbols --pending
  )
done

# Launch the wheel's real console script over stdio with the optional MCP extra.
if [[ "$1" == wheel ]]; then
  python -I - <<'PY'
import asyncio
import json
import subprocess
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def smoke():
    cli = Path(sys.executable).with_name("contractmesh")
    workspace = Path("basic").resolve()
    clients = ("cursor", "claude-code", "claude-desktop")
    if sys.version_info >= (3, 11):
        import tomllib
        clients += ("codex",)
    entries = {}
    for client_name in clients:
        raw = subprocess.check_output(
            [str(cli), "--workspace", "basic", "mcp", "config", "--client", client_name], text=True
        )
        if client_name == "codex":
            entry = tomllib.loads(raw)["mcp_servers"]["contractmesh"]
        else:
            entry = json.loads(raw)["mcpServers"]["contractmesh"]
        if entry["command"] != str(cli) or entry["args"] != ["--workspace", str(workspace), "mcp"]:
            raise RuntimeError(f"Invalid {client_name} configuration")
        entries[client_name] = entry
    # Launch the generated Cursor entry from outside the indexed project.
    params = StdioServerParameters(**entries["cursor"])
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        result = await client.call_tool("preflight_change", {"symbol": "ExampleService.greet"})
        if result.isError:
            raise RuntimeError(result.content[0].text)
        if "APP-CONTRACT-001" not in json.loads(result.content[0].text)["card"]["text"]:
            raise RuntimeError("MCP preflight did not return the example contract")
        diagnostics = await client.call_tool("symbol_diagnostics", {})
        if diagnostics.isError or json.loads(diagnostics.content[0].text)["symbol_review"]["pending"]:
            raise RuntimeError("Unexpected symbol diagnostics for the basic template")


asyncio.run(asyncio.wait_for(smoke(), timeout=60))
print("Installed MCP server passed preflight and symbol diagnostics")
PY
fi
