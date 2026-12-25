"""Benchmark scoring counts abstentions and keeps labels separate from expected outcomes."""
from __future__ import annotations

import json
import unittest

from scripts.benchmark import CASES, metrics


class BenchmarkTests(unittest.TestCase):
    def test_abstention_on_a_real_risk_counts_as_a_miss(self):
        results = [
            {"id": "direct", "risk": True, "actual": "blocked", "expected": "blocked"},
            {"id": "indirect", "risk": True, "actual": "not_assessed", "expected": "not_assessed"},
            {"id": "false-alarm", "risk": False, "actual": "blocked", "expected": "passed"},
            {"id": "normal", "risk": False, "actual": "passed", "expected": "passed"},
            {"id": "unclear", "risk": None, "actual": "review", "expected": "review"},
        ]
        report = metrics(results)
        self.assertEqual(report["coverage"], 0.6)
        self.assertEqual(report["recall"], 0.5)
        self.assertEqual(report["precision"], 0.5)
        self.assertEqual(report["false_positive_rate"], 0.5)
        self.assertEqual(report["missed_risks"], 1)
        self.assertEqual(report["unexpected"], ["false-alarm"])
        self.assertIsNone(metrics(results[-1:])["precision"])

    def test_versioned_dataset_retains_positive_negative_and_unassessed_cases(self):
        data = json.loads(CASES.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 2)
        for suite, count in (("drafts", 14), ("pull_requests", 13), ("symbols", 6)):
            cases = data[suite]
            self.assertEqual(len(cases), count)
            self.assertEqual(len({c["id"] for c in cases}), count)
            for label in (True, False):
                self.assertTrue(any(case["risk"] is label for case in cases))
        self.assertTrue(any(case["risk"] and case["expected"] == "not_assessed" for case in data["pull_requests"]))

    def test_v2_preserves_fixtures_and_risk_labels(self):
        v1 = json.loads(CASES.with_name("cases.json").read_text(encoding="utf-8"))
        v2 = json.loads(CASES.read_text(encoding="utf-8"))
        self.assertEqual(v1.pop("version"), 1)
        self.assertEqual(v2.pop("version"), 2)
        changed = set()
        for suite in v1:
            for before, after in zip(v1[suite], v2[suite], strict=True):
                if before.pop("expected") != after.pop("expected"):
                    changed.add((suite, after["id"]))
        self.assertEqual(v1, v2)
        self.assertEqual(changed, {("drafts", "negation"), ("pull_requests", "expression"),
                                   ("pull_requests", "valid-sum"), ("pull_requests", "mixed")})
