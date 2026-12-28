"""Concise PR Markdown. Keep source text, reviewer prose and agent explanations local."""
from __future__ import annotations

import re

MARKER = "## ContractMesh PR review\n"


def comparison_text(finding: dict) -> str:
    """Explain the first cited quantity without publishing proposal text."""
    prefix = suffix = ""
    claim = finding["proposal"][0]
    if finding["rule"] == "capacity":
        prefix = f"{finding['count']} × {finding['per_item']} = "
        if balance := claim.get("balance"):
            suffix = f" ({balance['initial']} + {balance['refund']})"
        elif pooled := claim.get("pooled"):
            suffix = f" ({pooled[0]} + {pooled[1]})"
    elif scale := finding.get("limit_conversion"):
        suffix = f" ({scale['count']} × {scale['multiplier']})"
    elif calc := claim.get("calculation"):
        operator = "×" if calc["kind"] == "groups" else "+"
        scale = f" × {calc['multiplier']}" if calc["multiplier"] != 1 else ""
        prefix = f"{calc['left']}{scale} {operator} {calc['right']} = "
    elif parts := claim.get("parts"):
        prefix = " + ".join(str(part["count"]) for part in parts) + " = "
    elif conversion := claim.get("conversion"):
        prefix = f"{conversion['count']} × {conversion['multiplier']} = "
    return f"{prefix}{finding['proposed']} {finding['operator']} {finding['limit']}{suffix}"


def enforcement_text(item: dict) -> str:
    prefix = ""
    if item.get("binding_scope") == "local":
        prefix = f"local {item['binding_value']} at line {item['binding_line']}, "
    if "condition" in item:
        name, value = next(iter(item["condition"].items()))
        prefix = f"{name}={str(value).lower()}, "
    if example := item.get("counterexample"):
        return f"{prefix}input {example['input']} returns {example['returned']}, maximum {item['limit']}"
    return f"{prefix}return stays within maximum {item['limit']}"


def dependency_text(item: dict) -> str:
    if refs := item.get("dependencies"):
        lines = ", ".join(str(ref["line"]) for ref in refs)
        return f" (depends on lines {lines})"
    return ""


def rename_read_lines(item: dict) -> str:
    def location(use: dict) -> str:
        if "alias_lines" in use:
            return f"{use['line']} (via locals at {', '.join(map(str, use['alias_lines']))})"
        if "alias_line" in use:
            return f"{use['line']} (via local at {use['alias_line']})"
        return str(use["line"])

    return ", ".join(location(use) for use in item["uses"])


def _code(value) -> str:
    # Keep repository-controlled names inside a single inline code span.
    clean = re.sub(r"[^\w ./+:=-]", "_", str(value))[:180]
    return f"`{clean}`"


def _location(item: dict):
    line = f":{item['line']}" if item.get("line") else ""
    return _code(item["path"] + line)


