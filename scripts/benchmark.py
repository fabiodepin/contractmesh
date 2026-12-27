"""Run the offline regression or generalization benchmark from a source checkout."""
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
from scripts import benchmark_generalization as challenge
from scripts.benchmark_generalization import ADVISORIES, ALERTS, ASSESSED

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


def _write(root, path, text):
    target = root / path
    target.parent.mkdir(exist_ok=True, parents=True)
    target.write_text(text, encoding="utf-8")


def _setup(root, fixture=None):
    shutil.copytree(templates_dir() / "basic", root)
    if fixture and fixture["language"] == "go":
        policy = "contractmesh.yml"
        config = (root / policy).read_text(encoding="utf-8")
        _write(root, policy, config.replace("  include:", "  include:\n    - internal/sample/**"))


def _drafts(root, cases, fixture=None):
    _setup(root, fixture)
    path = fixture["path"] if fixture else "src/main/java/BatchService.java"
    _write(root, path, fixture["text"] if fixture else SERVICE)
    sync_index(root, quiet=True)
    manifest, local = load_index(root)
    report = suggest_bootstrap(root, manifest, local=local)
    group = next((g["id"] for g in report["review_groups"] if g["path"] == path), None)
    if group is None:
        raise ValueError(f"Missing bootstrap group for {path}")
    context = bootstrap_draft(root, group)
    if not any(s["path"] == path and s["id"] == "S1" for s in context["sources_consulted"]):
        raise ValueError(f"Unexpected citation source for {path}")
    title = "Contract check" if fixture else "Batch size"
    for case in cases:
        rule = {"scenario": case["scenario"]} if "scenario" in case else {"text": case["claim"]}
        rule["citations"] = [f"S1:{n}" for n in case["lines"]]
        proposal = {**context["proposal_template"], "title": title, "rules": [rule]}
        result = bootstrap_draft(root, group, proposal=proposal)
        check, = result["verification"]["rules"]
        tip = check.get("citation_suggestion")
        advisory = None
        if tip:
            # Replay a separate proposal on the same snapshot. Keep the original verdict.
            revised = {**rule, "citations": rule["citations"] + tip["missing_citations"]}
            replay = bootstrap_draft(root, group, proposal={**proposal, "rules": [revised]})
            outcome = replay["verification"]["status"]
            if outcome != tip["status_if_cited"]:
                raise ValueError(f"Unreproducible citation suggestion for {case['id']}")
            if outcome == "contradicted":
                advisory = "citation_conflict"
        yield check["status"], advisory, {k: v for k, v in check.items() if k not in ("status", "rule")}


def _symbols(root, cases, fixture=None):
    _setup(root, fixture)
    symbol = fixture["class"] if fixture else "SessionContext"
    path = fixture["path"] if fixture else "src/SessionContext.java"
    _write(root, path, fixture["text"] if fixture else "public class SessionContext {}\n")
    doc = "docs/contracts/example-contract.md"
    if fixture:
        # A claim of absence may legitimately suppress an inferred code anchor.
        # Confirm the declaration separately with a neutral reference first.
        _write(root, doc, f"`{symbol}`\n")
        sync_index(root, force=True, quiet=True)
        manifest, _ = load_index(root)
        if not any(d["kind"] == "code_anchor" and d.get("symbol") == symbol and d["path"] == path
                   for d in manifest["documents"]):
            raise ValueError(f"Missing declaration for {symbol} in {path}")
    for case in cases:
        _write(root, doc, case["sentence"] + "\n")
        sync_index(root, force=True, quiet=True)
        manifest, _ = load_index(root)
        docs = {d["id"]: d for d in manifest["documents"]}
        entry = next(d for d in docs.values() if d["path"] == doc)
        anchors = {key for key, d in docs.items() if d["kind"] == "code_anchor"
                   and d.get("symbol") == symbol and d["path"] == path}
        issues = [i for i in entry["symbol_diagnostics"] if i["symbol"] == symbol]
        if any(i.get("possible_contradiction") for i in issues):
            status = "contradiction"
        elif anchors.intersection(entry["code_anchors"]):
            status = "linked"
        else:
            status = "unresolved"
        yield status, None, {"symbol": symbol, "reasons": [i["reason"] for i in issues]}


