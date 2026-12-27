"""Paired challenge inputs and scoring, kept separate from the v3 regression cases."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "benchmarks" / "generalization-v1.json"
BASELINE = DATA.with_name("generalization-v1-baseline.json")
DATA_V2 = DATA.with_name("generalization-v2.json")
BASELINE_V2 = DATA.with_name("generalization-v2-baseline.json")
DATA_V3 = DATA.with_name("generalization-v3.json")
BASELINE_V3 = DATA.with_name("generalization-v3-baseline.json")
DATA_V4 = DATA.with_name("generalization-v4.json")
BASELINE_V4 = DATA.with_name("generalization-v4-baseline.json")
LANGUAGES = {"java": "Java", "py": "Python", "ts": "TypeScript", "go": "Go"}
SUITES = ("drafts", "pull_requests", "symbols")
ALERTS = {"contradicted", "blocked", "contradiction"}
ADVISORIES = {"citation_conflict", "rename_conflict"}
ASSESSED = ALERTS | {"supported", "passed", "linked"}
ABSTENTIONS = {"insufficient_evidence", "not_assessed", "review", "unresolved"}
PROVIDERS = {
    "spec-kit": ("specs/014-exports/spec.md", "FR-014: {}"),
    "kiro": (".kiro/specs/dispatch/requirements.md", "### Requirement 4: {}"),
    "openspec": ("openspec/changes/export/specs/archive/spec.md", "{}"),
}
PROVIDERS_V2 = {
    "spec-kit": ("specs/027-{feature}/spec.md", "FR-027: {}"),
    "kiro": (".kiro/specs/{feature}/requirements.md", "### Requirement 1: Capacity\n#### Acceptance Criteria\n1. {}"),
    "openspec": ("openspec/changes/revise-{feature}/specs/{feature}/spec.md", "{}"),
}


def _replace_once(source, old, new):
    if not old or source.count(old) != 1:
        raise ValueError(f"Expected a unique source fragment: {old!r}")
    return source.replace(old, new)


def _input(suite, fixture, pair, variant, version):
    """Build the same input for either side of a pair, without passing labels to the engine."""
    value = pair[variant]
    scenario = version == 4 and suite == "drafts" and isinstance(value, dict)
    if not scenario and (not isinstance(value, str) or not value.strip()):
        raise ValueError(f"Empty variant in {pair['id']}")
    if suite == "drafts":
        lines = pair["lines"]
        if not lines or any(type(n) is not int or not 1 <= n <= len(fixture["source"]) for n in lines):
            raise ValueError(f"Invalid source citation in {pair['id']}")
        if scenario:
            from contractmesh.engine.draft_scenarios import parse_scenario

            # Validate the proposal shape without using a verifier outcome as its label.
            parse_scenario(value)
            return {"scenario": value, "lines": lines}
        return {"claim": value, "lines": lines}
    if suite == "symbols":
        if f"`{fixture['class']}`" not in value:
            raise ValueError(f"Missing target symbol in {pair['id']}")
        return {"sentence": value}
    if "provider" in pair:
        providers = PROVIDERS if version == 1 else PROVIDERS_V2
        if pair["provider"] not in providers or {"replace", "rename", "refactor"} & pair.keys():
            raise ValueError(f"Invalid proposal in {pair['id']}")
        path, statement = providers[pair["provider"]]
        feature = fixture["class"].removesuffix("Service").lower()
        return {"files": {path.format(feature=feature): statement.format(value) + "\nAPP-CONTRACT-001\n"}}
    original = fixture["text"]
    changed = _replace_once(original, pair["replace"], value)
    if "refactor" in pair:
        changed = _replace_once(changed, *pair["refactor"])
    if "rename" in pair:
        old, new = pair["rename"]
        changed, count = re.subn(rf"\b{re.escape(old)}\b", new, changed)
        if count < 2:
            raise ValueError(f"Missing use of {old}")
    if changed == original:
        raise ValueError(f"Empty change in {pair['id']}")
    return {"files": {fixture["path"]: changed}}


def _paths(version):
    if version == 1:
        return DATA, BASELINE
    if version == 2:
        return DATA_V2, BASELINE_V2
    if version == 3:
        return DATA_V3, BASELINE_V3
    if version == 4:
        return DATA_V4, BASELINE_V4
    raise ValueError("Unknown generalization version")


def load_groups(version=1):
    path, _ = _paths(version)
    text = path.read_text(encoding="utf-8")
    data = json.loads(text)
    if data.pop("version") != version or set(data) != set(SUITES):
        raise ValueError("Invalid generalization dataset")
    groups = {name: [] for name in SUITES}
    seen = set()
    for suite in SUITES:
        for group in data[suite]:
            symbol, lang = group["class"], group["language"]
            if not re.fullmatch(r"[A-Z][A-Za-z0-9]+", symbol) or lang not in LANGUAGES:
                raise ValueError("Invalid fixture name or language")
            prefix = {"java": "src/main/java", "go": "internal/sample"}.get(lang, "src")
            fixture = {**group, "path": f"{prefix}/{symbol}.{lang}", "text": "\n".join(group["source"]) + "\n"}
            cases = []
            for pair in fixture.pop("pairs"):
                key = pair["id"]
                if key in seen or not re.fullmatch(r"[a-z0-9-]+", key) or not pair["basis"].strip():
                    raise ValueError(f"Invalid or duplicate pair: {key}")
                if version >= 3 and pair.get("cohort") not in {"transfer", "extension"}:
                    raise ValueError(f"Invalid cohort: {key}")
                if type(pair["violation"]) is not type(pair["compatible"]):
                    raise ValueError(f"Mixed input formats: {key}")
                seen.add(key)
                for variant in ("violation", "compatible"):
                    inputs = _input(suite, fixture, pair, variant, version)
                    cases.append({"id": f"{key}/{variant}", "pair": key, "risk": variant == "violation",
                                  "basis": pair["basis"], "input": inputs})
                    if version >= 3:
                        cases[-1]["cohort"] = pair["cohort"]
                if cases[-1]["input"] == cases[-2]["input"]:
                    raise ValueError(f"Identical pair inputs: {key}")
            if not cases:
                raise ValueError(f"Empty fixture: {symbol}")
            groups[suite].append((fixture, cases))
        if not groups[suite]:
            raise ValueError(f"Empty suite: {suite}")
    return groups, hashlib.sha256(text.encode()).hexdigest()


def quality(risk, actual, advisory):
    """Order signals for the same case. Neither an abstention nor a link flags a risk."""
    if actual not in ASSESSED | ABSTENTIONS or (advisory is not None and advisory not in ADVISORIES):
        raise ValueError(f"Unknown outcome: {actual}, {advisory}")
    alert = actual in ALERTS
    if risk:
        if alert:
            return 3
        if advisory in ADVISORIES:
            return 2
        return 0 if actual in {"passed", "supported"} else 1
    if alert:
        return 0
    if advisory in ADVISORIES:
        return 1
    return 3 if actual in ASSESSED else 2


def paired_metrics(rows):
    """Require a decisive, alarm-free control to credit discrimination of a pair."""
    positives = {r["pair"]: r for r in rows if r["risk"]}
    controls = {r["pair"]: r for r in rows if not r["risk"]}
    if not positives or positives.keys() != controls.keys() or len(positives) * 2 != len(rows):
        raise ValueError("Each pair must contain exactly one violation and one compatible control")

    def score(row):
        return quality(row["risk"], row["actual"], row["advisory"])

    def separated(threshold):
        return sum(score(r) >= threshold and score(controls[pair]) == 3 for pair, r in positives.items())

    misses = [key for key, row in positives.items() if score(row) < 2]
    return {
        "pairs": len(positives), "separated": separated(3), "separated_with_advisories": separated(2),
        "missed_with_advisories": misses,
        "missed_despite_assessment": [key for key in misses if positives[key]["actual"] in ASSESSED],
        "false_alarms": [key for key, row in controls.items() if score(row) < 2],
        "inconclusive_controls": [key for key, row in controls.items() if score(row) == 2],
    }


def compare(rows, digest, version=1):
    _, path = _paths(version)
    baseline = json.loads(path.read_text(encoding="utf-8"))
    if (baseline["dataset_sha256"] != digest or len(baseline["outcomes"]) != len(rows)
            or set(baseline["outcomes"]) != {r["id"] for r in rows}):
        raise ValueError("Generalization cases differ from the frozen baseline. Version new inputs separately.")
    changes = {"regressions": [], "improvements": [], "other_changes": []}
    for row in rows:
        key = row["id"]
        old = baseline["outcomes"][key]
        new = [row["actual"], row["advisory"]]
        if old != new:
            delta = quality(row["risk"], *new) - quality(row["risk"], *old)
            kind = "regressions" if delta < 0 else "improvements" if delta > 0 else "other_changes"
            changes[kind].append(key)
    return {"revision": baseline["revision"], **changes}