def _evidence(report: dict):
    for check in report["completion"]["obligations"]:
        if check["status"] != "passed":
            paths = [_location(e) for e in check["evidence"] if e["type"] != "reference_found"]
            yield f"Obligation {_code(check['id'])} **{check['status']}** " + ", ".join(paths[:3])
    for item in report["code_limits"]:
        if item["potential_conflict"]:
            label = f"{item['clamp']} inlined {item['name']}" if "clamp" in item else item["name"]
            yield (f"Potential conflict at {_location(item)} — {_code(label)} "
                   f"{item['previous']} → {item['value']}{dependency_text(item)}, destination {_location(item['evidence'])}")
    for item in report.get("limit_enforcement", []):
        if item["potential_conflict"]:
            yield (f"Potential conflict at {_location(item)} — {_code(item['name'])} "
                   f"{enforcement_text(item)}, destination {_location(item['evidence'])}")
    for item in report.get("inferred_renames", []):
        risk = "possible conflict" if item["potential_conflict"] else "verify binding"
        lines = rename_read_lines(item)
        yield (f"Inferred rename ({risk}) at {_location(item)} — {_code(item['name'])} → "
               f"{_code(item['new_name'])}, {item['previous']} → {item['value']}, "
               f"reads at {lines}, destination {_location(item['evidence'])}")
    for spec in report["proposals"]:
        for item in spec["potential_conflicts"]:
            yield (f"Proposal {_location(item['proposal'][0])} — "
                   f"{comparison_text(item)} {_code(item['unit'])}, "
                   f"destination {_location(item['evidence'][0])}")
        if spec["status"] != "review":
            yield f"Proposal {_code(spec['scope'])} needs review ({spec['pending_references']} pending references)"
    for finding in report.get("semantic_review", {}).get("findings", []):
        change = finding["change"]
        yield (f"Agent opinion (advisory) **{finding['verdict']}** on {change['side']} "
               f"{_location(change)}, destination {_location(finding['decision'])}")
    for item in report.get("field_links", []):
        source = item["evidence"]
        yield (f"Inferred field (advisory) {_code(item['field'])} {_code(item['operation'])} "
               f"at {_location(item)}, destination {_location(source)} ({_code(source['trust_level'])})")
    for path in report["decision_changes"]:
        yield f"Decision changed in {_code(path)}"
    for item in report["documentation_impact"]["required_reviews"]:
        yield f"Review {_code(item['contract_id'])} section {_code(item['section'])}"
    for row in report["coverage"]["paths"]:
        for gap in row["gaps"]:
            where = _location({"path": row["path"], "line": gap.get("line")})
            source = f", destination {_location(gap['evidence'])}" if gap.get("evidence") else ""
            yield f"Unchecked {where} — {_code(gap['reason'])}{source}"


def assessment_summary(review: dict) -> str:
    """Expose only validated categories and counts outside the private JSON."""
    counts = review.get("assessment_counts", {})
    parts = [f"{n} {label}" for label, n in counts.items() if n]
    if pending := review.get("pending_pairs"):
        parts.append(f"{len(pending)} pending inferred pairs")
    if not parts:
        return ""
    return f"Agent evidence (advisory, page {review['page']}) · " + ", ".join(parts)


def markdown_report(report: dict) -> str:
    if "error" in report:
        return MARKER + "\n**error** — consult the local check log.\n"
    git, coverage = report["git"], report["coverage"]
    body = [
        MARKER, f"**{report['status']}** · base `{git['base'][:12]}` · head `{git['head'][:12]}`", "",
        f"Coverage **{coverage['status']}** · {coverage['checked_paths']}/{coverage['total_paths']} "
        f"paths checked · {report['excluded_count']} excluded",
        f"· {report['completion']['applicable_obligations']} obligations · {report['comparisons']} comparisons "
        f"· {report['potential_conflicts']} potential conflicts", "",
    ]
    if reasons := report.get("review_reasons"):
        body.append("Review reasons · " + ", ".join(_code(reason) for reason in reasons))
    if excluded := coverage.get("excluded_by_reason"):
        body.append("Excluded · " + ", ".join(f"{_code(k)} {n}" for k, n in excluded.items()))
    if anchors := report.get("local_anchors"):
        body.append(f"PR-local anchors (inferred) · {len(anchors)} files · no additional checks")
    if summary := assessment_summary(report.get("semantic_review", {})):
        body.append(summary)
    if omissions := coverage.get("agent_omissions"):
        body.append("Agent omissions · " + ", ".join(f"{_code(k)} {n}" for k, n in omissions.items()))
    for i, line in enumerate(_evidence(report)):
        if i >= 20 or len("\n".join(body)) + len(line) > 8000:
            body.append("- Additional findings omitted. Review the local JSON report.")
            break
        body.append("- " + line)
    body.extend(["", "Coverage applies to supported checks only. Review gaps and run the relevant tests.", ""])
    return "\n".join(body)