def _pull_requests(root, cases, fixture=None):
    _setup(root, fixture)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_AUTHOR_DATE="2001-01-01T00:00:00Z", GIT_COMMITTER_DATE="2001-01-01T00:00:00Z")

    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Benchmark", "-c", "user.email=benchmark@example.invalid",
             "-c", f"core.hooksPath={os.devnull}", *args], env=env, cwd=root, text=True, timeout=30,
        ).strip()

    def commit(label):
        git("add", "-f", "--", ".", ":!.contractmesh")
        git("commit", "-qm", label)
        return git("rev-parse", "HEAD")

    config = (root / "contractmesh.yml").read_text(encoding="utf-8")
    _write(root, "contractmesh.yml", config.replace(
        "  include:", "  spec_driven:\n    - spec-kit\n    - kiro\n    - openspec\n"
        "  include:\n    - specs/**\n    - .kiro/specs/**\n    - openspec/**"))
    rule = "docs/contracts/example-contract.md"
    contract = (root / rule).read_text(encoding="utf-8").replace("status: draft", "status: confirmed")
    if fixture:
        symbol = fixture["class"]
        header, marker, _ = contract.partition("# Example application contract")
        if not marker or "ExampleService" not in header:
            raise ValueError("Missing example contract header or anchor")
        contract = header.replace("ExampleService", symbol) + f"# Contract for `{symbol}`\n\n"
        contract += "\n".join(fixture["contract"]) + "\n"
        code, template = fixture["path"], fixture["text"]
    else:
        contract += "\n## Batches\n| `items` | Maximum 80 (`MAX_ITEMS`) |\n"
        code = "src/example.py"
        template = "MAX_ITEMS = 80\n\nclass ExampleService:\n    def limit(self):\n        return MAX_ITEMS\n"
    _write(root, rule, contract)
    _write(root, code, template)
    git("init", "-q", "--template=", "-b", "main")
    base = commit("Destination")
    if fixture:
        sync_index(root, quiet=True)
        manifest, _ = load_index(root)
        decision = next(d for d in manifest["documents"] if d["path"] == rule)
        if not any(d["path"] == code and d.get("symbol") == symbol
                   and decision["id"] in d.get("related_doc_ids", []) for d in manifest["documents"]):
            raise ValueError(f"Unlinked destination contract for {code}")
    for case in cases:
        git("checkout", "-q", "--detach", base)
        for path, text in case.get("files", {}).items():
            _write(root, path, text)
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
        coverage = report["coverage"]
        yield report["status"], "rename_conflict" if risk else None, {
            "coverage": coverage["status"], "comparisons": report["comparisons"],
            "conflicts": report["potential_conflicts"],
            "gaps": sorted({g["reason"] for row in coverage["paths"] for g in row["gaps"]}),
        }


SUITES = {"drafts": _drafts, "pull_requests": _pull_requests, "symbols": _symbols}


def metrics(rows, *, paired=False):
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
    scores = {
        "cases": len(rows), "assessed": assessed, "coverage": ratio(assessed, len(rows)),
        "labeled_risks": len(positives), "flagged_risks": tp, "missed_risks": len(positives) - tp,
        "false_positives": fp, "false_positive_rate": ratio(fp, len(negatives)),
        "precision": ratio(tp, tp + fp), "recall": ratio(tp, len(positives)),
        "with_advisories": {
            "additional_risks": additional, "flagged_risks": tp + additional,
            "false_positives": fp + additional_fp, "recall": ratio(tp + additional, len(positives)),
        },
    }
    if paired:
        scores["paired"] = challenge.paired_metrics(rows)
        scores["with_advisories"].update(
            precision=ratio(tp + additional, tp + additional + fp + additional_fp),
            false_positive_rate=ratio(fp + additional_fp, len(negatives)),
        )
    else:
        scores["unexpected"] = [r["id"] for r in rows if r["actual"] != r["expected"]
                                or r.get("advisory") != r.get("expected_advisory")]
    return scores


def run():
    dataset = json.loads(CASES.read_text(encoding="utf-8"))
    results = {}
    with tempfile.TemporaryDirectory(prefix="contractmesh-benchmark-") as folder:
        for name, suite in SUITES.items():
            cases = dataset[name]
            if not cases or len({c["id"] for c in cases}) != len(cases):
                raise ValueError(f"Missing or duplicate case IDs in {name}")
            outputs = suite(Path(folder).resolve() / name, cases)
            rows = [{"id": c["id"], "risk": c["risk"], "expected": c["expected"], "actual": value,
                     "expected_advisory": c.get("expected_advisory"), "advisory": advisory}
                    for c, (value, advisory, _) in zip(cases, outputs, strict=True)]
            results[name] = {"metrics": metrics(rows), "results": rows}
    overall = metrics([row for suite in results.values() for row in suite["results"]])
    return {"version": dataset["version"], "suites": results, "overall": overall}


