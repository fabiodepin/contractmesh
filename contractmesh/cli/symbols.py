"""Read-only diagnostics for the last completed index build."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from contractmesh.engine.workspace_paths import workspace_layout


def symbol_report(workspace: Path) -> dict:
    manifest = json.loads(workspace_layout(workspace).manifest_path.read_text(encoding="utf-8"))
    stats = manifest.get("build_stats", {})
    if "symbol_categories" not in stats:
        raise ValueError("Index predates symbol diagnostics")
    docs = {d["id"]: d for d in manifest["documents"]}
    issues = []
    contexts = []
    resolutions = []
    tests = []
    for doc in docs.values():
        for name, mentions in doc.get("symbol_mentions", {}).items():
            contexts.append({"document": doc["path"], "symbol": name, "mentions": mentions})
        for symbol, resolution in doc.get("symbol_resolutions", {}).items():
            resolutions.append({"document": doc["path"], "symbol": symbol, **resolution})
        for issue in doc.get("symbol_diagnostics", []):
            issues.append({"repo": doc.get("repo"), "document": doc["path"], **issue})
        for tid in doc.get("test_anchors", []):
            test = docs[tid]
            tests.append({"document": doc["path"], "symbol": test["symbol"], "path": test["path"]})
    return {
        "generated_at": manifest.get("generated_at"),
        "unique": stats["contract_symbols_unresolved_unique"],
        "occurrences": stats["contract_symbols_unresolved_total"],
        "categories": stats["symbol_categories"],
        "external_evidence_scopes": stats.get("external_evidence_scopes", {}),
        "classification_sources": stats.get("symbol_classification_sources", {}),
        "unused_symbol_rules": stats.get("unused_symbol_rules", []),
        "unused_symbol_bindings": stats.get("unused_symbol_bindings", []),
        "resolutions": sorted(resolutions, key=lambda i: (i["symbol"], i["document"])),
        "unresolved_symbols": stats["unresolved_symbols"],
        "issues": sorted(issues, key=lambda i: (i["origin"], i["category"], i["symbol"], i["document"])),
        "contexts": sorted(contexts, key=lambda i: (i["symbol"], i["document"])),
        "test_links": tests,
        "local_usages": manifest.get("local_usages", []),
    }


def doctor_symbols(workspace: Path, as_json: bool) -> int:
    try:
        report = symbol_report(workspace)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(f"[FAIL] {exc}. Run contractmesh sync --force.", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    names = report["unresolved_symbols"]
    print(f"Symbol diagnostics from {report['generated_at']}")
    print(f"{report['unique']} unresolved names across {report['occurrences']} document references "
          f"({len(names['explicit'])} explicit, {len(names['inferred_only'])} inferred only)")
    print("  ".join(f"{k}={v}" for k, v in sorted(report["categories"].items())))
    if report["classification_sources"]:
        print("Document references by source: " + "  ".join(
            f"{k}={v}" for k, v in sorted(report["classification_sources"].items())
        ))
    if report["external_evidence_scopes"]:
        print("Inferred external references by evidence scope: " + "  ".join(
            f"{k}={v}" for k, v in sorted(report["external_evidence_scopes"].items())
        ))
    if report["unused_symbol_rules"]:
        print(f"[WARN] unused symbol_rules indices: {report['unused_symbol_rules']}")
    if report["unused_symbol_bindings"]:
        print(f"[WARN] unused symbol_bindings indices: {report['unused_symbol_bindings']}")
    for item in report["resolutions"]:
        print(f"  [resolved/{item['source']}] {item['symbol']}  {item['document']} -> "
              f"{item['target']} ({item['qualified']}, {item['candidate_count']} candidates)")
        print(f"    {item['evidence']}")
    for item in report["issues"]:
        if item.get("possible_contradiction"):
            print(f"[WARN] {item['document']} describes {item['symbol']} as absent. "
                  "Review the matching declaration.")
        if item["reason"] == "invalid_binding":
            print(f"[WARN] symbol_bindings[{item['binding_index']}] cannot uniquely match "
                  f"{item['target']} ({item['qualified']})")
        print(f"  [{item['origin']}/{item['category']}] {item['symbol']}  {item['document']}")
        if item.get("evidence"):
            source = item.get("classification_source", "inferred")
            provider = f" ({item['provider']})" if item.get("provider") else ""
            selection = item.get("evidence_selection")
            scope = f" [{selection['scope']}]" if selection else ""
            print(f"    {source}{provider}{scope}: {item['evidence']}")
            if selection and selection["status"] == "tied":
                for entry in selection["top"][:3]:
                    print(f"      tied: {entry['path']}:{entry['line']}")
                if selection["top_count"] > 3:
                    print(f"      ... {selection['top_count'] - 3} more tied locations")
        if "rule_index" in item:
            print(f"    symbol_rules[{item['rule_index']}], automatic category: {item['inference']['category']}")
        if item.get("reviewed_by"):
            print(f"    reviewed by {item['reviewed_by']} on {item['reviewed_on']}")
        for candidate in item.get("candidates", []):
            print(f"    candidate: {candidate}")
    if report["local_usages"]:
        print("Inferred local usage suggestions (review separately):")
        for usage in report["local_usages"]:
            print(f"  {usage['qualified_symbol']}  {usage['document']}:{usage['document_line']}")
            print(f"    {usage['function']} at {usage['path']}:{usage['line']}")
            if usage["kind"] == "field_argument":
                print(f"    passed to {usage['local_symbol']} at line {usage['anchor_line']}")
            print(f"    {usage['reason']}")
    print(f"Linked test references: {len(report['test_links'])}")
    for test in report["test_links"]:
        print(f"  {test['symbol']}  {test['document']} -> {test['path']}")
    return 0
