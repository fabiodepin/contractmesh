# /// script
# requires-python = ">=3.10"
# dependencies = ["contractmesh==0.6.0"]
# ///
"""Run with Git and `uv run --no-project pr_demo.py`. All commits are temporary."""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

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
"""


def check_report(report, limit, strict):
    """Verify the base rule, its citations and the human review step."""
    conflict = limit > 500
    status = "blocked" if strict and conflict else "review"
    checks = report["code_limits"]
    if len(checks) != 1:
        raise SystemExit(f"Expected one limit comparison, got {len(checks)}.")
    check = checks[0]
    evidence = check["evidence"]
    if not (
        report["status"] == status
        and report["potential_conflicts"] == int(conflict)
        and report["decision_changes"] == [CONTRACT]
        and "decision_change" in report["review_reasons"]
        and report["coverage"]["status"] == "partial"
        and check["name"] == "MAX_PAGE_ROWS"
        and check["previous"] == check["limit"] == 500
        and check["value"] == limit
        and check["potential_conflict"] is conflict
        and check["path"] == SOURCE and check["line"] == 1
        and evidence["path"] == CONTRACT and evidence["line"] == 16
        and evidence["trust_level"] == "confirmed"
    ):
        raise SystemExit(f"Unexpected result for {limit} rows (strict={strict}): {check}, "
                         f"{report['status']}, {report['review_reasons']}")
    return check


def demo(root):
    # A caller may already be inside a checkout, a hook or a CI job.
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("GIT_", "CONTRACTMESH_")) and k != "PYTHONPATH"}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

    def run(*args, expected=0):
        result = subprocess.run(args, cwd=root, env=env, text=True, stdout=subprocess.PIPE)
        if result.returncode != expected:
            raise SystemExit(f"{' '.join(args)} exited {result.returncode}, "
                             f"expected {expected}.\n{result.stdout}")
        return result.stdout

    def git(*args):
        run("git", "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
            "-c", f"core.hooksPath={os.devnull}", *args)

    def commit(limit):
        for path, template in ((SOURCE, CODE), (CONTRACT, RULE)):
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(template.format(limit=limit), encoding="utf-8")
        git("add", "--", "contractmesh.yml", ".contractmeshignore", SOURCE, CONTRACT)
        git("commit", "-qm", f"Set code and contract to {limit} rows")

    git("init", "-q", "--template=", "-b", "main")
    run("contractmesh", "init", "--here")
    commit(500)
    print("main allows at most 500 rows. Each branch changes both code and contract.")
    for limit in (1000, 400):
        branch = f"change-{limit}"
        git("checkout", "-qb", branch, "main")
        commit(limit)
        print(f"\n{branch} -> main")
        for strict in (False, True):
            flags = ["--fail-on-conflict"] if strict else []
            exit_code = int(strict and limit > 500)
            raw = run("contractmesh", "pr", "check", "--base", "main", "--json",
                      *flags, expected=exit_code)
            report = json.loads(raw)
            check = check_report(report, limit, strict)
            if not strict:
                evidence = check["evidence"]
                print(f"  {check['path']}:{check['line']}  {check['name']}  "
                      f"{check['previous']} -> {check['value']}")
                print(f"  main:{evidence['path']}:{evidence['line']}  maximum {check['limit']}")
                print(f"  Potential conflicts: {report['potential_conflicts']}  "
                      f"Coverage: {report['coverage']['status']}")
            mode = "--fail-on-conflict" if strict else "default"
            print(f"  {mode:<18}  {report['status']} (exit {exit_code})")
    print("\nBoth branches edit the contract. A reviewer must decide whether to accept each change.")


if __name__ == "__main__":
    if not shutil.which("git"):
        raise SystemExit("Install Git 2.28 or later to run the demo.")
    if not shutil.which("contractmesh"):
        raise SystemExit("Run 'uv run --no-project pr_demo.py' to load ContractMesh.")
    with tempfile.TemporaryDirectory(prefix="contractmesh-demo-") as temp:
        demo(Path(temp))