def measure_generalization(version=1):
    groups, digest = challenge.load_groups(version)
    results = {}
    by_input = {}
    by_cohort = {}
    by_draft_format = {}
    with tempfile.TemporaryDirectory(prefix="contractmesh-generalization-") as folder:
        for name, suite in SUITES.items():
            rows = []
            for i, (fixture, cases) in enumerate(groups[name]):
                inputs = [{"id": c["pair"], **c["input"]} for c in cases]
                outputs = suite(Path(folder).resolve() / f"{name}-{i}", inputs, fixture)
                for case, (actual, advisory, diagnostic) in zip(cases, outputs, strict=True):
                    row = {
                        "id": case["id"], "pair": case["pair"], "risk": case["risk"],
                        "basis": case["basis"], "source": fixture["path"],
                        "actual": actual, "advisory": advisory, "diagnostic": diagnostic,
                    }
                    if version == 4 and name == "drafts":
                        form = "scenario" if "scenario" in case["input"] else "text"
                        row["draft_format"] = form
                        by_draft_format.setdefault(form, []).append(row)
                    if version >= 3:
                        row["cohort"] = case["cohort"]
                        by_cohort.setdefault(row["cohort"], []).append(row)
                    if version >= 2:
                        kind = challenge.LANGUAGES[fixture["language"]]
                        if name == "pull_requests" and fixture["path"] not in case["input"]["files"]:
                            kind = "Specifications"
                            row["source"], = case["input"]["files"]
                        row["input_kind"] = kind
                        by_input.setdefault(kind, []).append(row)
                    rows.append(row)
            results[name] = {"metrics": metrics(rows, paired=True), "results": rows}
    all_rows = [row for suite in results.values() for row in suite["results"]]
    overall = metrics(all_rows, paired=True)
    report = {"dataset": "generalization", "version": version, "dataset_sha256": digest,
              "suites": results, "overall": overall, "comparison": challenge.compare(all_rows, digest, version)}
    if by_cohort:
        report["by_cohort"] = {key: metrics(rows, paired=True) for key, rows in by_cohort.items()}
    if by_draft_format:
        report["by_draft_format"] = {key: metrics(rows, paired=True) for key, rows in by_draft_format.items()}
    if by_input:
        report["by_input"] = {key: metrics(rows, paired=True) for key, rows in by_input.items()}
    return report


def _print_scores(scores, paired):
    for name, score in scores.items():
        coverage = f"{score['assessed']}/{score['cases']}"
        risks = f"{score['flagged_risks']}/{score['labeled_risks']}"
        combined = score["with_advisories"]
        all_risks = f"{combined['flagged_risks']}/{score['labeled_risks']}"
        fp = f"{score['false_positives']}/{combined['false_positives']}"
        if paired:
            p = score["paired"]
            detail = f"{p['separated']}/{p['separated_with_advisories']}/{p['pairs']}"
        else:
            detail = ", ".join(score["unexpected"]) or "-"
        print(f"{name:15} {coverage:10} {risks:8} {all_risks:17} {fp:15} {detail}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    challenges = {"generalization": 1, "generalization-v2": 2, "generalization-v3": 3, "generalization-v4": 4}
    parser.add_argument("--dataset", choices=("regression", *challenges), default="regression")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    paired = args.dataset != "regression"
    report = measure_generalization(challenges[args.dataset]) if paired else run()
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        last = "Pairs strict/all/total" if paired else "Unexpected"
        print(f"Suite           Assessed   Strict   With advisories   FP strict/all   {last}")
        scores = {name: suite["metrics"] for name, suite in report["suites"].items()}
        scores["total"] = report["overall"]
        _print_scores(scores, paired)
        if "by_input" in report:
            print("By input (same cases)")
            _print_scores(report["by_input"], paired)
        if "by_cohort" in report:
            print("By cohort (same cases)")
            _print_scores(report["by_cohort"], paired)
        if "by_draft_format" in report:
            print("By format (drafts only)")
            _print_scores(report["by_draft_format"], paired)
        if paired:
            pairs = report["overall"]["paired"]
            for key in ("missed_with_advisories", "missed_despite_assessment", "false_alarms",
                        "inconclusive_controls"):
                print(f"{key} ({len(pairs[key])})  {', '.join(pairs[key]) or '-'}")
            changes = report["comparison"]
            print(f"Compared to {changes['revision']}")
            for key in ("regressions", "improvements", "other_changes"):
                print(f"{key}  {', '.join(changes[key]) or '-'}")
    if paired:
        return int(bool(report["comparison"]["regressions"]))
    return int(bool(report["overall"]["unexpected"]))


if __name__ == "__main__":
    raise SystemExit(main())
