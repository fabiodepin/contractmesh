"""Read-only diagnostics for the last completed index build."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from contractmesh.engine.symbol_review import ReviewUnavailable, symbol_diagnostics
from contractmesh.engine.workspace_paths import workspace_layout


def symbol_report(
    workspace: Path, *, status: str = "all", reason: str | None = None,
    origin: str | None = None, source: str | None = None,
) -> dict:
    manifest = json.loads(workspace_layout(workspace).manifest_path.read_text(encoding="utf-8"))
    stats = manifest.get("build_stats", {})
    report = symbol_diagnostics(manifest, status=status, reason=reason, origin=origin, source=source)
    filtered = status != "all" or any((reason, origin, source))
    selected = {(i["document"], i["symbol"]) for i in report["issues"]}
    docs = {d["id"]: d for d in manifest["documents"]}
    contexts = []
    resolutions = []
    tests = []
    for doc in docs.values():
        for name, mentions in doc.get("symbol_mentions", {}).items():
            if not filtered or (doc["path"], name) in selected:
                contexts.append({"document": doc["path"], "symbol": name, "mentions": mentions})
        if filtered:
            continue
        for symbol, resolution in doc.get("symbol_resolutions", {}).items():
            resolutions.append({"document": doc["path"], "symbol": symbol, **resolution})
        for tid in doc.get("test_anchors", []):
            test = docs[tid]
            tests.append({"document": doc["path"], "symbol": test["symbol"], "path": test["path"]})
    return {
        **report,
        "categories": stats["symbol_categories"],
        "external_evidence_scopes": stats.get("external_evidence_scopes", {}),
        "classification_sources": stats.get("symbol_classification_sources", {}),
        "resolutions": sorted(resolutions, key=lambda i: (i["symbol"], i["document"])),
        "unresolved_symbols": stats["unresolved_symbols"],
        "contexts": sorted(contexts, key=lambda i: (i["symbol"], i["document"])),
        "test_links": tests,
        "local_usages": [u for u in manifest.get("local_usages", [])
                         if not filtered or (u["document"], u["symbol"]) in selected],
    }


def _print_issue(item: dict) -> None:
    if item.get("possible_contradiction"):
        print(f"[WARN] {item['document']} describes {item['symbol']} as absent. "
              "Review the matching declaration.")
    if item["reason"] == "invalid_binding":
        print(f"[WARN] symbol_bindings[{item['binding_index']}] cannot uniquely match "
              f"{item['target']} ({item['qualified']})")
    print(f"  [{item['origin']}/{item['category']}] {item['symbol']}  {item['document']}")
    if item["review_reasons"]:
        print(f"    review: {', '.join(item['review_reasons'])}")
    if item.get("evidence"):
        source = item.get("classification_source", "inferred")
        provider = f" ({item['provider']})" if item.get("provider") else ""
        selection = item.get("evidence_selection")
        scope = f" [{selection['scope']}]" if selection else ""
        print(f"    {source}{provider}{scope}: {item['evidence']}")
        if selection and selection["status"] == "tied":
            for entry in selection["top"][:3]:
                usage = f" (template line {entry['template_line']})" if "template_line" in entry else ""
                if "catalog_key" in entry:
                    usage = f" ({entry['catalog_key']} in {', '.join(entry['catalog_paths'])})"
                print(f"      tied: {entry['path']}:{entry['line']}{usage}")
            if selection["top_count"] > 3:
                print(f"      ... {selection['top_count'] - 3} more tied locations")
    else:
        print(f"    source: {item['classification_source']}")
    if "rule_index" in item:
        print(f"    symbol_rules[{item['rule_index']}], automatic category: {item['inference']['category']}")
    if item.get("reviewed_by"):
        print(f"    reviewed by {item['reviewed_by']} on {item['reviewed_on']}")
    for candidate in item.get("candidates", []):
        print(f"    candidate: {candidate}")


def doctor_symbols(
    workspace: Path, as_json: bool, *, status: str = "all", reason: str | None = None,
    origin: str | None = None, source: str | None = None,
) -> int:
    try:
        report = symbol_report(workspace, status=status, reason=reason, origin=origin, source=source)
    except (OSError, ReviewUnavailable, json.JSONDecodeError, TypeError, KeyError, AttributeError) as exc:
        print(f"[FAIL] {exc}. Run contractmesh sync --force.", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 2
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    filtered = status != "all" or any((reason, origin, source))
    names = report["unresolved_symbols"]
    review = report["symbol_review"]
    print(f"Symbol diagnostics from {report['generated_at']}")
    print(f"Document references: {review['pending']} pending, {review['explained']} explained")
    print(f"Names without a local anchor: {report['unique']} across {report['occurrences']} references "
          f"({len(names['explicit'])} explicit, {len(names['inferred_only'])} inferred only)")
    print(f"Names needing review: {review['pending_unique']}  "
          f"Fully explained names: {review['explained_only_unique']}")
    if review["pending"]:
        print("Review reasons (can overlap): " + "  ".join(
            f"{key}={value}" for key, value in review["by_reason"].items() if value
        ))
    print("Explanations by source: " + "  ".join(
        f"{key}={value}" for key, value in review["explained_by_source"].items()
    ))
    if report["unused_symbol_rules"]:
        print(f"[WARN] unused symbol_rules indices: {report['unused_symbol_rules']}")
    if report["unused_symbol_bindings"]:
        print(f"[WARN] unused symbol_bindings indices: {report['unused_symbol_bindings']}")
    if filtered:
        if status == "pending" and not review["pending"]:
            print("No references need review.")
        else:
            print(f"Matching references: {report['matched']}")
    else:
        if report["categories"]:
            print("Names by category: " + "  ".join(f"{k}={v}" for k, v in sorted(report["categories"].items())))
        if report["classification_sources"]:
            print("Document references by source: " + "  ".join(
                f"{k}={v}" for k, v in sorted(report["classification_sources"].items())
            ))
        if report["external_evidence_scopes"]:
            print("Inferred external references by evidence scope: " + "  ".join(
                f"{k}={v}" for k, v in sorted(report["external_evidence_scopes"].items())
            ))
    for state, title in (("pending", "Needs review"), ("explained", "Explained")):
        items = [item for item in report["issues"] if item["review_status"] == state]
        if items:
            print(f"\n{title} ({len(items)})")
            for item in items:
                _print_issue(item)
    if report["local_usages"]:
        print("Inferred local usage suggestions (review separately):")
        for usage in report["local_usages"]:
            print(f"  {usage['qualified_symbol']}  {usage['document']}:{usage['document_line']}")
            print(f"    {usage['function']} at {usage['path']}:{usage['line']}")
            if usage["kind"] == "field_argument":
                print(f"    passed to {usage['local_symbol']} at line {usage['anchor_line']}")
            print(f"    {usage['reason']}")
    if filtered:
        return 0
    if report["resolutions"]:
        print("\nResolved references")
    for item in report["resolutions"]:
        print(f"  [resolved/{item['source']}] {item['symbol']}  {item['document']} -> "
              f"{item['target']} ({item['qualified']}, {item['candidate_count']} candidates)")
        print(f"    {item['evidence']}")
    print(f"Linked test references: {len(report['test_links'])}")
    for test in report["test_links"]:
        print(f"  {test['symbol']}  {test['document']} -> {test['path']}")
    return 0
