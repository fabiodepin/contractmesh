"""Explain PR coverage without counting links or review requests as executed checks."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path

from .spec_conflicts import constraints, is_authority

CODE_SUFFIXES = (".java", ".kt", ".go", ".py", ".js", ".jsx", ".ts", ".tsx", ".php", ".vue")
_TEST = re.compile(r"(?:^|/)(?:test|tests|__tests__|testdata|fixtures)/|(?:_test|\.test|\.spec|Tests?)\.\w+$")
_CONSTANT = re.compile(r"`([A-Z][A-Z0-9_]+)`")


def is_test_path(path: str) -> bool:
    return bool(_TEST.search(path))


class DecisionIndex:
    """Relationships and destination bounds for the current snapshot only."""

    def __init__(self, root: Path, documents: list[dict]):
        self.root = root
        self.documents = {d["id"]: d for d in documents if d["kind"] in {"contract", "adr"}}
        self.anchors = defaultdict(set)
        self.links = defaultdict(set)
        self.repos = {}
        self.texts = {}
        self._bounds = {}
        self.changed_limits = {}
        self.local = {}
        self.missing = {}
        for doc in documents:
            if doc["kind"] == "code_anchor":
                path = doc["path"]
                self.anchors[path].add(doc.get("symbol"))
                self.repos[path] = doc.get("repo")
                self.links[path].update(self.documents.keys() & set(doc.get("related_doc_ids", [])))

    def text(self, key):
        if key not in self.texts:
            self.texts[key] = (self.root / self.documents[key]["path"]).read_text(encoding="utf-8", errors="replace")
        return self.texts[key]

    def bounds(self, key):
        if key not in self._bounds:
            self._bounds[key] = [(rule, src, _CONSTANT.findall(src["text"]))
                                 for rule, src in constraints(self.text(key))
                                 if rule.rule in {"upper_bound", "lower_bound"}]
        return self._bounds[key]

    def explain(self, path, snapshot):
        if path in snapshot.decision_changes:
            return {"reason": "decision_change"}
        if not path.endswith(CODE_SUFFIXES):
            return {"reason": "unsupported_file_type"}
        if is_test_path(path):
            return {"reason": "test_file"}
        if path not in snapshot.previous_code:
            return {"reason": "no_baseline_source" if (self.root / path).is_file() else "no_head_source"}
        if not self.anchors.get(path):
            if local := self.local.get(path):
                refs = local["references"]
                partial = sorted({r["path"] for r in refs if r["trust_level"] == "partial"})
                active = {r["doc_id"] for r in refs if r["trust_level"] != "partial"}
                reason = "local_reference" if active else "partial_decision" if partial else "no_linked_decision"
                return {"reason": reason, "anchor_source": "pull_request", "anchor_reason": local["reason"],
                        "linked_decisions": len(active) + len(partial), "eligible_decisions": len(active),
                        "partial_decisions": partial}
            return {"reason": "no_code_anchor", "anchor_reason": self.missing.get(path, "not_indexed")}
        keys = sorted(self.links[path])
        if not keys:
            return {"reason": "no_linked_decision"}
        eligible = [key for key in keys if is_authority(self.documents[key])]
        partial = [key for key in keys if self.documents[key].get("trust_level") == "partial"]
        details = {"linked_decisions": len(keys), "eligible_decisions": len(eligible)}
        if partial:
            details["partial_decisions"] = [self.documents[k]["path"] for k in partial]
        if not eligible:
            return {"reason": "partial_decision" if partial else "no_active_decision", **details}
        bounds = [names for key in eligible for _, _, names in self.bounds(key)]
        names = {tokens[0] for tokens in bounds if len(tokens) == 1}
        changed = self.changed_limits.get(path, set())
        details.update(bounds=len(bounds), named_fields=len(names), changed_limits=len(changed))
        if not bounds:
            reason = "no_recognized_bound"
        elif not names:
            reason = "no_comparable_field"
        elif not changed:
            reason = "no_changed_limit"
        elif not names.intersection(changed):
            reason = "unmatched_limit"
        else:
            reason = "incompatible_binding"
        return {"reason": reason, **details}

    def annotate(self, snapshot, coverage):
        # Resolve the fallback only after all obligations and spec checks have merged.
        for row in coverage["paths"]:
            if row["gaps"] == [{"reason": "no_applicable_check"}]:
                row["gaps"] = [self.explain(row["path"], snapshot)]
        coverage["gap_counts"] = dict(Counter(g["reason"] for row in coverage["paths"] for g in row["gaps"]))
        coverage["excluded_by_reason"] = snapshot.excluded_by_reason
