#!/usr/bin/env bash
# Smoke test: workspace knowledge MCP library (no stdio MCP).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FIXTURE="${ROOT}/tests/fixtures/basic-workspace"
cd "$ROOT"
VENV="${ROOT}/scripts/.venv-mcp/bin/python"
if [[ ! -x "$VENV" ]]; then
  VENV=python3
fi
export CONTRACTMESH_WORKSPACE="$FIXTURE"
# The tests use package-relative imports and prepare the fixture index on demand.
"$VENV" -m unittest -v scripts.lib.test_fetch_hits scripts.lib.test_mcp_golden_queries
echo "[ok] MCP workspace-knowledge smoke passed"
