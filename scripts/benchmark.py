"""Run the versioned, offline ContractMesh regression benchmark from a source checkout."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from contractmesh.engine.bootstrap_draft import bootstrap_draft
from contractmesh.engine.bootstrap_suggest import suggest_bootstrap
from contractmesh.engine.pr_check import check_pull_request
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import load_index
from contractmesh.paths import templates_dir

CASES = Path(__file__).resolve().parents[1] / "benchmarks" / "cases-v3.json"
SERVICE = """public class BatchService {
    static final int MAX_SIZE = 40;
    public int check(int size) {
        if (size > MAX_SIZE) {
            throw new BatchException();
        }
        return Math.min(size, MAX_SIZE);
    }
}
"""
SPECS = {
    "spec-kit": ("specs/001-batch/spec.md", "FR-001: Allow {} items."),
    "kiro": (".kiro/specs/batch/requirements.md", "### Requirement 1: Allow {} items."),
    "openspec": ("openspec/changes/batch/specs/batch/spec.md",
                 "## ADDED Requirements\n### Requirement: Batch\nThe service MUST allow {} items."),
}
ALERTS = {"contradicted", "blocked", "contradiction"}
ADVISORIES = {"citation_conflict", "rename_conflict"}
ASSESSED = ALERTS | {"supported", "passed", "linked"}


def _write(root, path, text):
    target = root / path
    target.parent.mkdir(exist_ok=True, parents=True)
    target.write_text(text, encoding="utf-8")


def _setup(root):
    shutil.copytree(templates_dir() / "basic", root)


def _drafts(root, cases):
    _setup(root)
    path = "src/main/java/BatchService.java"
    _write(root, path, SERVICE)
    sync_index(root, quiet=True)
    manifest, local = load_index(root)
    report = suggest_bootstrap(root, manifest, local=local)
    group = next(g["id"] for g in report["review_groups"] if g["path"] == path)
    context = bootstrap_draft(root, group)
    for case in cases:
        proposal = {**context["proposal_template"], "title": "Batch size", "rules": [
            {"text": case["claim"], "citations": [f"S1:{n}" for n in case["lines"]]},
        ]}
        result = bootstrap_draft(root, group, proposal=proposal)
        check, = result["verification"]["rules"]
        tip = check.get("citation_suggestion")
        advisory = None
        if tip:
            # Replay a separate proposal on the same snapshot. Keep the original verdict.
            rule, = proposal["rules"]
            revised = {**rule, "citations": rule["citations"] + tip["missing_citations"]}
            replay = bootstrap_draft(root, group, proposal={**proposal, "rules": [revised]})
            outcome = replay["verification"]["status"]
            if outcome != tip["status_if_cited"]:
                raise ValueError(f"Unreproducible citation suggestion for {case['id']}")
            if outcome == "contradicted":
                advisory = "citation_conflict"
        yield check["status"], advisory


def _symbols(root, cases):
    _setup(root)
    _write(root, "src/SessionContext.java", "public class SessionContext {}\n")
    doc = "docs/contracts/example-contract.md"
    for case in cases:
        _write(root, doc, case["sentence"] + "\n")
        sync_index(root, force=True, quiet=True)
        manifest, _ = load_index(root)
        docs = {d["id"]: d for d in manifest["documents"]}
        entry = next(d for d in docs.values() if d["path"] == doc)
        if any(i.get("possible_contradiction") for i in entry["symbol_diagnostics"]):
            yield "contradiction", None
        elif any(docs[key].get("symbol") == "SessionContext" for key in entry["code_anchors"]):
            yield "linked", None
        else:
            yield "unresolved", None


def _pull_requests(root, cases):
    _setup(root)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_AUTHOR_DATE="2001-01-01T00:00:00Z", GIT_COMMITTER_DATE="2001-01-01T00:00:00Z")

    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Benchmark", "-c", "user.email=benchmark@example.invalid",
             "-c", f"core.hooksPath={os.devnull}", *args], env=env, cwd=root, text=True, timeout=30,
        ).strip()

    def commit(label):
        git("add", "-f", ".")
        git("commit", "-qm", label)
        return git("rev-parse", "HEAD")

    config = (root / "contractmesh.yml").read_text(encoding="utf-8")
    _write(root, "contractmesh.yml", config.replace(
        "  include:", "  spec_driven:\n    - spec-kit\n    - kiro\n    - openspec\n"
        "  include:\n    - specs/**\n    - .kiro/specs/**\n    - openspec/**"))
    rule = "docs/contracts/example-contract.md"
    contract = (root / rule).read_text(encoding="utf-8").replace("status: draft", "status: confirmed")
    contract += "\n## Batches\n| `items` | Maximum 80 (`MAX_ITEMS`) |\n"
    _write(root, rule, contract)
    code = "src/example.py"
    template = "MAX_ITEMS = 80\n\nclass ExampleService:\n    def limit(self):\n        return MAX_ITEMS\n"
    _write(root, code, template)
    git("init", "-q", "--template=", "-b", "main")
    base = commit("Destination")
    for case in cases:
        git("checkout", "-q", "--detach", base)
        if "value" in case:
            change = template.replace("= 80", "= " + case["value"])
            _write(root, code, change.replace("MAX_ITEMS", "BATCH_LIMIT") if case.get("rename") else change)
        if case.get("rewrite"):
            _write(root, rule, contract.replace("Maximum 80", "Maximum 125"))
        if "spec" in case:
            path, statement = SPECS[case["spec"]]
            _write(root, path, statement.format(case["quantity"]) + "\nAPP-CONTRACT-001\n")
        head = commit(case["id"])
        report = check_pull_request(root, base, head=head, fail_on_conflict=True)
        if "error" in report:
            raise ValueError(report["error"]["message"])
        risk = any(item["potential_conflict"] for item in report["inferred_renames"])
        yield report["status"], "rename_conflict" if risk else None


def metrics(rows):
    """Abstentions on known risks count as misses. No fabricated scores for empty denominators."""
    def ratio(n, d):
        return round(n / d, 4) if d else None

    positives = [r for r in rows if r["risk"] is True]
    negatives = [r for r in rows if r["risk"] is False]
    tp = sum(r["actual"] in ALERTS for r in positives)
    fp = sum(r["actual"] in ALERTS for r in negatives)

    def advisory_only(row):
        return row["actual"] not in ALERTS and row.get("advisory") in ADVISORIES

    additional = sum(advisory_only(r) for r in positives)
    additional_fp = sum(advisory_only(r) for r in negatives)
    assessed = sum(r["actual"] in ASSESSED for r in rows)
    return {
        "cases": len(rows), "assessed": assessed, "coverage": ratio(assessed, len(rows)),
        "labeled_risks": len(positives), "flagged_risks": tp, "missed_risks": len(positives) - tp,
        "false_positives": fp, "false_positive_rate": ratio(fp, len(negatives)),
        "precision": ratio(tp, tp + fp), "recall": ratio(tp, len(positives)),
        "with_advisories": {
            "additional_risks": additional, "flagged_risks": tp + additional,
            "false_positives": fp + additional_fp, "recall": ratio(tp + additional, len(positives)),
        },
        "unexpected": [r["id"] for r in rows if r["actual"] != r["expected"]
                       or r.get("advisory") != r.get("expected_advisory")],
    }


def run():
    dataset = json.loads(CASES.read_text(encoding="utf-8"))
    results = {}
    with tempfile.TemporaryDirectory(prefix="contractmesh-benchmark-") as folder:
        for name, suite in (("drafts", _drafts), ("pull_requests", _pull_requests), ("symbols", _symbols)):
            cases = dataset[name]
            if not cases or len({c["id"] for c in cases}) != len(cases):
                raise ValueError(f"Missing or duplicate case IDs in {name}")
            outputs = suite(Path(folder).resolve() / name, cases)
            rows = [{"id": c["id"], "risk": c["risk"], "expected": c["expected"], "actual": value,
                     "expected_advisory": c.get("expected_advisory"), "advisory": advisory}
                    for c, (value, advisory) in zip(cases, outputs, strict=True)]
            results[name] = {"metrics": metrics(rows), "results": rows}
    overall = metrics([row for suite in results.values() for row in suite["results"]])
    return {"version": dataset["version"], "suites": results, "overall": overall}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = run()
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print("Suite           Assessed   Strict   With advisories   FP strict/all   Unexpected")
        scores = {name: suite["metrics"] for name, suite in report["suites"].items()}
        scores["total"] = report["overall"]
        for name, s in scores.items():
            coverage = f"{s['assessed']}/{s['cases']}"
            risks = f"{s['flagged_risks']}/{s['labeled_risks']}"
            combined = s["with_advisories"]
            all_risks = f"{combined['flagged_risks']}/{s['labeled_risks']}"
            fp = f"{s['false_positives']}/{combined['false_positives']}"
            print(f"{name:15} {coverage:10} {risks:8} {all_risks:17} {fp:15} {', '.join(s['unexpected']) or '-'}")
    return int(bool(report["overall"]["unexpected"]))


if __name__ == "__main__":
    raise SystemExit(main())
