"""Integration checks for local Python limit evidence, without running repository code."""
import tempfile
import unittest
from pathlib import Path

from contractmesh.engine.bootstrap_draft import bootstrap_draft
from contractmesh.engine.bootstrap_suggest import suggest_bootstrap
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import load_index

CODE = """MAX_ROWS = 40

class Page:
    def take(self, n):
        return min(n, MAX_ROWS)
"""
TEST = """from page import Page

class TestPage:
    def test_limit(self):
        page = Page()
        self.assertEqual(page.take(40), 40)
        self.assertEqual(page.take(41), 40)
"""


class PythonBootstrapTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.put("contractmesh.yml", """name: sample
repos:
  - name: service
    path: api
index:
  mode: allowlist
  include:
    - service:src/**
    - service:tests/**
    - service:page.py
""")

    def put(self, path, content):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def group(self, test=TEST, code=CODE, folder="tests"):
        self.put("api/src/page.py", code)
        self.put(f"api/{folder}/test_page.py", test)
        sync_index(self.root, quiet=True, force=True)
        manifest, local = load_index(self.root)
        report = suggest_bootstrap(self.root, manifest, local=local)
        return next(g for g in report["review_groups"] if g["path"] == "api/src/page.py")

    def test_mirrored_and_sibling_calls_preserve_boundary_lines(self):
        for folder in ("tests", "src"):
            for style in ("direct", "same", "distinct"):
                test = TEST
                if style != "direct":
                    for size in (40, 41):
                        name = "result" if style == "same" else f"result{size}"
                        test = test.replace(f"self.assertEqual(page.take({size}), 40)",
                                            f"{name} = page.take({size})\n        self.assertEqual({name}, 40)")
                with self.subTest(folder=folder, style=style):
                    group = self.group(test, folder=folder)
                    link, = group["bound_links"]
                    self.assertEqual((link["symbol"], link["usage_lines"]), ("MAX_ROWS", [5]))
                    refs = link["test_references"]
                    self.assertEqual([r["argument"] for r in refs], [40, 41])
                    self.assertEqual([r["line"] for r in refs], [6, 7] if style == "direct" else [7, 9])
                    packet = bootstrap_draft(self.root, group["id"])
                    self.assertEqual(packet["sources_consulted"][1]["path"], f"api/{folder}/test_page.py")
            (self.root / "api" / folder / "test_page.py").unlink()

    def test_ambiguous_or_unrelated_calls_do_not_supply_bound_references(self):
        for test in (TEST.replace("from page", "from other"), TEST.replace(".take", ".skip"),
                     TEST.replace("page = Page()", "page = Page()\n        page = Other()"),
                     TEST.replace("Page()", "Other()"), TEST.replace("page.take", "other.take")):
            with self.subTest(test=test):
                self.assertFalse(self.group(test)["bound_links"][0]["test_references"])
        for duplicate in (CODE, "class Page:\n    def take(self, n): return n\n"):
            self.put("api/page.py", duplicate)
            self.assertFalse(self.group()["bound_links"][0]["test_references"])

    def test_plain_assert_and_alias_link_only_the_matching_method(self):
        test = TEST.replace("import Page", "import Page as Paging").replace("Page()", "Paging()")
        test = test.replace("self.assertEqual(page.take(40), 40)", "assert 40 == page.take(40)")
        test = test.replace("page.take(41)", "page.other(41)")
        link, = self.group(test)["bound_links"]
        ref, = link["test_references"]
        self.assertEqual((ref["line"], ref["argument"], ref["method"]), (6, 40, "Page.take"))

    def test_scenarios_require_supported_expression_and_citations(self):
        for code, expected, cite, outcome in (
            (CODE, 40, True, "supported"),
            (CODE.replace("n, MAX_ROWS", "MAX_ROWS, n"), 41, True, "contradicted"),
            (CODE, 40, False, "insufficient_evidence"),
            ("from custom import min\n" + CODE, 40, True, "insufficient_evidence"),
        ):
            with self.subTest(code=code, expected=expected, cite=cite):
                group = self.group(code=code)
                packet = bootstrap_draft(self.root, group["id"])
                offset = int(code.startswith("from"))
                citations = [f"S1:{i + offset}" for i in ([1, 4, 5] if cite else [4, 5])]
                if offset:
                    self.assertFalse(group["bound_links"])
                else:
                    citations.append("S2:7")
                rule = {"scenario": {"method": "take", "arguments": {"n": 41}, "expected": expected},
                        "citations": citations}
                proposal = dict(packet["proposal_template"], title="Page size", rules=[rule])
                result = bootstrap_draft(self.root, group["id"], proposal=proposal)
                self.assertEqual(result["verification"]["rules"][0]["status"], outcome)
                self.assertFalse(result["tests_executed"])
                self.assertEqual(result["status"], "draft")
