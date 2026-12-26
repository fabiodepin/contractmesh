"""The generalization suite keeps independent labels, observations and paired scoring."""
from __future__ import annotations

import hashlib
import json
import unittest
from unittest.mock import patch

from scripts import benchmark
from scripts import benchmark_generalization as challenge


def row(pair, risk, actual, advisory=None):
    suffix = "violation" if risk else "compatible"
    return {"id": f"{pair}/{suffix}", "pair": pair, "risk": risk, "actual": actual, "advisory": advisory}


class GeneralizationTests(unittest.TestCase):
    def test_v3_freezes_an_independent_set_and_its_first_measurement(self):
        groups, digest = challenge.load_groups(3)
        baseline = json.loads(challenge.BASELINE_V3.read_text(encoding="utf-8"))
        self.assertEqual((digest, baseline["revision"]), (baseline["dataset_sha256"], "cd0d41a"))
        frozen = challenge.BASELINE_V3.read_text(encoding="utf-8").encode()
        self.assertEqual(hashlib.sha256(frozen).hexdigest(),
                         "675bf3a5d78b9db6ec4487f82f46b2fdf37df2154f32558ac016027568734a5c")
        # Pin the rendered changes as well as the raw input. Templates affect spec paths and text.
        rendered = json.dumps(groups, sort_keys=True).encode()
        self.assertEqual(hashlib.sha256(rendered).hexdigest(),
                         "011bc76b6653721c5c23d7546252bf561873f643cb6e56b4c8352cd7f5beccf1")
        old = [challenge.load_groups(version)[0] for version in (1, 2)]
        prior = [(f, c) for dataset in old for suite in dataset.values() for f, cases in suite for c in cases]
        history = json.loads(benchmark.CASES.read_text(encoding="utf-8"))
        ids = {case["pair"] for _, case in prior}
        ids.update(c["id"] for suite in challenge.SUITES for c in history[suite])
        rows = []
        for name, per_cohort in (("drafts", 7), ("pull_requests", 8), ("symbols", 5)):
            counts = {"transfer": 0, "extension": 0}
            for fixture, cases in groups[name]:
                self.assertNotIn(fixture["class"], {f["class"] for f, _ in prior})
                for case in cases:
                    self.assertNotIn(case["pair"], ids)
                    self.assertNotIn(case["input"], [old_case["input"] for _, old_case in prior])
                    counts[case["cohort"]] += 1
                    rows.append(row(case["pair"], case["risk"], *baseline["outcomes"][case["id"]]))
            self.assertEqual(counts, dict.fromkeys(counts, 2 * per_cohort))
        self.assertEqual(challenge.compare(rows, digest, 3), {
            "revision": "cd0d41a", "regressions": [], "improvements": [], "other_changes": [],
        })
        for version in (1, 2):
            with self.assertRaisesRegex(ValueError, "baseline"):
                challenge.compare(rows, digest, version)
        scores = benchmark.metrics(rows, paired=True)
        self.assertEqual((scores["assessed"], scores["flagged_risks"]), (42, 10))
        self.assertEqual(scores["with_advisories"]["flagged_risks"], 13)
        self.assertEqual(scores["paired"]["separated_with_advisories"], 10)
        self.assertEqual(len(scores["paired"]["missed_despite_assessment"]), 11)
        self.assertEqual(len(scores["paired"]["inconclusive_controls"]), 19)
        self.assertEqual(scores["paired"]["false_alarms"], [])

    def test_v3_cohorts_are_reporting_only_and_have_both_controls(self):
        def abstain(root, inputs, fixture):
            self.assertNotIn("pairs", fixture)
            for case in inputs:
                self.assertFalse({"cohort", "basis", "risk", "expected", "advisory"} & case.keys())
                self.assertNotIn("/", case["id"])
                yield "not_assessed", None, {}

        with patch.dict(benchmark.SUITES, dict.fromkeys(challenge.SUITES, abstain)):
            report = benchmark.measure_generalization(3)
        self.assertEqual(report["version"], 3)
        self.assertEqual({k: v["paired"]["pairs"] for k, v in report["by_cohort"].items()},
                         {"transfer": 20, "extension": 20})
        self.assertEqual({k: v["labeled_risks"] for k, v in report["by_input"].items()},
                         {"Java": 12, "TypeScript": 9, "Python": 7, "Go": 6, "Specifications": 6})
        proposals = [r for r in report["suites"]["pull_requests"]["results"] if r["input_kind"] == "Specifications"]
        for prefix in ("specs/", ".kiro/", "openspec/"):
            self.assertEqual(sum(r["source"].startswith(prefix) for r in proposals), 4)
        with patch.object(benchmark, "measure_generalization", return_value=report) as run, \
                patch("sys.argv", ["benchmark", "--dataset", "generalization-v3"]), patch("builtins.print"):
            self.assertEqual(benchmark.main(), 1)
            run.assert_called_once_with(3)

    def test_v3_rejects_missing_or_invalid_cohorts(self):
        data = json.loads(challenge.DATA_V3.read_text(encoding="utf-8"))
        pair = data["drafts"][0]["pairs"][0]
        for missing in (True, False):
            if missing:
                del pair["cohort"]
            else:
                pair["cohort"] = "unexpected"
            with patch.object(challenge, "DATA_V3") as path:
                path.read_text.return_value = json.dumps(data)
                with self.assertRaisesRegex(ValueError, "cohort"):
                    challenge.load_groups(3)

    def test_v2_freezes_fresh_pairs_and_the_files_supplied_to_the_engine(self):
        groups, digest = challenge.load_groups(2)
        baseline = json.loads(challenge.BASELINE_V2.read_text(encoding="utf-8"))
        self.assertEqual((digest, baseline["revision"]), (baseline["dataset_sha256"], "e7f9915"))
        # Include the rendered proposals, refactors and paths, which depend on the runner too.
        rendered = json.dumps(groups, sort_keys=True).encode()
        self.assertEqual(hashlib.sha256(rendered).hexdigest(),
                         "0991df098261653276faa75b1f2bc7c3b567e60349baef34642a60fc850f9fda")
        v1, _ = challenge.load_groups()
        old_pairs = {c["pair"] for fixtures in v1.values() for _, cases in fixtures for c in cases}
        old_sources = {f["path"] for fixtures in v1.values() for f, _ in fixtures}
        historical = json.loads(benchmark.CASES.read_text(encoding="utf-8"))
        rows = []
        for suite, count in (("drafts", 14), ("pull_requests", 16), ("symbols", 10)):
            pairs = set()
            for fixture, cases in groups[suite]:
                self.assertNotIn(fixture["path"], old_sources)
                for case in cases:
                    pairs.add(case["pair"])
                    self.assertFalse({"risk", "basis", "actual", "advisory", "expected"} & case["input"].keys())
                    rows.append(row(case["pair"], case["risk"], *baseline["outcomes"][case["id"]]))
            self.assertEqual(len(pairs), count)
            self.assertTrue(pairs.isdisjoint(old_pairs))
            self.assertTrue(pairs.isdisjoint(case["id"] for case in historical[suite]))
        self.assertEqual(challenge.compare(rows, digest, 2)["regressions"], [])
        with self.assertRaisesRegex(ValueError, "baseline"):
            challenge.compare(rows, digest, 1)
        with self.assertRaisesRegex(ValueError, "baseline"):
            challenge.compare(rows, "modified", 2)
        with self.assertRaisesRegex(ValueError, "version"):
            challenge.load_groups(4)
        scores = benchmark.metrics(rows, paired=True)
        self.assertEqual((scores["assessed"], scores["flagged_risks"]), (48, 15))
        self.assertEqual(scores["with_advisories"]["flagged_risks"], 17)
        self.assertEqual(scores["paired"]["separated_with_advisories"], 15)
        self.assertEqual(len(scores["paired"]["missed_despite_assessment"]), 9)
        self.assertEqual(len(scores["paired"]["inconclusive_controls"]), 16)
        self.assertEqual(scores["paired"]["false_alarms"], [])

    def test_v2_counts_proposals_separately_without_exposing_labels(self):
        def abstain(root, inputs, fixture):
            for case in inputs:
                self.assertFalse({"basis", "risk", "expected", "advisory"} & case.keys())
                self.assertNotIn("/", case["id"])
                yield "not_assessed", None, {}

        with patch.dict(benchmark.SUITES, dict.fromkeys(challenge.SUITES, abstain)):
            report = benchmark.measure_generalization(2)
        self.assertEqual(report["version"], 2)
        self.assertEqual(report["overall"]["cases"], 80)
        self.assertEqual({k: v["labeled_risks"] for k, v in report["by_input"].items()},
                         {"Java": 12, "TypeScript": 9, "Python": 7, "Go": 6, "Specifications": 6})
        prs = report["suites"]["pull_requests"]["results"]
        paths = [r["source"] for r in prs if r["input_kind"] == "Specifications"]
        for prefix in ("specs/", ".kiro/", "openspec/"):
            self.assertEqual(sum(p.startswith(prefix) for p in paths), 4)
        self.assertTrue(report["comparison"]["regressions"])
        with patch.object(benchmark, "measure_generalization", return_value=report) as run, \
                patch("sys.argv", ["benchmark", "--dataset", "generalization-v2"]), patch("builtins.print"):
            self.assertEqual(benchmark.main(), 1)
            run.assert_called_once_with(2)

    def test_frozen_inputs_and_independent_baseline(self):
        groups, digest = challenge.load_groups()
        historical = json.loads(benchmark.CASES.read_text(encoding="utf-8"))
        baseline = json.loads(challenge.BASELINE.read_text(encoding="utf-8"))
        self.assertEqual(baseline["dataset_sha256"], digest)
        self.assertEqual(baseline["revision"], "6394750")
        rows = []
        for suite, count in (("drafts", 14), ("pull_requests", 16), ("symbols", 10)):
            cases = [c for _, group in groups[suite] for c in group]
            self.assertEqual(len(cases), count * 2)
            self.assertTrue({c["pair"] for c in cases}.isdisjoint(c["id"] for c in historical[suite]))
            for c in cases:
                self.assertFalse({"expected", "actual", "advisory"} & c.keys())
                self.assertFalse({"risk", "basis", "id", "pair"} & c["input"].keys())
                rows.append(row(c["pair"], c["risk"], *baseline["outcomes"][c["id"]]))
        self.assertEqual(len(rows), len({r["id"] for r in rows}))
        self.assertEqual(challenge.compare(rows, digest)["regressions"], [])
        scores = benchmark.metrics(rows, paired=True)
        self.assertEqual((scores["assessed"], scores["flagged_risks"]), (51, 19))
        self.assertEqual(scores["with_advisories"]["flagged_risks"], 21)
        self.assertEqual(scores["paired"]["separated_with_advisories"], 18)
        self.assertEqual(len(scores["paired"]["missed_despite_assessment"]), 7)
        self.assertEqual(scores["paired"]["false_alarms"], [])
        with self.assertRaisesRegex(ValueError, "baseline"):
            challenge.compare(rows, "edited")
        with self.assertRaisesRegex(ValueError, "baseline"):
            challenge.compare(rows[1:], digest)

    def test_source_and_proposal_changes_are_isolated(self):
        groups, _ = challenge.load_groups()
        by_id = {c["id"]: c["input"]["files"] for _, cases in groups["pull_requests"] for c in cases}
        for variant, value in (("violation", "112"), ("compatible", "88")):
            files = by_id[f"queue-rename-and-refactor/{variant}"]
            source = files["src/QueueService.py"]
            self.assertNotIn("MAX_ITEMS", source)
            self.assertIn(f"QUEUE_CAP = {value}", source)
            self.assertIn("limit = QUEUE_CAP", source)
            compile(source, "QueueService.py", "exec")
            for key, provider in (("export-request-response", "spec-kit"), ("export-old-requirement", "openspec"),
                                  ("label-proposal-pt", "kiro")):
                path, = by_id[f"{key}/{variant}"]
                self.assertEqual(path, challenge.PROVIDERS[provider][0])
                self.assertIn("APP-CONTRACT-001", by_id[f"{key}/{variant}"][path])

    def test_reject_invalid_fixtures_before_running_the_engine(self):
        for changes in ({"id": "parcel-exception"}, {"lines": [0]}, {"lines": [999]}, {"basis": ""},
                        {"violation": "grams < 12 triggers IllegalArgumentException"}):
            data = json.loads(challenge.DATA.read_text(encoding="utf-8"))
            data["drafts"][0]["pairs"][0].update(changes)
            with self.subTest(changes=changes), patch.object(challenge, "DATA") as path:
                path.read_text.return_value = json.dumps(data)
                with self.assertRaises(ValueError):
                    challenge.load_groups()

    def test_pairs_require_a_specific_signal_and_a_conclusive_control(self):
        rows = [
            row("clean", True, "blocked"), row("clean", False, "passed"),
            row("review", True, "blocked"), row("review", False, "review"),
            row("tip", True, "review", "rename_conflict"), row("tip", False, "passed"),
            row("both", True, "blocked"), row("both", False, "review", "rename_conflict"),
            row("silent", True, "linked"), row("silent", False, "linked"),
            row("unknown", True, "not_assessed"), row("unknown", False, "passed"),
        ]
        scores = benchmark.metrics(rows, paired=True)
        pairs = scores["paired"]
        self.assertEqual((pairs["separated"], pairs["separated_with_advisories"]), (1, 2))
        self.assertEqual(pairs["false_alarms"], ["both"])
        self.assertEqual(pairs["inconclusive_controls"], ["review"])
        self.assertEqual(pairs["missed_with_advisories"], ["silent", "unknown"])
        self.assertEqual(pairs["missed_despite_assessment"], ["silent"])
        self.assertEqual(scores["with_advisories"]["precision"], 0.8)
        self.assertEqual(scores["with_advisories"]["false_positive_rate"], 0.1667)
        for bad in ([], rows[:-1], rows + rows[:2], [row("clean", True, "error"), rows[1]]):
            with self.assertRaises(ValueError):
                challenge.paired_metrics(bad)

    def test_improvements_cannot_offset_regressions(self):
        previous = {"revision": "base", "dataset_sha256": "v1", "outcomes": {
            "a/violation": ["blocked", None], "a/compatible": ["review", None],
            "b/violation": ["review", "rename_conflict"], "b/compatible": ["passed", None],
        }}
        rows = [row("a", True, "review", "rename_conflict"), row("a", False, "passed"),
                row("b", True, "blocked"), row("b", False, "review", "rename_conflict")]
        with patch.object(challenge, "BASELINE") as path:
            path.read_text.return_value = json.dumps(previous)
            changes = challenge.compare(rows, "v1")
        self.assertEqual(changes["improvements"], ["a/compatible", "b/violation"])
        self.assertEqual(changes["regressions"], ["a/violation", "b/compatible"])
        with patch.object(benchmark, "measure_generalization", return_value={"comparison": changes}), \
                patch("sys.argv", ["benchmark", "--dataset", "generalization", "--json"]), patch("builtins.print"):
            self.assertEqual(benchmark.main(), 1)
