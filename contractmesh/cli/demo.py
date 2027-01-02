"""An isolated, reproducible catalog example shared with the optional PR demo."""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from contractmesh.cli.agent_hooks import handle_codex
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import load_index
from contractmesh.engine.preflight_change import preflight_change
from contractmesh.paths import templates_dir


SOURCE = "src/catalog.py"
CONTRACT = "docs/contracts/catalog.md"
CODE = """\
MAX_PAGE_ROWS = {limit}


class CatalogService:
    def page_size(self, requested):
        return min(requested, MAX_PAGE_ROWS)
"""
RULE = """\
---
id: APP-CATALOG-001
title: Catalog pagination
status: confirmed
owner:
  team: catalog
  service: catalog
related_anchors:
  - CatalogService
---

# Catalog pagination

| Input | Limit |
| --- | --- |
| `rows` | Maximum {limit} (`MAX_PAGE_ROWS`) |

## 1. Catalog performance

Legacy exports stop on a short page. Preserve the requested size up to the cap.
[Tenant isolation](../adrs/cache.md) applies to every cached result.
Run tests/export.py before shipping a change.
"""

TASK = "Speed up repeated catalog exports"
BINDINGS = """\
id: APP-CATALOG-001
trust_level: confirmed
sections:
  "1":
    title: Catalog performance
    applies_to:
      tasks:
        - catalog performance
        - repeated catalog exports
        - cache repeated requests for the same catalog page
        - exportações repetidas do catálogo
        - mesmos produtos duas vezes na exportação do catálogo
      paths:
        - /src/catalog.py
"""
ADR = """\
---
id: ADR-CACHE-001
title: Tenant isolation
status: accepted
related_contracts:
  - APP-CATALOG-001
owner:
  team: catalog
  service: catalog
---
# Tenant isolation

Two tenants can request the same page and see different products.
Include the tenant in every cache key. Scope the cache to one export batch.
"""
# Run the consumer against the actual service in each temporary checkout.
CONSUMER = '''
from runpy import run_path

service = run_path("src/catalog.py")["CatalogService"]()
rows = list(range(1, 451))
requested = 500
received = []
while True:
    start = len(received)
    page = rows[start:start + service.page_size(requested)]
    received.extend(page)
    if len(page) < requested:
        break
print(f"Legacy export received {len(received)}/450, missing {len(rows) - len(received)}")
if received != rows:
    raise SystemExit(2)
'''
CACHE = """
    def first_page(self, batch, tenant, requested, load):
        key = {key}
        if key not in batch:
            batch[key] = load(tenant)[:self.page_size(requested)]
        return batch[key]
"""
ISOLATION = """\
batch = {}
calls = []
def load(tenant):
    calls.append(tenant)
    return [tenant + "-only"]

for tenant in ("A", "B", "A"):
    if service.first_page(batch, tenant, requested, load) != [tenant + "-only"]:
        print("Tenant B received tenant A's product")
        raise SystemExit(3)
if calls != ["A", "B"]:
    raise SystemExit("Expected one load per tenant")
print("A, B, A: isolated results, two loads for three requests")
"""


def create_catalog(root):
    config = (templates_dir() / "basic/contractmesh.yml").read_text(encoding="utf-8")
    files = {
        "contractmesh.yml": config + "\npreflight:\n  intent_contracts:\n    - APP-CATALOG-001\n",
        SOURCE: CODE.format(limit=500), CONTRACT: RULE.format(limit=500),
        "docs/contracts/catalog.bindings.yml": BINDINGS,
        "docs/adrs/cache.md": ADR, "tests/export.py": CONSUMER,
    }
    for name, text in files.items():
        (root / name).parent.mkdir(exist_ok=True, parents=True)
        (root / name).write_text(text, encoding="utf-8")
    sync_index(root, quiet=True)


def _experiment(root, key, expected):
    (root / SOURCE).write_text(CODE.format(limit=500) + CACHE.format(key=key), encoding="utf-8")
    result = subprocess.run([sys.executable, "-I", "-c", CONSUMER + ISOLATION],
                            cwd=root, text=True, capture_output=True, timeout=15)
    if result.returncode != expected:
        raise RuntimeError(f"Unexpected isolation test result ({result.returncode})")
    return result.stdout.strip()


def demonstrate(root):
    create_catalog(root)
    packet, error = preflight_change(root, *load_index(root), task=TASK)
    if error:
        raise RuntimeError("Catalog preflight failed")
    intent = packet["details"]["intent"]
    rule = next(r for r in intent["rules"] if r["required_review"] and r["id"] == "APP-CATALOG-001#1")
    decision = intent["decisions"][rule["contract_id"]]["adrs"][0]
    print("Before editing |", TASK)
    print(f"Required review | {rule['path']}:{rule['line']}")
    print(rule["rule"].splitlines()[0])
    print(f"Accepted decision | {decision['id']} ({decision['path']})")
    print((root / decision["path"]).read_text(encoding="utf-8").split("# Tenant isolation")[-1].strip())

    # Exercise the real guard with synthetic event data. Never execute the shell input.
    common = dict(cwd=str(root), session_id="example", turn_id="1")
    submit = dict(common, hook_event_name="UserPromptSubmit", prompt="Reduce duplicate reads")
    context = handle_codex(root, submit)["hookSpecificOutput"]["additionalContext"]
    edit = dict(common, hook_event_name="PreToolUse", tool_name="Bash",
                tool_input={"command": "touch src/catalog.py"})
    result = handle_codex(root, edit, guard=True)["hookSpecificOutput"]
    if ("Required APP-CATALOG-001#1" in context or result.get("permissionDecision") != "deny"
            or "Required APP-CATALOG-001#1" not in result.get("permissionDecisionReason", "")):
        raise RuntimeError("Expected a new decision when the file became known")
    print("\nOptional hook | Simulated Codex events, no model or client required")
    print('Vague request "Reduce duplicate reads" matched no required rule.')
    print("Paused before a terminal edit to src/catalog.py for review of APP-CATALOG-001#1.")
    print("\nTesting two example plans in the temporary catalog")
    print("Shared key |", _experiment(root, "requested", 3).splitlines()[-1])
    print("Revised plan | Cache by tenant and request size within a batch. Keep page size.")
    print(_experiment(root, "(tenant, requested)", 0))


def run_demo(args):
    try:
        with tempfile.TemporaryDirectory(prefix="contractmesh-demo-") as tmp:
            demonstrate(Path(tmp).resolve())
    except (OSError, ValueError, RuntimeError, LookupError, StopIteration, subprocess.TimeoutExpired) as exc:
        print(f"Catalog demo failed: {exc}", file=sys.stderr)
        return 1
    return 0
