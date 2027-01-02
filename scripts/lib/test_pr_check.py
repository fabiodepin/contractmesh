"""Exercise the PR entry point using committed trees instead of the working copy."""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
from pathlib import Path

from contractmesh.cli.main import main
from contractmesh.engine.check_coverage import CheckCoverage
from contractmesh.engine.limit_renames import infer_rename
from contractmesh.engine.limit_values import inlined_java_limit
from contractmesh.engine.pr_check import _code_limits, _literals, check_pull_request
from contractmesh.engine.pr_report import markdown_report
from contractmesh.paths import templates_dir


CODE = "src/example.py"
RULE = "docs/contracts/example-contract.md"
SPEC = "specs/001-delivery/spec.md"
PAGE = "src/pages/Delivery.tsx"
SIDECAR = "docs/contracts/APP-CONTRACT-001.obligations.yml"
OBLIGATION = """obligations:
  - id: shell
    revision: 1
    applies_when:
      paths:
        - src/pages/**
    check:
      type: reference
      requires:
        - src/Shell.tsx
    severity: block
    evidence_mode: structural
"""


class InlineLimitTests(unittest.TestCase):
    def test_verify_upper_and_lower_direction_and_reject_unrelated_changes(self):
        path = "Fetch.java"
        original = ("class Fetch {\n    private static final int MIN_COUNT = 16;\n"
                    "    int fetch(int count) {\n        return Math.max(count, MIN_COUNT);\n    }\n}\n")

        def change(source, value="8"):
            updated = source.replace("count, MIN_COUNT", "count, " + value)
            return inlined_java_limit(path, source, updated, _literals(path, source))

        item = change(original)
        self.assertEqual((item["rule"], item["value"]), ("lower_bound", 8))
        for source in (
            "import other.Math;\n" + original,
            original.replace("static final", "static"),
            original.replace("int count", "int other"),
            original.replace("int fetch", "int copy = MIN_COUNT;\n    int fetch"),
            original.replace("return", "/* return").replace("COUNT);", "COUNT); */"),
            original.replace("int fetch", "Object Math;\n    int fetch"),
        ):
            with self.subTest(source=source):
                self.assertIsNone(change(source))
        for token in ("16", "count", "1_000_000_000", "08", "8L + 10", "Other.MIN_COUNT"):
            with self.subTest(token=token):
                self.assertIsNone(change(original, token))

    def test_removed_java_field_requires_a_unique_unchanged_read_site(self):
        path = "Fetch.java"
        field = "    private static final int MAX_COUNT = 40;\n"
        before = ("class Fetch {\n" + field + "    int read(int count, boolean enabled) {\n"
                  "        return Math.min(count, MAX_COUNT);\n    }\n}\n")

        def inline(source, literal="0x29"):
            return source.replace(field, "").replace(", MAX_COUNT);", f", {literal});")

        def check(source, after):
            return inlined_java_limit(path, source, after, _literals(path, source))

        hit = check(before, inline(before))
        self.assertEqual((hit["owner"], hit["method"], hit["value"]), ("Fetch", "read", 41))
        self.assertEqual((hit["declaration_line"], hit["baseline_line"], hit["line"]), (2, 4, 3))
        for head in (inline(before, "bad"), inline(before, "41 + 1"), inline(before, "0xFFFFFFFF"),
                     inline(before).replace("count,", "other,"), inline(before).replace("read", "fetch"),
                     inline(before).replace("min(", "max("), inline(before).replace("int count", "long count")):
            with self.subTest(head=head):
                self.assertIsNone(check(before, head))
        for source in (before.replace("boolean enabled", "int extra"),
                       before.replace("boolean enabled", "boolean MAX_COUNT"),
                       before.replace("int read", "int copy() { return MAX_COUNT; }\n    int read"),
                       before.replace("int read", "int read(int n) { return n; }\n    int read"),
                       before.replace("int read", "Object Math;\n    int read"),
                       before.replace("count, MAX_COUNT", "other, MAX_COUNT"),
                       "import custom.*;\n" + before):
            with self.subTest(source=source):
                self.assertIsNone(check(source, inline(source)))


class EnforcementTests(unittest.TestCase):
    PY = ("MAX_COUNT = 40\nclass PageService:\n"
          "    def take(self, size: int):\n        return min(size, MAX_COUNT)\n")
    TS = ("export const MAX_COUNT = 40;\nexport class PageService {\n"
          "  take(size: number) {\n    return Math.min(size, MAX_COUNT);\n  }\n}\n")
    GO = ("package app\nconst MAX_COUNT = 40\ntype PageService struct{}\n"
          "func (s PageService) Take(size int) int {\n    if size > MAX_COUNT {\n"
          "        return MAX_COUNT\n    }\n    return size\n}\n")

    def check(self, before, after, *, symbol="PageService", trust="confirmed", rule="Maximum 40", context=""):
        path = "src.go" if before.startswith("package app") else "src.ts"
        if "static final" in before:
            path = "src.java"
        if "class PageService:" in before:
            path = "src.py"
        docs = [{"kind": "code_anchor", "id": "anchor", "path": path, "symbol": symbol,
                 "related_doc_ids": ["contract"]},
                {"kind": "contract", "id": "contract", "path": "rule.md", "trust_level": trust}]
        coverage = CheckCoverage([path])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / path).write_text(after)
            (root / "rule.md").write_text(f"| `items` | {rule} (`MAX_COUNT`) |\n" + context)
            _, _, checks = _code_limits(root, docs, {path: before}, coverage)
        return checks, coverage.report()["paths"][0]["gaps"]

    JAVA = ("package example;\npublic final class PageService {\n"
            "    static final int MAX_COUNT = 40;\n    public int take(int size) {\n"
            "        return Math.min(size, MAX_COUNT);\n    }\n}\n")

    def test_java_compute_the_effective_return_with_bounded_decimal_offsets(self):
        for expr, cap, expected in (
            ("Math.min(size, MAX_COUNT) + 3", 38, 41),
            ("Math.min(size, MAX_COUNT) + 2", 38, None),
            ("Math.min(MAX_COUNT, size + 1)", 40, None),
            ("Math.min(MAX_COUNT, size + 2) + 1", 40, 41),
            ("Math.min(size /* request */, MAX_COUNT) + 4", 40, 44),
            ("Math.min(size + 1, MAX_COUNT) /* + 4 */", 40, None),
        ):
            with self.subTest(expr=expr):
                after = self.JAVA.replace("= 40", f"= {cap}").replace("Math.min(size, MAX_COUNT)", expr)
                checks, gaps = self.check(self.JAVA, after)
                self.assertFalse(gaps)
                item, = checks
                self.assertEqual((item["owner"], item["method"]), ("PageService", "take"))
                self.assertEqual(item["potential_conflict"], expected is not None)
                if expected:
                    self.assertEqual(item["counterexample"], {"input": 40, "returned": expected})
                else:
                    self.assertNotIn("counterexample", item)

    def test_java_field_initializer_can_span_several_lines(self):
        changed = self.JAVA.replace("= 40;", "= (20 +\n        /* second part */ 19);")
        self.assertEqual(self.check(self.JAVA, changed), ([], []))
        checks, gaps = self.check(self.JAVA, changed.replace("COUNT);", "COUNT) + 2;"))
        self.assertFalse(gaps)
        item, = checks
        self.assertEqual((item["baseline_line"], item["line"]), (5, 6))
        self.assertEqual(item["counterexample"], {"input": 40, "returned": 41})

    def test_java_uses_the_input_domain_from_the_bound_section(self):
        after = self.JAVA.replace("MAX_COUNT);", "MAX_COUNT) + 2;")
        for limits, witness in (("0 to 37", None), ("0 to 39", 39), ("52 to 90", 52)):
            with self.subTest(limits=limits):
                context = f"Inputs range from {limits}.\n## Other\nInputs range from 0 to 1."
                checks, gaps = self.check(self.JAVA, after, context=context)
                self.assertFalse(gaps)
                item, = checks
                self.assertEqual(item["input_range"]["line"], 2)
                self.assertEqual(item["potential_conflict"], witness is not None)
                if witness is not None:
                    self.assertEqual(item["counterexample"], {"input": witness, "returned": min(witness, 40) + 2})
        for context in ("Inputs range from 20 to 10.", "Inputs range from 0 to n.",
                        "Inputs range from 0 to 90.\nInputs range from 1 to 10."):
            checks, gaps = self.check(self.JAVA, after, context=context)
            self.assertFalse(checks)
            self.assertEqual(gaps[0]["reason"], "unsupported_enforcement")

    def test_java_cap_needs_a_unique_binding_and_a_supported_replacement(self):
        for original in (
            self.JAVA.replace("static final int", "static final long"),
            self.JAVA.replace("int take", "int read() { return MAX_COUNT; }\n    int take"),
            self.JAVA.replace("int take", "Object Math;\n    int take"),
            self.JAVA.replace("public final", "import other.Math;\npublic final"),
            self.JAVA.replace("int size", "int other"),
            self.JAVA.replace("int take", "long take"),
            self.JAVA.replace("int take", "int take(int size, int count) { return size; }\n    int take"),
        ):
            with self.subTest(original=original):
                self.assertFalse(self.check(original, original.replace("COUNT);", "COUNT) + 1;"))[0])
        for change in (
            self.JAVA.replace("= 40", "= 39").replace("COUNT);", "COUNT) + adjustment;"),
            self.JAVA.replace("COUNT);", "COUNT) + 012;"),
            self.JAVA.replace("COUNT);", "COUNT) + 1 + 2;"),
            self.JAVA.replace("return Math", "if (active) return size;\n        return Math"),
            self.JAVA.replace("int take", "int fetch"),
            self.JAVA.replace("static final int", "static final long"),
            self.JAVA.replace("public final", "import custom.Math;\npublic final"),
        ):
            with self.subTest(change=change):
                checks, gaps = self.check(self.JAVA, change)
                self.assertFalse(checks)
                self.assertEqual([g["reason"] for g in gaps], ["unsupported_enforcement"])

    def test_requires_a_linked_authority_and_an_enforced_matching_upper_bound(self):
        bypass = self.TS.replace("Math.min(size, MAX_COUNT)", "size")
        for options in ({"trust": "draft"}, {"symbol": "OtherService"}, {"rule": "Minimum 40"},
                        {"rule": "Maximum 50"}):
            with self.subTest(options=options):
                self.assertFalse(self.check(self.TS, bypass, **options)[0])
        for original in (self.TS.replace("const", "let"), "const Math = custom;\n" + self.TS,
                         self.TS.replace("return Math.min", "log(size);\n    return Math.min"),
                         self.TS.replace("Math.min", "Math.max"), self.TS.replace("size: number", "size: string"),
                         self.TS + "use(MAX_COUNT);\n", "/*\n" + self.TS + "*/\n"):
            with self.subTest(original=original):
                self.assertFalse(self.check(original, bypass)[0])
        self.assertFalse(self.check(self.TS, "// unrelated change\n" + self.TS)[0])

    def test_unknown_changed_use_does_not_prove_a_bypass_or_compliance(self):
        for source, old, replacement in (
            (self.TS, "Math.min(size, MAX_COUNT)", "Math.min(size, OTHER_CAP)"),
            (self.TS, "Math.min(size, MAX_COUNT)", "size + ' units'"),
            (self.TS, "return Math.min(size, MAX_COUNT)", "if (ready) return size"),
            (self.TS, "take(size: number)", "take(size: number, max: number)"),
            (self.GO, "size > MAX_COUNT", "size > MAX_COUNT + adjustment"),
            (self.GO, "return MAX_COUNT", "return other(size)"),
            (self.GO, "return size", "return clamp(size)"),
        ):
            with self.subTest(replacement=replacement):
                checks, gaps = self.check(source, source.replace(old, replacement))
                self.assertFalse(checks)
                self.assertEqual([g["reason"] for g in gaps], ["unsupported_enforcement"])

    def test_check_the_actual_threshold_instead_of_flagging_any_offset(self):
        for comparison, value, risk in (("> MAX_COUNT + 1", 40, True), (">= MAX_COUNT + 1", 40, False),
                                        ("> MAX_COUNT + 3", 37, False), (">= MAX_COUNT + 3", 39, True)):
            with self.subTest(comparison=comparison, value=value):
                changed = self.GO.replace("> MAX_COUNT", comparison).replace("= 40", f"= {value}")
                checks, gaps = self.check(self.GO, changed)
                self.assertFalse(gaps)
                self.assertEqual([row["potential_conflict"] for row in checks], [risk])

    def test_typescript_effective_cap_handles_each_argument_and_the_new_value(self):
        for expr, cap, conflict in (
            ("Math.min(size, MAX_COUNT + 2)", 40, True),
            ("Math.min(MAX_COUNT - 2, size)", 40, False),
            ("Math.max(0, Math.min(MAX_COUNT + 2, size))", 38, False),
            ("Math.min(size, MAX_COUNT + 3)", 38, True),
        ):
            with self.subTest(expr=expr, cap=cap):
                after = self.TS.replace("Math.min(size, MAX_COUNT)", expr).replace("= 40", f"= {cap}")
                checks, gaps = self.check(self.TS, after)
                self.assertFalse(gaps)
                item, = checks
                self.assertEqual(item["potential_conflict"], conflict)
                if conflict:
                    self.assertEqual(item["counterexample"], {"input": 41, "returned": 41})
                else:
                    self.assertNotIn("counterexample", item)

    def test_typescript_tracks_an_immutable_result_to_the_return(self):
        for target, offset, conflict in (("size", "", True), ("capped", "", False), ("capped", " + 2", True)):
            with self.subTest(target=target, offset=offset):
                body = (f"const capped: number = Math.min(MAX_COUNT{offset}, size);\n"
                        f"    // actual result\n    return {target};")
                after = self.TS.replace("return Math.min(size, MAX_COUNT);", body)
                checks, gaps = self.check(self.TS, after)
                self.assertFalse(gaps)
                item, = checks
                self.assertEqual((item["binding_line"], item["line"]), (4, 6))
                self.assertEqual(item["potential_conflict"], conflict)
                if conflict:
                    self.assertEqual(item["counterexample"], {"input": 41, "returned": 41})
                within, = self.check(self.TS, after, context="Inputs range from 0 to 40.")[0]
                self.assertFalse(within["potential_conflict"])

    def test_typescript_shadow_checks_only_the_immutable_bound_read_by_this_method(self):
        for expr, value in (("0x29", 41), ("3 * (15 - 2)", 39), ("40", 40)):
            after = self.TS.replace("    return", f"    const MAX_COUNT: number = {expr};\n    return")
            for high in (40, 60):
                with self.subTest(expr=expr, high=high):
                    checks, gaps = self.check(self.TS, after, context=f"Requests range from 0 to {high}.")
                    self.assertFalse(gaps)
                    check, = checks
                    self.assertEqual((check["binding_line"], check["line"], check["baseline_line"]), (4, 5, 4))
                    self.assertEqual((check["binding_scope"], check["binding_value"]), ("local", value))
                    self.assertEqual(check["potential_conflict"], value > 40 and high > 40)
                    if check["potential_conflict"]:
                        self.assertEqual(check["counterexample"], {"input": 41, "returned": 41})

    def test_typescript_shadow_abstains_on_ambiguity_or_a_different_method(self):
        after = self.TS.replace("    return", "    const MAX_COUNT = 49;\n    return")
        for head in (after.replace("const MAX_COUNT = 49", "let MAX_COUNT = 49"),
                     after.replace("49", "getLimit()"), after.replace("49", "MAX_COUNT + 9"),
                     after.replace("49", "'49'"), after.replace("49", "49; mutate()"),
                     after.replace("49", "49;\n    const MAX_COUNT = 52"),
                     after.replace("take(", "fetch("), after.replace("size: number", "other: number"),
                     after.replace("size, MAX_COUNT", "size, Other.MAX_COUNT"),
                     after.replace("MAX_COUNT = 40", "MAX_COUNT = 38"),
                     after.replace("const MAX_COUNT = 49", "const MAX_COUNT: string = 49"),
                     after.replace("return Math.min", "return Math.max"),
                     after.replace("    const MAX_COUNT = 49;\n    return", "    return").replace(
                         "  take", "  other() {\n    const MAX_COUNT = 49;\n  }\n  take")):
            with self.subTest(head=head):
                checks, gaps = self.check(self.TS, head)
                self.assertFalse(checks)
                self.assertTrue(gaps)

    def test_typescript_uncertain_local_or_cap_leaves_a_gap(self):
        for body in (
            "let capped = Math.min(size, MAX_COUNT);\n    return capped;",
            "const val = Math.min(size, MAX_COUNT);\n    return other;",
            "const val = Math.min(size, MAX_COUNT);\n    return val + 1;",
            "const val = Math.min(size, MAX_COUNT);\n    change(val);\n    return size;",
            "const val = Math.min(size, MAX_COUNT);\n    return\n    val;",
            "const size = Math.min(size, MAX_COUNT);\n    return size;",
            "return Math.min(size + 1, MAX_COUNT);", "return Math.min(size, MAX_COUNT + '1');",
            "return Math.min(size, MAX_COUNT + delta);", "return Math.min(size, MAX_COUNT + 2 * 3);",
            "return Math.min(size, OTHER + 1);", "return Math.min(size, MAX_COUNT + 01);",
        ):
            with self.subTest(body=body):
                after = self.TS.replace("return Math.min(size, MAX_COUNT);", body)
                checks, gaps = self.check(self.TS, after)
                self.assertFalse(checks)
                self.assertEqual([g["reason"] for g in gaps], ["unsupported_enforcement"])

    def test_counterexamples_must_fit_the_request_domain_in_the_matching_section(self):
        for before, after in (
            (self.PY, self.PY.replace("min(size, MAX_COUNT)", "size")),
            (self.TS, self.TS.replace("Math.min(size, MAX_COUNT)", "size")),
            (self.GO, self.GO.replace("size > MAX_COUNT", "size > MAX_COUNT + 1")),
            (self.JAVA, self.JAVA.replace("Math.min(size, MAX_COUNT)", "size")),
        ):
            for prefix in ("Inputs range from", "Requests are integers from", "Requests range from"):
                for high in (40, 41):
                    with self.subTest(before=before, prefix=prefix, high=high):
                        context = (f"One operation. {prefix} 0 to {high}. Other rule.\n"
                                   "## Other\nRequests range from 0 to 99.")
                        checks, gaps = self.check(before, after, context=context)
                        self.assertFalse(gaps)
                        item, = checks
                        self.assertEqual(item["input_range"], {"min": 0, "max": high, "line": 2})
                        self.assertEqual(item["potential_conflict"], high == 41)
                        self.assertEqual(item.get("counterexample"),
                                         {"input": 41, "returned": 41} if high == 41 else None)

    def test_python_direct_return_requires_an_unambiguous_original_cap(self):
        bypass = self.PY.replace("min(size, MAX_COUNT)", "size")
        for opts in ({"trust": "draft"}, {"symbol": "OtherService"},
                     {"rule": "Minimum 40"}, {"rule": "Maximum 50"}):
            with self.subTest(opts=opts):
                self.assertFalse(self.check(self.PY, bypass, **opts)[0])
        for before in (
            "from custom import min\n" + self.PY,
            "from custom import *\n" + self.PY,
            self.PY.replace("def take", "@wrapper\n    def take"),
            self.PY.replace("size: int", "size: str"),
            self.PY.replace("return min", "return custom.min"),
            self.PY.replace("return min", "return max"),
            self.PY.replace("min(size", "min(other"),
            self.PY + "log(MAX_COUNT)\n",
        ):
            with self.subTest(before=before):
                self.assertFalse(self.check(before, bypass)[0])

    def test_python_unknown_replacement_is_a_gap_even_when_the_limit_changes(self):
        lowered = self.PY.replace("= 40", "= 35")
        direct = lowered.replace("min(size, MAX_COUNT)", "size")
        for after in (
            lowered.replace("min(size, MAX_COUNT)", "adjust(size)"),
            lowered.replace("min(size, MAX_COUNT)", "min(size, MAX_COUNT) + bonus"),
            direct.replace("return size", "size = adjust(size)\n        return size"),
            direct.replace("size: int", "size: str"),
            direct.replace("def take", "@wrapper\n    def take"),
            direct.replace("def take", "def other"),
            direct.replace("return size", "return self.size"),
            direct + "    def take(self, size):\n        return 0\n",
            "from helpers import *\n" + direct,
        ):
            with self.subTest(after=after):
                checks, gaps = self.check(self.PY, after)
                self.assertFalse(checks)
                gap, = gaps
                self.assertEqual((gap["reason"], gap["method"], gap["baseline_line"]),
                                 ("unsupported_enforcement", "take", 4))
        for safe in (lowered, lowered.replace("min(size, MAX_COUNT)", "min(MAX_COUNT, size)"),
                     lowered.replace("return min", "# comment\n        return min"),
                     "MAX_COUNT = 40\n" + lowered,
                     lowered + "    def current_limit(self):\n        return MAX_COUNT\n",
                     lowered + "    def other(self, size):\n        return size\n"):
            with self.subTest(safe=safe):
                self.assertEqual(self.check(self.PY, safe), ([], []))

    def test_uncertain_request_domain_leaves_a_gap_instead_of_guessing_an_input(self):
        after = self.TS.replace("Math.min(size, MAX_COUNT)", "size")
        for context, lines in (
            ("Requests are integers from 50 to 20.", [2]),
            ("Requests range from 0 to n.", [2]),
            ("Requests range from 0 to 40 unless enabled.", [2]),
            ("Inputs range from 0 to 40.\nRequests are integers from 0 to 41.", [2, 3]),
            ("Requests range from 0 to 51. Inputs range from 0 to 36.", [2]),
        ):
            with self.subTest(context=context):
                checks, gaps = self.check(self.TS, after, context=context)
                self.assertFalse(checks)
                gap, = gaps
                self.assertEqual(gap["reason"], "unsupported_enforcement")
                self.assertEqual(gap["input_range_lines"], lines)

    def test_go_grouped_bounds_link_to_the_guard_and_keep_exact_lines(self):
        for declaration in ("MAX_COUNT int = 0o50", "MAX_COUNT = 40"):
            before = self.GO.replace("const MAX_COUNT = 40", f"const (\n    {declaration}\n)")
            for op in (">", ">="):
                with self.subTest(declaration=declaration, op=op):
                    after = before.replace("size > MAX_COUNT", f"size {op} MAX_COUNT + 1")
                    checks, gaps = self.check(before, after, context="Requests are integers from 0 to 80.")
                    self.assertFalse(gaps)
                    result, = checks
                    self.assertEqual((result["baseline_line"], result["line"]), (7, 7))
                    self.assertEqual(result["potential_conflict"], op == ">")
            unknown = before.replace("size > MAX_COUNT", "size / 2 > MAX_COUNT / 3")
            checks, gaps = self.check(before, unknown)
            self.assertFalse(checks)
            self.assertEqual([g["reason"] for g in gaps], ["unsupported_enforcement"])

    def test_unrecognized_signature_reports_only_a_changed_linked_return(self):
        before = self.JAVA.replace("int size", "int size, boolean extra")
        after = before.replace("MAX_COUNT);", "MAX_COUNT) + bonus;")
        checks, gaps = self.check(before, after)
        self.assertFalse(checks)
        gap, = gaps
        self.assertEqual((gap["name"], gap["reason"], gap["baseline_line"], gap["line"]),
                         ("MAX_COUNT", "unsupported_enforcement", 5, 5))
        for unrelated in (before.replace("size,", "size, "), before.replace("return", "// note\n        return"),
                          before.replace("Math.min", "Math.min /* note */")):
            self.assertEqual(self.check(before, unrelated)[1][0]["reason"], "no_applicable_check")
        self.assertEqual(self.check(before, after, symbol="Other")[1][0]["reason"], "no_applicable_check")

    def test_go_grouped_division_thresholds_preserve_reachability(self):
        for divisor, shift, expected in ((2, 0, True), (4, 3, False), (3, 2, False), (3, 0, True)):
            arg = f"(size + {shift})" if shift else "size"
            guard = f"{arg} / {divisor} > MAX_COUNT / {divisor}"
            after = self.GO.replace("size > MAX_COUNT", guard)
            for high in (40, 90):
                checks, gaps = self.check(self.GO, after, context=f"Requests range from 0 to {high}.")
                self.assertFalse(gaps)
                self.assertEqual(checks[0]["potential_conflict"], expected and high > 40)
        for guard in ("size / 0 > MAX_COUNT / 0", "other / 4 > MAX_COUNT / 4", "size / 4 > MAX_COUNT / 5"):
            self.assertFalse(self.check(self.GO, self.GO.replace("size > MAX_COUNT", guard))[0])

    def test_typescript_exception_must_return_the_original_argument_at_a_reachable_input(self):
        after = self.TS.replace("return Math.min(size, MAX_COUNT);",
                                "const limited = Math.min(size, MAX_COUNT);\n    return size === 74 ? size : limited;")
        for high in (73, 74):
            checks, gaps = self.check(self.TS, after, context=f"Inputs range from 0 to {high}.")
            self.assertFalse(gaps)
            self.assertEqual(checks[0].get("counterexample"), {"input": 74, "returned": 74} if high == 74 else None)
        self.assertFalse(self.check(self.TS, after.replace("74", "39"))[0][0]["potential_conflict"])
        for change in ("size == 74 ? size : limited", "size === 74 ? limited : size", "other === 74 ? size : limited"):
            self.assertFalse(self.check(self.TS, after.replace("size === 74 ? size : limited", change))[0])

    def test_java_conditional_amount_tracks_both_branches_and_operation_order(self):
        before = self.JAVA.replace("int size", "int size, boolean option")
        after = before.replace("return Math", "final int extra = option ? 0 : 7;\n        return Math")
        outside = after.replace("COUNT);", "COUNT) + extra;")
        inside = after.replace("min(size,", "min(size + extra,")
        self.assertFalse(self.check(before, inside)[0][0]["potential_conflict"])
        self.assertFalse(self.check(before, outside, context="Requests range from 0 to 33.")[0][0]["potential_conflict"])
        check, = self.check(before, outside)[0]
        self.assertEqual(check["counterexample"], {"input": 40, "returned": 47, "condition": {"option": False}})
        self.assertEqual((check["binding_line"], check["line"]), (5, 6))
        for bad in ("other ? 0 : 7", "option ? 1 : dynamic", "option ? -5 : 2"):
            self.assertFalse(self.check(before, outside.replace("option ? 0 : 7", bad))[0])

    def test_go_early_returns_need_reachable_witnesses_not_only_the_first_excess(self):
        for branch, context, expected in (
            ("if size == 63 { return size }", "", 63),
            ("if size == 40 { return size }", "", None),
            ("if size == 8 { return size }", "", None),
            ("if size == 63 { return size }", "Inputs range from 0 to 62.", None),
            ("if size == 63 { return size }", "Inputs range from 50 to 63.", 63),
            ("if size == 2 { return size }\n    if size == 51 {\n        return size\n    }", "", 51),
        ):
            with self.subTest(branch=branch, context=context):
                after = self.GO.replace("if size >", branch + "\n    if size >")
                checks, gaps = self.check(self.GO, after, context=context)
                self.assertFalse(gaps)
                item, = checks
                self.assertEqual(item["potential_conflict"], expected is not None)
                if expected is not None:
                    self.assertEqual(item["counterexample"], {"input": expected, "returned": expected})
                else:
                    self.assertNotIn("counterexample", item)

    def test_go_reports_the_reachable_branch_even_with_comments_and_a_tighter_cap(self):
        before = self.GO.replace("MAX_COUNT =", "MAX_COUNT int =")
        after = before.replace("= 40", "= 35").replace(
            "if size >", "if size == 80 { return size }\n    // exception\n    if size == 50 { return size }\n    if size >")
        checks, gaps = self.check(before, after, context="Inputs range from 0 to 60.")
        self.assertFalse(gaps)
        item, = checks
        self.assertEqual(item["counterexample"], {"input": 50, "returned": 50})
        self.assertEqual(item["line"], 7)
        self.assertEqual(item["baseline_line"], 5)
        checks, gaps = self.check(before, after, context="Inputs range from 60 to 0.")
        self.assertFalse(checks)
        self.assertEqual([g["reason"] for g in gaps], ["unsupported_enforcement"])

    def test_go_unknown_branches_cannot_establish_a_bypass_or_safety(self):
        for branch in ("if other == 50 { return size }", "if size == 50 { return other }",
                       "if size == 50 && active { return size }", "if size == 050 { return size }",
                       "if size == 50 { return size - 20 }", "if size == special { return size }"):
            with self.subTest(branch=branch):
                after = self.GO.replace("if size >", branch + "\n    if size >")
                checks, gaps = self.check(self.GO, after)
                self.assertFalse(checks)
                self.assertEqual([g["reason"] for g in gaps], ["unsupported_enforcement"])

    def test_floor_above_maximum_and_comments(self):
        source = self.TS.replace("Math.min(size, MAX_COUNT)", "Math.max(45, Math.min(MAX_COUNT, size))")
        checks, gaps = self.check(self.TS, source)
        self.assertFalse(gaps)
        self.assertEqual(checks[0]["counterexample"], {"input": 41, "returned": 45})
        source = self.TS.replace("Math.min(size, MAX_COUNT)", "size /* Math.min(size, MAX_COUNT) */")
        self.assertTrue(self.check(self.TS, source)[0][0]["potential_conflict"])


class RenameEvidenceTests(unittest.TestCase):
    def infer(self, path, before, after):
        first, second = {}, {}
        old = _literals(path, before, skipped=first)
        new = _literals(path, after, skipped=second)
        return infer_rename(path, before, after, old, new, first, second)

    def test_unchanged_usage_is_required_and_ambiguity_abstains(self):
        source = "MAX_ITEMS = 80\ndef limit():\n    return MAX_ITEMS\n"
        new = source.replace("MAX_ITEMS", "BATCH_LIMIT").replace("80", "125")
        for before, after in (
            (source, new + "EXTRA_LIMIT = 125\n"),
            (source, new + "BATCH_LIMIT = 125\n"),
            (source, new.replace("125", "get_limit()")),
            (source, new.replace("return BATCH_LIMIT", "return BATCH_LIMIT + 1")),
            (source, new.replace("return BATCH_LIMIT", "return MAX_ITEMS")),
            (source, new.replace("limit()", "limit(BATCH_LIMIT)")),
            (source, new.replace("limit()", "limit(")),
            (source, "BATCH_LIMIT = 125\n"),
            (source.replace("limit()", "limit(MAX_ITEMS)"), new.replace("limit()", "limit(BATCH_LIMIT)")),
            (source + "MAX_ITEMS += 1\n", new + "BATCH_LIMIT += 1\n"),
            ('MAX_ITEMS = 80\n# MAX_ITEMS\n', 'BATCH_LIMIT = 125\n# BATCH_LIMIT\n'),
            ('MAX_ITEMS = 80\nprint("MAX_ITEMS")\n', 'BATCH_LIMIT = 125\nprint("BATCH_LIMIT")\n'),
            (source + "#\n" * 10000, new + "#\n" * 10000),
        ):
            with self.subTest(after=after[:80]):
                self.assertIsNone(self.infer(CODE, before, after))

    def test_typescript_rename_needs_a_unique_module_const_and_matching_read(self):
        before = EnforcementTests.TS
        after = before.replace("MAX_COUNT", "PAGE_CAP").replace("40", "5 * (10 - 1)")
        finding = self.infer("PageService.ts", before, after)
        self.assertEqual((finding["name"], finding["new_name"], finding["value"]), ("MAX_COUNT", "PAGE_CAP", 45))
        self.assertEqual(finding["uses"], [{"baseline_line": 4, "line": 4}])
        for head in (after.replace("const", "let"), after.replace("min", "max"),
                     after.replace("size, PAGE_CAP", "size, obj.PAGE_CAP"),
                     after.replace("take(", "load("), after.replace("size, PAGE_CAP", "size, PAGE_CAP + 1"),
                     after.replace("10 - 1", "10 - delta"), after.replace("5 * (10 - 1)", "5 * (10 - 11)"),
                     after.replace("    return", "    const PAGE_CAP = 45;\n    return"),
                     after + "const OTHER = 123;\n", after + "log(PAGE_CAP);\n"):
            with self.subTest(head=head):
                self.assertIsNone(self.infer("PageService.ts", before, head))
        for source in ("import { Math } from 'custom';\n" + before,
                       before.replace("size, MAX_COUNT", "size, obj.MAX_COUNT"),
                       before.replace("const MAX_COUNT", "let MAX_COUNT"),
                       before.replace("return Math.min", "throw Math.min"),
                       before.replace("const MAX_COUNT", "const MAX_COUNT: any"),
                       before.replace("return Math.min(size, MAX_COUNT);", "return size; // MAX_COUNT")):
            with self.subTest(source=source):
                self.assertIsNone(self.infer("PageService.ts", source, source.replace("MAX_COUNT", "PAGE_CAP")))

    def test_java_field_requires_simple_reads_without_shadowing(self):
        before = ("class ExampleService {\n    private static final int MAX_ITEMS = 80;\n"
                  "    int limit(int request) {\n        return Math.min(request, MAX_ITEMS);\n    }\n}\n")
        after = before.replace("MAX_ITEMS", "BATCH_LIMIT").replace("80", "100 + 25")
        path = "ExampleService.java"
        finding = self.infer(path, before, after)
        self.assertEqual((finding["value"], finding["uses"]), (125, [{"baseline_line": 4, "line": 4}]))
        for old, new in ((before, after.replace("Math.min", "Math.max")),
                         (before, after.replace("static final", "static")),
                         (before, after.replace("request, BATCH_LIMIT", "request, Other.BATCH_LIMIT")),
                         (before.replace("int request", "int MAX_ITEMS"),
                          after.replace("int request", "int BATCH_LIMIT")),
                         (before, after.replace("100 + 25", "other()"))):
            self.assertIsNone(self.infer(path, old, new))

    def test_single_local_preserves_the_read_site(self):
        for expression in ("min(n, MAX_ITEMS)", "max(MAX_ITEMS, n)", "MAX_ITEMS"):
            with self.subTest(expression=expression):
                before = f"MAX_ITEMS = 80\ndef take(n):\n    return {expression}\n"
                after = ("BATCH_CAP = 24\ndef take(n):\n    cap = BATCH_CAP\n    return "
                         + expression.replace("MAX_ITEMS", "cap") + "\n")
                finding = self.infer(CODE, before, after)
                self.assertEqual(finding["uses"], [{"baseline_line": 3, "alias_line": 3, "line": 4}])
                self.assertEqual(finding["trust_level"], "inferred")

    def test_chained_aliases_require_fresh_names_and_the_same_operation(self):
        before = "MAX_ITEMS = 80\ndef take(n):\n    return max(MAX_ITEMS, n)\n"
        after = "SITE_CAP = 90\ndef take(n):\n    cap = SITE_CAP\n    quota = cap\n    return max(quota, n)\n"
        finding = self.infer(CODE, before, after)
        self.assertEqual(finding["uses"], [{"baseline_line": 3, "alias_lines": [3, 4], "line": 5}])
        for changed in (
            after.replace("quota = cap", "quota = cap + 1"), after.replace("quota = cap", "quota = SITE_CAP"),
            after.replace("quota = cap", "quota = read(cap)"), after.replace("quota", "cap"),
            after.replace("quota", "n"), after.replace("quota", "min"),
            after.replace("max(quota, n)", "min(quota, n)"), after.replace("max(quota, n)", "max(n, quota)"),
            after.replace("quota = cap", "if n:\n        quota = cap"),
            after.replace("quota = cap", "print(cap)\n    quota = cap"),
            after.replace("quota = cap", "quota = cap\n    cap = 2"),
            after.replace("quota = cap", "first = cap\n    second = first\n    third = second\n    quota = third"),
        ):
            with self.subTest(changed=changed):
                self.assertIsNone(self.infer(CODE, before, changed))
        for prefix in ("from tools import quota\n", "from tools import *\n", "max = other\n"):
            self.assertIsNone(self.infer(CODE, prefix + before, prefix + after))

    def test_multiline_alias_points_to_the_assignment_and_the_local_read(self):
        before = "MAX_ITEMS = 80\ndef take(n):\n    return min(n, MAX_ITEMS)\n"
        after = ("NEW_LIMIT = 96\ndef take(n):\n    cap = (\n        NEW_LIMIT\n    )\n"
                 "    return min(n,\n               cap)\n")
        self.assertEqual(self.infer(CODE, before, after)["uses"],
                         [{"baseline_line": 3, "alias_line": 3, "line": 7}])

    def test_local_does_not_hide_changes_or_ambiguous_bindings(self):
        before = "MAX_ITEMS = 80\ndef take(n):\n    return min(n, MAX_ITEMS)\n"
        after = "BATCH_CAP = 90\ndef take(n):\n    cap = BATCH_CAP\n    return min(n, cap)\n"
        for original, changed in (
            (before, after.replace("min(", "max(")),
            (before, after.replace("n, cap", "n, cap + 1")),
            (before, after.replace("= BATCH_CAP", "= BATCH_CAP * 2")),
            (before, after.replace("    return", "    cap = 3\n    return")),
            (before, after.replace("    return", "    print(cap)\n    return")),
            (before, after.replace("    cap =", "    if n:\n        cap =")),
            (before, after.replace("    cap =", "    global cap\n    cap =")),
            (before.replace("(n):", "(n, cap):"), after.replace("(n):", "(n, cap):")),
            (before.replace("(n):", "(n, min):"), after.replace("(n):", "(n, min):")),
            ("from tools import min\n" + before, "from tools import min\n" + after),
            ("from tools import cap\n" + before, "from tools import cap\n" + after),
            ("min = other\n" + before, "min = other\n" + after),
            ("from tools import *\n" + before, "from tools import *\n" + after),
            (before.replace("n, MAX_ITEMS", "MAX_ITEMS, MAX_ITEMS"), after.replace("n, cap", "cap, cap")),
            (before.replace("min(n,", "min(next_value(),"), after.replace("min(n,", "min(next_value(),")),
            (before.replace("min(", "arbitrary("), after.replace("min(", "arbitrary(")),
        ):
            with self.subTest(changed=changed):
                self.assertIsNone(self.infer(CODE, original, changed))


@unittest.skipUnless(shutil.which("git"), "Git required")
class PullRequestTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "workspace"
        shutil.copytree(templates_dir() / "basic", self.root)
        self.git("init", "-q", "-b", "main")
        self.write("contractmesh.yml", self.read("contractmesh.yml").replace(
            "  include:", "  spec_driven:\n    - spec-kit\n  include:\n    - specs/**"))
        self.write(RULE, self.read(RULE).replace("status: draft", "status: confirmed")
                   + "\n## Delivery\n| `items` | Maximum 80 (`MAX_ITEMS`) |\n")
        self.write(CODE, "MAX_ITEMS = 80\n" + self.read(CODE))
        self.write("src/Shell.tsx", "export const Shell = 1;\n")
        self.write(SIDECAR, OBLIGATION)
        self.commit()
        self.git("checkout", "-qb", "feature")

    def read(self, path):
        return (self.root / path).read_text(encoding="utf-8")

    def write(self, path, value):
        target = self.root / path
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_text(value, encoding="utf-8")

    def git(self, *args):
        return subprocess.run(
            ["git", "-c", "user.name=Example", "-c", "user.email=test@example.invalid",
             "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
            cwd=self.root, check=True, capture_output=True, text=True,
        ).stdout.strip()

    def commit(self):
        self.git("add", "-f", ".")
        self.git("commit", "-qm", "Change")
        return self.git("rev-parse", "HEAD")

    def check(self, **kwargs):
        result = check_pull_request(self.root, "main", **kwargs)
        self.assertNotIn("error", result)
        return result

    def cli(self, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(["--workspace", str(self.root), "pr", "check", "--base", "main", *args])
        return code, output.getvalue()

    def test_review_reason_does_not_imply_behavioral_coverage(self):
        self.write(RULE, self.read(RULE) + "\nAdd a documented exception.\n")
        self.write("secrets/internal.py", "PRIVATE DATA")
        self.write("src/new.py", "x = 42\n")
        self.write("src/asset.txt", "data")
        self.write("tests/test_model.py", "def test_pass(): pass")
        self.commit()
        result = self.check()
        self.assertEqual(result["review_reasons"], ["decision_change"])
        self.assertEqual(result["coverage"]["status"], "not_assessed")
        self.assertEqual(result["coverage"]["gap_counts"], {
            "decision_change": 1, "no_baseline_source": 1, "unsupported_file_type": 1, "test_file": 1,
        })
        self.assertEqual(result["coverage"]["excluded_by_reason"], {"not_included": 1})
        self.assertNotIn("internal.py", json.dumps(result))
        self.assertIn("decision_change", markdown_report(result))
        self.assertIn("not_included", self.cli()[1])

    def test_recover_single_removed_member_with_centered_destination_excerpt(self):
        path = "src/legacy/routes.ts"
        self.write(path, "export const oldMap = {\n" + " " * 430 + "legacyRoutingKey: true,\n};\n")
        self.write(RULE, self.read(RULE) + "\n`src/legacy/routes.ts` " + "x" * 500 + " `legacyRoutingKey`.\n")
        base = self.commit()
        self.write(path, "export const oldMap = {\n  otherSetting: true,\n};\n")
        self.write(RULE, self.read(RULE).replace("legacyRoutingKey", "otherSetting"))
        self.commit()
        report = check_pull_request(self.root, base, agent=True, fail_on_conflict=True)
        self.assertEqual(report["status"], "review")
        self.assertEqual(report["review_reasons"], ["decision_change"])
        self.assertEqual(report["coverage"]["status"], "not_assessed")
        self.assertEqual(report["potential_conflicts"], 0)
        self.assertFalse(report["field_links"])
        brief = report["semantic_review"]
        change, = brief["changes"]
        quote, = brief["decisions"]
        self.assertEqual(change["side"], "merge_base")
        self.assertEqual(change["line"], 2)
        self.assertEqual(change["decision_ids"], [quote["id"]])
        self.assertEqual(change["match"]["support"], ["path"])
        self.assertEqual(change["match"]["trust_level"], "inferred")
        self.assertEqual(quote["trust_level"], "confirmed")
        for item in (change, quote):
            self.assertTrue(item["truncated"])
            self.assertGreater(item["column"], 1)
            self.assertIn("legacyRoutingKey", item["text"])
            self.assertEqual(len(item["text"]), 400)

    def test_local_declarations_are_diagnostic_only_and_respect_source_boundaries(self):
        files = {
            "src/offgrid/Choice.tsx": "// export const Fake = 1\nexport function Choice() { return 1; }",
            "src/offgrid/theme.ts": "export interface Theme { value: 1 }",
            "src/models/Count.java": "public record Count(int count) { int get() { return 1; } }",
            "src/HeaderBox.vue": "<template>1</template>",
            "src/i18n/names.ts": "export const names = { title: '1' }",
            "src/offgrid/fake.ts": "const s = 'export const Fiction = 1';",
            "tests/check.ts": "export const Test = 1;",
            "secrets/sample.ts": "export const Secret = 1;",
        }
        for path, text in files.items():
            self.write(path, text)
        base = self.commit()
        for path, text in files.items():
            self.write(path, text.replace("1", "2"))
        self.write("src/added.ts", "export const Added = 1;")
        self.commit()
        rep = check_pull_request(self.root, base, fail_on_conflict=True)
        self.assertEqual(rep["status"], "not_assessed")
        self.assertEqual(rep["comparisons"], 0)
        self.assertFalse(rep["field_links"])
        self.assertNotIn("sample.ts", json.dumps(rep))
        self.assertEqual({d["symbol"] for a in rep["local_anchors"] for d in a["declarations"]},
                         {"Choice", "Theme", "Count", "HeaderBox", "Added"})
        gaps = {q["path"]: q["gaps"][0] for q in rep["coverage"]["paths"]}
        self.assertEqual(gaps["src/added.ts"]["reason"], "no_baseline_source")
        self.assertEqual(gaps["src/offgrid/Choice.tsx"]["anchor_source"], "pull_request")
        self.assertEqual(gaps["src/i18n/names.ts"]["anchor_reason"], "excluded_source")
        self.assertEqual(gaps["src/offgrid/fake.ts"]["anchor_reason"], "unsupported_declaration")
        self.assertIn("PR-local anchors", markdown_report(rep))

    def test_local_capacity_and_component_references_are_not_promoted(self):
        from contractmesh.engine.index_policy import load_index_policy
        from contractmesh.engine.pr_anchors import local_anchors
        from contractmesh.engine.pr_diagnostics import DecisionIndex
        from contractmesh.engine.pr_snapshot import Snapshot

        path = "src/models/PriceData.java"
        view = "src/PaymentView.vue"
        self.write(path, "public class PriceData {}\n")
        self.write(view, "<template>Payment</template>")
        self.write(RULE, self.read(RULE) + "\nUse `PriceData` with `PaymentView`.\n")
        doc = {"id": "rule", "kind": "contract", "trust_level": "partial", "repo": "app", "path": RULE,
               "symbol_diagnostics": [{"reason": "capacity", "symbol": "PriceData", "candidates": [path]},
                                      {"reason": "not_found", "symbol": "PaymentView"}]}
        snap = Snapshot({}, [path, view], 0, [], {path: "", view: ""}, "", sources={path, view})
        index = DecisionIndex(self.root, [doc])
        local_anchors(index, snap, load_index_policy(self.root))
        self.assertEqual(index.local[path]["reason"], "capacity")
        for p in (path, view):
            self.assertEqual(index.explain(p, snap)["reason"], "partial_decision")
            self.assertEqual(index.local[p]["references"][0]["path"], RULE)
        self.assertFalse(index.anchors)
        self.assertFalse(index.links)
        snap.sources.add("src/other/PaymentView.vue")
        doc["symbol_diagnostics"][0]["candidates"].append("src/other/PriceData.java")
        other = DecisionIndex(self.root, [doc])
        local_anchors(other, snap, load_index_policy(self.root))
        self.assertTrue(all(other.explain(p, snap)["reason"] == "no_linked_decision" for p in (path, view)))

    def test_dependency_needs_real_import_and_matching_changed_identifier(self):
        from contractmesh.engine.index_policy import load_index_policy
        from contractmesh.engine.pr_evidence import ReviewEvidence

        path = "src/main/java/example/tenant/Record.java"
        other = "src/main/java/example/maintenance/RecordService.java"
        self.write(RULE, self.read(RULE) + "\nKeep `includeArchived` on the maintenance endpoint.\n")
        doc = {"kind": "contract", "trust_level": "confirmed", "path": RULE}
        edge = {"path": str(self.root / path), "target": "RecordService", "edge_type": "imports"}
        policy = load_index_policy(self.root)

        def pair(imported, statement):
            header = f"import example.{imported}.RecordService;\n"
            self.write(path, header + statement)
            index = ReviewEvidence(self.root, {"rule": doc}, {path, other}, [edge], {other: {"rule"}}, policy)
            return index.pair(path, header.encode(), (header + statement).encode())

        self.assertIsNone(pair("license", "boolean includeArchived;"))
        self.assertIsNone(pair("maintenance", "boolean otherOption; // includeArchived"))
        change, _ = pair("maintenance", "boolean includeArchived;")
        self.assertEqual(change["match"]["via"], [other])
        self.assertEqual(change["match"]["scope"], "dependency_only")
        self.assertTrue(change["match"]["verify_operation"])

    def test_member_needs_its_own_operation_even_in_the_same_file(self):
        path = "src/offgrid/apis.ts"
        self.write(RULE, self.read(RULE) + "\nUse `authApi.login`. Preserve `authApi.includeArchived`.\n")
        self.write(path, "export const authApi = {\n  login: 1,\n};\n"
                         "export const otherApi = {\n  login: 1,\n  includeArchived: true,\n};\n")
        base = self.commit()
        self.write(path, self.read(path).replace("login: 1", "login: 2").replace("true", "false"))
        self.commit()
        report = check_pull_request(self.root, base, agent=True)
        item, = report["semantic_review"]["changes"]
        self.assertEqual((item["line"], item["match"]["owner"], item["match"]["term"]), (2, "authApi", "login"))
        self.assertEqual(item["match"]["support"], ["qualified_member"])
        self.assertEqual(report["status"], "not_assessed")
        before = self.git("rev-parse", "HEAD")
        self.write(path, self.read(path).replace("false", "true").replace("otherApi = {", "otherApi = { /* authApi.login */"))
        self.commit()
        self.assertFalse(check_pull_request(self.root, before, agent=True)["semantic_review"]["changes"])

    def test_inferred_field_needs_independent_subject_and_consistent_role(self):
        from contractmesh.engine.index_policy import load_index_policy
        from contractmesh.engine.pr_evidence import ReviewEvidence

        path = "src/Stock.java"
        other = "src/Warehouse.java"
        doc = {"kind": "contract", "trust_level": "confirmed", "path": RULE}
        edge = {"path": path, "target": "Warehouse", "edge_type": "imports"}
        policy = load_index_policy(self.root)

        def pair(rule, code):
            self.write(RULE, rule)
            index = ReviewEvidence(self.root, {"rule": doc}, {path, other}, [edge], {other: {"rule"}}, policy)
            return index.pair(path, b"", code.encode())

        self.assertIsNone(pair("Export `parcelCode` in billing.", "String parcelCode;"))
        self.assertTrue(pair("Export `parcelCode` in stock.", "String parcelCode;"))
        rule = "| `sortField` | `parcelCode` | warehouse |"
        self.assertIsNone(pair(rule, "row.setParcelCode(value);"))
        self.assertTrue(pair(rule, "sortBy(parcelCode);"))
        rule = "| DELETE | `/warehouse` | `parcelCode` |"
        self.assertIsNone(pair(rule, '@GetMapping("/warehouse")\nString parcelCode;'))
        self.assertTrue(pair(rule, '@DeleteMapping("/warehouse")\nString parcelCode;'))
        self.assertTrue(pair("Parcel labels display a code from `parcelCode`.", "String parcelCode = value;"))
        self.assertIsNone(pair("Display `parcelCode` or `parcelCode`.", "String parcelCode = value;"))
        path = "src/example/catalog/Stock.java"
        other = "src/example/catalog/Warehouse.java"
        edge["path"] = path
        rule = "Track `parcelCodes`."
        declaration = "Map parcelCodes = new HashMap();"
        self.assertIsNone(pair(rule, declaration))
        self.assertTrue(pair(rule, declaration + "\nparcelCodes.put(key, value);"))

    def test_unlinked_authorization_changes_are_bounded_locators_only(self):
        old, new = "src/Legacy.java", "src/Replacement.java"
        self.write(old, '@PreAuthorize("old")\n')
        base = self.commit()
        (self.root / old).unlink()
        self.write(new, '// @PreAuthorize("fake")\n' + '@PreAuthorize("new")\n' * 121)
        self.commit()
        packet = check_pull_request(self.root, base, agent=True)["semantic_review"]
        self.assertFalse(packet["changes"] or packet["decisions"] or packet["evidence_pairs"])
        gaps = packet["authorization_gaps"]
        self.assertEqual((len(gaps), packet["omitted_authorizations"]), (120, 2))
        self.assertEqual(gaps[0], dict(path=old, side="merge_base", line=1, reason="no_linked_decision"))
        self.assertEqual(gaps[1], dict(path=new, side="head", line=2, reason="no_linked_decision"))
        self.assertEqual(packet["status"], "not_assessed")

    def test_abstain_on_ambiguous_files_single_tokens_non_code_and_tied_decisions(self):
        self.write(RULE, self.read(RULE) + "\n`Save.vue` uses `includeArchived`.\n"
                   "`src/dto/properties.ts` has `displayTitle`.\n`trialTenants` and `liveTenants` apply.\n")
        self.write("docs/contracts/other-contract.md", self.read(RULE).replace("APP-CONTRACT-001", "APP-CONTRACT-002"))
        paths = {
            "src/a/Save.vue": "<script>const includeArchived = true</script>",
            "src/b/Save.vue": "<script>const includeArchived = true</script>",
            "src/dto/properties.ts": "// displayTitle = true\nconst hint = 'displayTitle true';",
            "src/other/report.ts": "export const includeArchived = true;",
            "src/other/totals.ts": "export const trialTenants = true, liveTenants = true;",
        }
        for path, text in paths.items():
            self.write(path, text)
        base = self.commit()
        for path, text in paths.items():
            self.write(path, text.replace("true", "false"))
        self.commit()
        rep = check_pull_request(self.root, base, agent=True, fail_on_conflict=True)
        self.assertFalse(rep["semantic_review"]["changes"])
        self.assertEqual(rep["status"], "not_assessed")

    def test_agent_pages_preserve_prior_pairs_and_require_page_specific_feedback(self):
        self.write(RULE, self.read(RULE) + "\nRetain `deliveryCode` and `deliveryTitle`.\n")
        for n in range(13):
            self.write(f"src/forms/map{n}.ts", "export const deliveryCode = 1, deliveryTitle = 1;\n")
        base = self.commit()
        self.git("branch", "-f", "main", base)
        for n in range(13):
            self.write(f"src/forms/map{n}.ts", "export const deliveryCode = 2, deliveryTitle = 2;\n")
        self.write(CODE, self.read(CODE).replace("= 80", "= 30"))
        self.commit()
        one = self.check(agent=True)["semantic_review"]
        self.assertEqual(one["next_page"], 2)
        self.assertEqual(one["changes"][0]["path"], CODE)
        paths = {c["path"] for c in one["changes"]}
        self.assertEqual(len(paths), 12)
        result = self.check(agent=True, agent_page=2)
        self.assertEqual(json.loads(self.cli("--agent", "--agent-page", "2")[1]), result)
        two = result["semantic_review"]
        self.assertEqual(len(two["changes"]), 2)
        self.assertFalse(paths.intersection(c["path"] for c in two["changes"]))
        self.assertIsNone(two["next_page"])
        self.assertNotEqual(one["snapshot"], two["snapshot"])
        feedback = {"snapshot": two["snapshot"], "findings": [
            {"change_id": "C1", "decision_id": "D1", "verdict": "uncertain", "explanation": "Check scope."}]}
        self.assertEqual(self.check(feedback=feedback, agent_page=2)["semantic_review"]["page"], 2)
        self.assertIn("error", check_pull_request(self.root, base, feedback=feedback))
        self.assertIn("error", check_pull_request(self.root, base, agent=True, agent_page=3))
        self.assertEqual(self.cli("--agent-page", "1")[0], 2)
        self.assertEqual(self.cli("--agent", "--agent-page", "0")[0], 2)

    def test_partial_destination_is_agent_context_only(self):
        self.write(RULE, self.read(RULE).replace("## Responsibilities",
                                               "**Status: Partial — implementation**\n\n## Responsibilities"))
        base = self.commit()
        self.write(CODE, self.read(CODE).replace("= 80", "= 180"))
        self.commit()
        result = check_pull_request(self.root, base, agent=True, fail_on_conflict=True)
        self.assertEqual(result["status"], "not_assessed")
        self.assertEqual(result["comparisons"], 0)
        self.assertEqual(result["coverage"]["gap_counts"], {"partial_decision": 1})
        self.assertEqual(result["coverage"]["paths"][0]["gaps"][0]["partial_decisions"], [RULE])
        self.assertEqual({d["trust_level"] for d in result["semantic_review"]["decisions"]}, {"partial"})

    def test_explain_first_missing_prerequisite_with_specific_gaps_preserved(self):
        from contractmesh.engine.pr_diagnostics import DecisionIndex
        from contractmesh.engine.pr_snapshot import Snapshot

        snap = Snapshot({}, [CODE], 0, [], {CODE: self.read(CODE)}, "")
        doc = {"id": "rule", "kind": "contract", "trust_level": "confirmed", "path": RULE}
        anchor = {"kind": "code_anchor", "path": CODE, "symbol": "ExampleService"}
        linked = {**anchor, "related_doc_ids": ["rule"]}
        for documents, reason in (([], "no_code_anchor"), ([anchor], "no_linked_decision"),
                                  ([linked, {**doc, "trust_level": "draft"}], "no_active_decision"),
                                  ([linked, doc], "no_changed_limit")):
            with self.subTest(reason=reason):
                index = DecisionIndex(self.root, documents)
                self.assertEqual(index.explain(CODE, snap)["reason"], reason)
        index.changed_limits[CODE] = {"MAX_ROWS"}
        self.assertEqual(index.explain(CODE, snap)["reason"], "unmatched_limit")
        self.write(RULE, "## Delivery\n| `items` | Maximum 80 |\n")
        index = DecisionIndex(self.root, [linked, doc])
        self.assertEqual(index.explain(CODE, snap)["reason"], "no_comparable_field")
        self.write(RULE, "## Delivery\nKeep the existing format.\n")
        index = DecisionIndex(self.root, [linked, doc])
        self.assertEqual(index.explain(CODE, snap)["reason"], "no_recognized_bound")
        coverage = CheckCoverage([CODE])
        coverage.skipped(CODE, "unsupported_expression")
        report = coverage.report()
        index.annotate(snap, report)
        self.assertEqual(report["gap_counts"], {"unsupported_expression": 1})

    def test_omissions_keep_late_guards_and_disclose_truncation(self):
        self.write(CODE, self.read(CODE) + "\n" + "# note\n" * 15 + "if amount > 42:  #" + "z" * 410 + "\n    pass\n")
        self.commit()
        result = self.check(agent=True)
        packet = result["semantic_review"]
        change = next(row for row in packet["changes"] if row["text"].startswith("if amount"))
        self.assertTrue(change["truncated"])
        self.assertEqual(len(change["text"]), 400)
        self.assertEqual(result["coverage"]["agent_omissions"], {"line_limit": 1, "excerpt_truncated": 1})

    def test_status_notice_is_not_a_mention_in_examples(self):
        from contractmesh.engine.trust_metadata import infer_trust, partial_notice_line

        self.assertEqual(infer_trust("adr", "parcial")[1], "partial")
        self.assertEqual(partial_notice_line("---\nid: A\n---\n# Title\n\n**Status:** Parcial"), 6)
        for text in ("# Title\n## Notes\nStatus: Partial", "```\nStatus: Partial\n```",
                     "An example\nStatus: Partial", "# Title\n> Status: Partial"):
            self.assertIsNone(partial_notice_line(text))

    def test_field_citations_match_resource_and_keep_destination_line(self):
        path = "src/ProductRequest.java"
        self.write(path, """public class ProductRequest {
    @Size(max = 42, message = "TITLE_LIMIT")
    @Schema(description = "Title")
    private String title;
}
""")
        self.write(RULE, self.read(RULE) + """
**Category (POST)**
| `TITLE_LIMIT` | Longer than 42 characters |
**Product (POST)**
| `TITLE_LIMIT` | Longer than 42 characters |
""")
        base = self.commit()
        imports = "".join(f"import example.Model{i};\n" for i in range(16))
        self.write(path, imports + self.read(path).replace("42", "84"))
        self.write(RULE, self.read(RULE).replace("42", "84"))
        self.commit()
        report = check_pull_request(self.root, base, agent=True, fail_on_conflict=True)
        self.assertEqual(report["comparisons"], 0)
        self.assertEqual(report["coverage"]["status"], "not_assessed")
        self.assertEqual(report["coverage"]["agent_omissions"]["line_limit"], 1)
        link, = report["field_links"]
        self.assertEqual((link["field"], link["operation"], link["previous"], link["value"]),
                         ("title", "Size.max", 42, 84))
        self.assertEqual(link["field_line"], 20)
        self.assertEqual(link["evidence"]["line"], len(self.read(RULE).splitlines()))
        self.assertIn("Inferred field", markdown_report(report))
        packet = report["semantic_review"]
        self.assertEqual(len(packet["decisions"]), 1)
        self.assertEqual({(p["change_id"], p["decision_id"], p["source"]) for p in packet["evidence_pairs"]},
                         {("C1", "D1", "field"), ("C2", "D1", "field")})
        self.assertIn("42 characters", packet["decisions"][0]["text"])
        self.assertEqual({(c["side"], c["line"]) for c in packet["changes"]},
                         {("merge_base", 2), ("head", 18)})
        self.assertTrue(all(c["decision_ids"] == ["D1"] for c in packet["changes"]))

    def test_field_matching_rejects_ambiguous_wrong_repo_and_draft(self):
        from contractmesh.engine.pr_diagnostics import DecisionIndex
        from contractmesh.engine.pr_fields import field_links

        path = "src/UserRequest.java"
        before = 'class UserRequest {\n @Max(value=4, message="RANK_TOO_HIGH")\n private int rank;\n}\n'
        self.write(path, before.replace("=4", "=5"))
        anchor = {"id": "a", "path": path, "repo": "app", "kind": "code_anchor"}
        doc = {"id": "d", "kind": "contract", "repo": "app", "trust_level": "confirmed", "path": RULE}
        line = "| `RANK_TOO_HIGH` | Rank above 4 |\n"
        for metadata, text in (({"repo": "other"}, line), ({"trust_level": "draft"}, line),
                               ({}, line + line), ({}, line.replace("4", "5"))):
            self.write(RULE, "## User\n" + text)
            index = DecisionIndex(self.root, [anchor, {**doc, **metadata}])
            self.assertEqual(list(field_links(index, {path: before})), [])

    def test_field_evidence_includes_defaults_conditions_and_units(self):
        from contractmesh.engine.pr_diagnostics import DecisionIndex
        from contractmesh.engine.pr_fields import field_links

        path = "src/Example.java"
        before = """class Example {
    private Integer retryCount = 5;
    private static final long MAX_DELAY_MS = 50;
    int timeout() { return req.getDelay() != null ? req.getDelay() : 3; }
    boolean ok(long ms) { return ms >= 0 && ms <= MAX_DELAY_MS; }
}
"""
        self.write(path, before.replace("= 5;", "= 8;").replace(": 3;", ": 4;")
                   .replace(">= 0", ">= MIN_DELAY_MS").replace("= 50;", "= 60;\n    static final int MIN_DELAY_MS = 10;"))
        self.write(RULE, "- `retryCount` default 5\n- `delay` default 3\n- `delayMs` from 0–50\n- Delay 50 seconds\n")
        anchor = {"id": "a", "path": path, "kind": "code_anchor", "related_doc_ids": ["d"]}
        doc = {"id": "d", "kind": "contract", "trust_level": "confirmed", "path": RULE}
        index = DecisionIndex(self.root, [anchor, doc])
        links = list(field_links(index, {path: before}))
        self.assertEqual({i["field"]: (i["previous"], i["evidence"]["line"]) for i in links},
                         {"retryCount": (5, 1), "delay": (3, 2), "MIN_DELAY_MS": (0, 3), "MAX_DELAY_MS": (50, 3)})
        self.assertTrue(all(i["advisory"] and i["trust_level"] == "inferred" for i in links))

    def test_agent_suggests_direct_excerpts_on_their_own_lines_without_new_pending_pairs(self):
        self.write(RULE, self.read(RULE) + "\n## Actions\n" + "Unrelated text. " * 40
                   + "`RETRY_ORDER` requires a reason.\n- `CANCEL_ORDER`: reject shipped items.\n")
        self.git("branch", "-f", "main", self.commit())
        self.write(CODE, self.read(CODE) + "\nexecute(Action.RETRY_ORDER)\nexecute(Action.CANCEL_ORDER)\n")
        self.commit()
        report = self.check(agent=True, fail_on_conflict=True)
        self.assertEqual(json.loads(self.cli("--agent", "--fail-on-conflict")[1]), report)
        packet = report["semantic_review"]
        self.assertEqual(packet["evidence_pairs"], [])
        self.assertEqual(len(packet["direct_suggestions"]), 2)
        self.assertEqual(packet["direct_suggestion_groups"], [])
        for pick in packet["direct_suggestions"]:
            change = next(c for c in packet["changes"] if c["id"] == pick["change_id"])
            quote = next(d for d in packet["decisions"] if d["id"] == pick["decision_id"])
            self.assertIn(quote["id"], change["decision_ids"])
            self.assertIn(quote["text"].split("`")[1], change["text"])
            self.assertEqual(pick["reason"], "constant")
            if "RETRY_ORDER" in change["text"]:
                self.assertGreater(quote["column"], 400)
                self.assertTrue(quote["truncated"])
        feedback = {"snapshot": packet["snapshot"], "assessments": [{
            "change_id": change["id"], "decision_id": quote["id"], "change_operation": "Invoke action.",
            "decision_scope": "Preconditions.", "applicability": "context_only",
            "explanation": "The call alone does not demonstrate which preconditions were checked.",
        }]}
        result = self.check(feedback=feedback, fail_on_conflict=True)
        self.assertFalse(result["semantic_review"]["pending_pairs"])
        for key in ("status", "review_reasons", "coverage", "potential_conflicts", "comparisons"):
            self.assertEqual(report[key], result[key])

    def test_route_groups_preserve_each_side_and_do_not_merge_different_handlers(self):
        path = "src/OrdersController.java"
        rule = self.read(RULE).replace("  - ExampleService", "  - ExampleService\n  - OrdersController")
        self.write(RULE, rule + "\n## Orders\nPUT /open-orders/{id} replaces one.\n"
                   "POST /open-orders/batch creates many.\nWrites need `ORDERS:WRITE`.\n")
        old = """@RequestMapping("/open-orders")
public class OrdersController {
    @PutMapping("/{id}")
    @PreAuthorize("hasAuthority('PERMISSION_ORDERS:WRITE')")
    public void edit() {}
    @PostMapping("/batch")
    @PreAuthorize("hasAuthority('PERMISSION_ORDERS:WRITE')")
    public void create() {}
}
"""
        self.write(path, old)
        self.git("branch", "-f", "main", self.commit())
        before = old.splitlines()[3].strip()
        after = "@CheckAuthorize(area=Area.OPEN_ORDERS, action=Action."
        self.write(path, old.replace(before, after + "EDIT)", 1).replace(before, after + "CREATE)"))
        self.commit()
        report = self.check(agent=True)
        self.assertEqual(json.loads(self.cli("--agent")[1]), report)
        packet = report["semantic_review"]
        self.assertEqual(packet["evidence_pairs"], [])
        self.assertEqual(len(packet["direct_suggestions"]), 4)
        changes = {c["id"]: c for c in packet["changes"]}
        groups = packet["direct_suggestion_groups"]
        self.assertEqual(len(groups), 2)
        self.assertEqual(len({g["decision_id"] for g in groups}), 1)
        for group in groups:
            self.assertEqual(group["reason"], "route_permission")
            pair = [changes[cid] for cid in group["change_ids"]]
            self.assertEqual({c["side"] for c in pair}, {"head", "merge_base"})
            self.assertEqual(len({c["line"] for c in pair}), 1)
            for c in pair:
                self.assertNotIn("_replacement", c)
                self.assertIn(dict(change_id=c["id"], decision_id=group["decision_id"],
                                   reason=group["reason"]), packet["direct_suggestions"])
        self.assertEqual({cid for g in groups for cid in g["change_ids"]}, set(changes))

    def test_agent_classifies_inferred_evidence_before_judging_behavior(self):
        path = "src/offgrid/storage.ts"
        self.write(path, "export const scriptContent = 1;\n")
        self.write(RULE, self.read(RULE) + "\n`src/offgrid/storage.ts` logs changes to `scriptContent`.\n")
        base = self.commit()
        self.git("branch", "-f", "main", base)
        self.write(path, "export const scriptContent = 2;\n")
        self.commit()
        before = self.check(agent=True, fail_on_conflict=True)
        packet = before["semantic_review"]
        pair, = packet["evidence_pairs"]
        self.assertEqual(pair["source"], "identifier")
        cite = {key: pair[key] for key in ("change_id", "decision_id")}
        row = {**cite, "change_operation": "Write private payload.", "decision_scope": "Display private history.",
               "applicability": "context_only", "explanation": "The audit log does not constrain the write."}
        feedback = {"snapshot": packet["snapshot"], "assessments": [row]}
        for label in ("context_only", "unrelated", "applicable", "insufficient_evidence"):
            item = {**row, "applicability": label}
            report = self.check(feedback={**feedback, "assessments": [item]}, fail_on_conflict=True)
            self.assertEqual(report["status"], before["status"])
            self.assertEqual(report["coverage"], before["coverage"])
            self.assertEqual(report["review_reasons"], before["review_reasons"])
            self.assertEqual(report["potential_conflicts"], 0)
            result = report["semantic_review"]
            self.assertEqual(result["status"], "recorded")
            self.assertEqual(result["assessment_counts"][label], 1)
            self.assertEqual(result["assessments"][0]["decision"]["path"], RULE)
            self.assertFalse(result["pending_pairs"])
            self.assertFalse(result["findings"])
            markdown = markdown_report(report)
            self.assertIn(label, markdown)
            for key in ("change_operation", "decision_scope", "explanation"):
                self.assertNotIn(row[key], markdown)
        with patch("sys.stdin", io.StringIO(json.dumps(feedback))):
            code, text = self.cli("--agent-review", "-")
        self.assertEqual(code, 0)
        self.assertIn("context_only", text)
        self.assertNotIn("private payload", text)
        self.assertNotIn("private history", text)

        finding = {**cite, "verdict": "potential_conflict", "explanation": "Check the approved limit."}
        opinion = {**feedback, "findings": [finding]}
        for invalid in (opinion, {**opinion, "assessments": []},
                        {**opinion, "assessments": [{**row, "applicability": "insufficient_evidence"}]},
                        {**opinion, "assessments": [{**row, "applicability": "unrelated"}]},
                        {**feedback, "assessments": [row, row]}, {**feedback, "snapshot": "stale"}):
            self.assertIn("error", check_pull_request(self.root, base, feedback=invalid))
        for bad in ({"change_id": "C0"}, {"decision_id": "D0"}, {"applicability": "verified"},
                    {"change_operation": " "}, {"decision_scope": 0}, {"explanation": "a" * 1001},
                    {"trust_level": "confirmed"}):
            self.assertIn("error", check_pull_request(
                self.root, base, feedback={**feedback, "assessments": [{**row, **bad}]}))

    def test_assessment_scope_is_one_pair_and_never_upgrades_partial_or_clears_a_block(self):
        from contractmesh.engine.pr_semantic import validate_feedback

        self.write(CODE, self.read(CODE).replace("= 80", "= 100"))
        self.commit()
        packet = self.check(agent=True)["semantic_review"]
        change = packet["changes"][0]
        first, second = change["decision_ids"][:2]
        row = {"change_id": change["id"], "decision_id": first, "applicability": "applicable",
               "change_operation": "Raise the item count.", "decision_scope": "Maximum item count.",
               "explanation": "The changed constant is used for this limit."}
        finding = {"change_id": change["id"], "decision_id": first,
                   "verdict": "no_conflict_detected", "explanation": "An incorrect agent opinion."}
        feedback = {"snapshot": packet["snapshot"], "assessments": [row], "findings": [finding]}
        self.assertEqual(self.check(feedback=feedback, fail_on_conflict=True)["status"], "blocked")
        packet["evidence_pairs"] = [{"change_id": change["id"], "decision_id": key, "source": "field"}
                                    for key in (first, second)]
        checked = validate_feedback(packet, feedback)
        self.assertEqual(checked["pending_pairs"], packet["evidence_pairs"][1:])
        with self.assertRaisesRegex(ValueError, "exact pair"):
            validate_feedback(packet, {**feedback, "findings": [{**finding, "decision_id": second}]})
        packet["decisions"][0]["trust_level"] = "partial"
        with self.assertRaisesRegex(ValueError, "Partial"):
            validate_feedback(packet, feedback)
        uncertain = {**feedback, "findings": [{**finding, "verdict": "uncertain"}]}
        self.assertEqual(validate_feedback(packet, uncertain)["status"], "review")

    def test_agent_verifies_citations_and_never_promotes_or_blocks(self):
        self.write(CODE, self.read(CODE).replace("= 80", "= 5 * batch_size"))
        self.write(RULE, self.read(RULE).replace("Maximum 80", "Maximum 9000"))
        self.write("secrets/private.txt", "PRIVATE DATA")
        self.commit()
        self.write(CODE, "UNCOMMITTED")
        result = self.check(agent=True)
        self.assertEqual(json.loads(self.cli("--agent")[1]), result)
        packet = result["semantic_review"]
        for hidden in ("PRIVATE DATA", "private.txt", "UNCOMMITTED", "Maximum 9000"):
            self.assertNotIn(hidden, json.dumps(packet))
        change = next(row for row in packet["changes"] if "5 * batch_size" in row["text"])
        rule = next(row for row in packet["decisions"] if "Maximum 80" in row["text"])
        finding = {"change_id": change["id"], "decision_id": rule["id"],
                   "verdict": "potential_conflict", "explanation": "private rationale"}
        feedback = {"snapshot": packet["snapshot"], "findings": [finding]}
        advised = self.check(feedback=feedback, fail_on_conflict=True)
        self.assertEqual(advised["status"], "review")
        self.assertEqual(advised["coverage"]["status"], "not_assessed")
        self.assertEqual(advised["potential_conflicts"], 0)
        self.assertEqual(advised["semantic_review"]["trust_level"], "inferred")
        markdown = markdown_report(advised)
        self.assertIn(RULE, markdown)
        self.assertNotIn("private rationale", markdown)
        self.assertNotIn("5 * batch_size", markdown)
        with patch("sys.stdin", io.StringIO(json.dumps(feedback))):
            self.assertEqual(self.cli("--agent-review", "-", "--markdown"), (0, markdown))
        for invalid in ({"snapshot": "old"}, {"findings": []}, {"findings": [finding, finding]},
                        {"findings": [{**finding, "decision_id": "D1000"}]},
                        {"findings": [{**finding, "verdict": "passed"}]}, {"status": "passed"}):
            with self.subTest(invalid=invalid):
                self.assertEqual(check_pull_request(self.root, "main", feedback={**feedback, **invalid})["status"],
                                 "error")
        self.commit()
        self.assertIn("Stale", check_pull_request(self.root, "main", feedback=feedback)["error"]["message"])

    def test_agent_findings_cannot_override_deterministic_coverage(self):
        for value, verdict, expected in (("120", "no_conflict_detected", "blocked"),
                                         ("40", "uncertain", "review"),
                                         ("100+25", "no_conflict_detected", "blocked"),
                                         ("45*2", "no_conflict_detected", "blocked"),
                                         ("40*factor", "no_conflict_detected", "not_assessed")):
            self.write(CODE, "MAX_ITEMS = " + value + "\nclass ExampleService: pass\n")
            self.commit()
            packet = self.check(agent=True)["semantic_review"]
            feedback = {"snapshot": packet["snapshot"], "findings": [
                {"change_id": "C1", "decision_id": "D1", "verdict": verdict, "explanation": "Test."}]}
            self.assertEqual(self.check(feedback=feedback, fail_on_conflict=True)["status"], expected)

    def test_agent_only_cites_related_decisions_and_no_drafts(self):
        self.write("docs/contracts/other.md", self.read(RULE).replace(
            "APP-CONTRACT-001", "APP-CONTRACT-002").replace("ExampleService", "OtherService"))
        self.write("docs/contracts/draft.md", self.read(RULE).replace(
            "APP-CONTRACT-001", "APP-CONTRACT-003").replace("status: confirmed", "status: draft"))
        base = self.commit()
        self.write(CODE, self.read(CODE).replace("= 80", "= get_limit()"))
        self.write(SPEC, "FR-001: Return all items.\nAPP-CONTRACT-002\n")
        self.commit()
        packet = check_pull_request(self.root, base, agent=True)["semantic_review"]
        change = next(row for row in packet["changes"] if row["path"] == CODE)
        other = next(row for row in packet["decisions"] if row["path"].endswith("other.md"))
        self.assertNotIn("draft.md", json.dumps(packet))
        feedback = {"snapshot": packet["snapshot"], "findings": [
            {"change_id": change["id"], "decision_id": other["id"], "verdict": "uncertain",
             "explanation": "Check scope."}]}
        self.assertIn("unrelated", check_pull_request(self.root, base, feedback=feedback)["error"]["message"])

    def test_comments_are_opt_in_and_keep_the_blocking_exit_code(self):
        self.write(CODE, self.read(CODE).replace("= 80", "= 100"))
        self.commit()
        with patch("contractmesh.cli.pr.PullRequests.publish", return_value="updated") as publish:
            status, preview = self.cli("--markdown", "--fail-on-conflict")
            self.assertEqual(status, 1)
            self.assertIn("80 → 100", preview)
            self.assertIn(RULE, preview)
            publish.assert_not_called()
            args = ("--publish", "github", "--repository", "org/app", "--number", "12", "--author", "ci")
            self.assertEqual(self.cli(*args, "--fail-on-conflict")[0], 1)
            self.assertEqual(publish.call_args.args[-1], preview)
            self.assertEqual(self.cli(*args, "--agent")[0], 2)
            self.assertEqual(publish.call_count, 1)

    def test_pr_cannot_replace_rules_or_read_uncommitted_input(self):
        self.write(SPEC, "FR-001: Allow 200 items.\nAPP-CONTRACT-001\n")
        self.write("specs/001-delivery/plan.md", "Review APP-CONTRACT-001")
        self.write(RULE, self.read(RULE).replace("Maximum 80", "Maximum 300"))
        self.write("contractmesh.yml", "name: invalid-pr-policy\n")
        self.write(".contractmeshignore", "specs/**\n")
        sha = self.commit()
        self.write(SPEC, "FR-001: Allow 60 items.")
        before = self.git("status", "--porcelain")
        report = self.check()
        self.assertEqual(report["status"], "review")
        self.assertEqual(report["git"]["head"], sha)
        self.assertEqual(report["potential_conflicts"], 1)
        self.assertIn(RULE, report["decision_changes"])
        self.assertIn("contractmesh.yml", report["decision_changes"])
        spec, = report["proposals"]
        finding, = spec["potential_conflicts"]
        self.assertEqual((finding["proposed"], finding["limit"]), (200, 80))
        self.assertEqual(self.cli("--fail-on-conflict")[0], 1)
        code, output = self.cli("--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output), report)
        self.assertEqual(self.git("status", "--porcelain"), before)
        self.assertFalse((self.root / ".contractmesh").exists())

    def test_scaled_response_uses_destination_limit_and_keeps_condition_local(self):
        self.write(SPEC, "FR-001: When private clients request 50 items, return 7 dozen items.\n"
                   "APP-CONTRACT-001\n")
        self.write(RULE, self.read(RULE).replace("Maximum 80", "Maximum 100"))
        self.commit()
        report = self.check(fail_on_conflict=True)
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["comparisons"], 1)
        code, output = self.cli("--fail-on-conflict")
        self.assertEqual(code, 1)
        self.assertIn("7 × 12 = 84 > 80", output)
        preview = markdown_report(report)
        self.assertIn("7 × 12 = 84 > 80", preview)
        self.assertNotIn("private clients", preview)

    def test_time_and_balance_use_destination_terms_and_keep_inputs_local(self):
        self.git("checkout", "-q", "main")
        policy = self.read(RULE) + "\n## Storage\nOne day equals 24 hours.\nMinimum 48 hours.\nEach box consumes 3 tokens.\n"
        self.write(RULE, policy)
        self.commit()
        self.git("checkout", "-qb", "proposal")
        self.write(SPEC, "FR-003: Retain invoices for 1 day.\n"
                   "FR-004: After refunding 2 tokens to a balance of 7 tokens, create 4 boxes.\nAPP-CONTRACT-001\n")
        self.write(RULE, policy.replace("24 hours", "8 hours").replace("3 tokens", "1 token"))
        self.commit()
        report = self.check(fail_on_conflict=True)
        self.assertEqual((report["status"], report["comparisons"], report["potential_conflicts"]), ("blocked", 2, 2))
        code, output = self.cli("--fail-on-conflict")
        self.assertEqual(code, 1)
        preview = markdown_report(report)
        for comparison in ("1 × 24 = 24 < 48", "4 × 3 = 12 > 9 (7 + 2)"):
            self.assertIn(comparison, output)
            self.assertIn(comparison, preview)
        self.assertNotIn("invoices", preview)
        self.assertNotIn("refunding", preview)

    def test_changed_constant_uses_named_limit_and_exact_lines(self):
        self.write(CODE, self.read(CODE).replace("MAX_ITEMS = 80", "MAX_ITEMS = 125"))
        self.commit()
        report = self.check()
        comparison, = report["code_limits"]
        self.assertEqual(comparison["line"], 1)
        self.assertEqual(comparison["evidence"]["path"], RULE)
        self.assertEqual(comparison["evidence"]["line"], len(self.read(RULE).splitlines()))
        self.assertTrue(comparison["potential_conflict"])
        self.assertEqual(report["status"], "review")
        self.assertFalse(report["proposals"])
        self.assertEqual(self.check(fail_on_conflict=True)["status"], "blocked")

    def test_compatible_change_and_unrelated_number(self):
        self.write(CODE, self.read(CODE).replace("MAX_ITEMS = 80", "MAX_ITEMS = 40\nOTHER_LIMIT = 120"))
        self.commit()
        report = self.check(fail_on_conflict=True)
        self.assertEqual(report["potential_conflicts"], 0)
        self.assertEqual(report["comparisons"], 1)
        self.assertEqual(report["status"], "passed")

    def test_literal_comparison_skips_examples_expressions_and_duplicates(self):
        for path, text in (
            ("src/ex.py", "'''\nMAX_ITEMS = 900\n'''\n"),
            ("src/ex.java", "/*\nstatic final int MAX_ITEMS = 900;\n*/\n"),
            ("src/ex.ts", "const s = `\nMAX_ITEMS = 900\n`;\n"),
            ("src/ex.java", "static final int MAX_ITEMS = 9 * factor;"),
            ("src/ex.py", "MAX_ITEMS = 900\nMAX_ITEMS = 800"),
        ):
            with self.subTest(path=path, text=text):
                self.assertEqual(_literals(path, text), {})
        value = _literals("src/ex.java", "// comment\nstatic final int MAX_ITEMS = 900; // rows\n")
        self.assertEqual(value["MAX_ITEMS"], (900, 2))

    def test_python_min_max_require_literal_arguments_and_unshadowed_builtins(self):
        for rhs, result in (("max(16, 0x64)", 100), ("min(80, 90, 70)", 70)):
            self.assertEqual(_literals(CODE, f"MAX_ITEMS = {rhs}"), {"MAX_ITEMS": (result, 1)})
        for prefix in ("max = helper", "from custom import max", "from custom import *",
                       "def max(a, b): return a", "import utils as max", "globals()['max'] = custom"):
            with self.subTest(prefix=prefix):
                self.assertNotIn("MAX_ITEMS", _literals(CODE, prefix + "\nMAX_ITEMS = max(1, 120)"))
        for rhs in ("max(100)", "min(limit, 20)", "max(True, 80)", "max(80, 100, key=rank)",
                    "max(10, '120')", "max(10, 30, 'x')", "max(1, read())", "obj.max(10, 30)",
                    "max(80, 1000000000)", "max(10, 30) + 10", "max(1,2,3,4,5,6,7,8,9)"):
            with self.subTest(rhs=rhs):
                self.assertEqual(_literals(CODE, "MAX_ITEMS = " + rhs), {})

    def test_python_reassignment_requires_an_unambiguous_later_read(self):
        reader = "\ndef page(count):\n    return min(count, MAX_ITEMS)\n"
        writes = "MAX_ITEMS = 80\n# final bound\nMAX_ITEMS = 30 * 4"
        self.assertEqual(_literals(CODE, writes + reader), {"MAX_ITEMS": (120, 3)})
        for source in (writes, writes + "\nMAX_ITEMS += 10" + reader, writes + "\ndel MAX_ITEMS" + reader,
                       "MAX_ITEMS = 80\nif active:\n    MAX_ITEMS = 120" + reader,
                       "MAX_ITEMS = 80\nsend(MAX_ITEMS)\nMAX_ITEMS = 125" + reader,
                       "MAX_ITEMS = 80\ndef reset():\n    MAX_ITEMS = 120" + reader,
                       "MAX_ITEMS = 80\nMAX_ITEMS = load()" + reader,
                       writes + reader.replace("page(count)", "page(count, MAX_ITEMS)"),
                       writes + "\nfrom settings import MAX_ITEMS" + reader):
            with self.subTest(source=source):
                skipped = {}
                self.assertNotIn("MAX_ITEMS", _literals(CODE, source, skipped=skipped))
                self.assertEqual(skipped["MAX_ITEMS"].reason, "multiple_assignments")

    def test_python_limit_calls_and_reassignment_report_effective_lines(self):
        reader = "\nclass ExampleService:\n    def page(self, count):\n        return min(count, MAX_ITEMS)\n"
        for source, value, line in (("MAX_ITEMS = max(10, 121)", 121, 1),
                                    ("MAX_ITEMS = 80\nMAX_ITEMS = 2 << 6", 128, 2),
                                    ("MAX_ITEMS = 120\nMAX_ITEMS = 40", 40, 2)):
            self.write(CODE, source + reader)
            self.commit()
            result = self.check(fail_on_conflict=True)
            comparison, = result["code_limits"]
            self.assertEqual((comparison["value"], comparison["line"]), (value, line))
            self.assertEqual(result["status"], "blocked" if value > 80 else "passed")

    def test_java_checks_the_post_clamp_return_even_when_the_field_is_stricter(self):
        path = "src/main/java/ExampleService.java"
        (self.root / CODE).unlink()
        original = ("public class ExampleService {\n    private static final int MAX_ITEMS = 80;\n"
                    "    int page(int count) {\n        return Math.min(count, MAX_ITEMS);\n    }\n}\n")
        self.write(path, original)
        self.write(RULE, self.read(RULE) + "Inputs range from 0 to 200.\n")
        base = self.commit()
        for expression, status in (("Math.min(count, MAX_ITEMS) + 2", "blocked"),
                                   ("Math.min(count + 2, MAX_ITEMS)", "passed"),
                                   ("adjust(count)", "review")):
            with self.subTest(expression=expression):
                text = original.replace("= 80", "= 79").replace("Math.min(count, MAX_ITEMS)", expression)
                self.write(path, text)
                self.commit()
                result = check_pull_request(self.root, base, fail_on_conflict=True)
                self.assertEqual(result["status"], status)
                self.assertFalse(result["code_limits"][0]["potential_conflict"])
                if status == "review":
                    self.assertEqual(result["coverage"]["status"], "partial")
                    self.assertEqual(result["coverage"]["paths"][0]["gaps"][0]["reason"], "unsupported_enforcement")
                else:
                    self.assertEqual(result["comparisons"], 2)
                    self.assertEqual(result["coverage"]["status"], "assessed")
                    item, = result["limit_enforcement"]
                    self.assertEqual((item["baseline_line"], item["line"]), (4, 4))
                    if status == "blocked":
                        self.assertIn("input 80 returns 81", markdown_report(result))
                        self.assertEqual(check_pull_request(self.root, base)["status"], "review")

    def test_kiro_partial_coverage_and_shared_total_in_strict_mode(self):
        self.write("contractmesh.yml", self.read("contractmesh.yml").replace(
            "    - spec-kit", "    - spec-kit\n    - kiro").replace("    - specs/**", "    - specs/**\n    - .kiro/**"))
        self.write(RULE, self.read(RULE) + "Render returns the total number of displayed items.\n"
                   "Both sections share a single screen.\n")
        base = self.commit()
        path = ".kiro/specs/screen/requirements.md"
        proposal = ("### Requirement 1: Display\n#### Acceptance Criteria\n"
                    "1. WHEN the screen opens, the app SHALL display 16 items in the tray "
                    "and 65 items in the list simultaneously.\n2. The app SHALL display 10 items.\nAPP-CONTRACT-001\n")
        for text, status, coverage in ((proposal, "blocked", "assessed"),
                                       (proposal.replace("65", "64"), "passed", "assessed"),
                                       (proposal.replace("and 65", "or 65"), "review", "partial")):
            self.write(path, text)
            self.commit()
            report = check_pull_request(self.root, base, fail_on_conflict=True)
            self.assertEqual((report["status"], report["coverage"]["status"]), (status, coverage))
            if status == "blocked":
                self.assertIn("16 + 65 = 81 > 80", markdown_report(report))
                self.assertNotIn("tray", markdown_report(report))

    def test_java_inlined_clamp_compares_the_actual_return(self):
        path = "src/main/java/ExampleService.java"
        (self.root / CODE).unlink()
        source = ("public class ExampleService {\n    private static final int MAX_ITEMS = 80;\n"
                  "    int page(int count) {\n        return Math.min(count, MAX_ITEMS);\n    }\n}\n")
        self.write(path, source)
        base = self.commit()
        for argument, value in (("125", 125), ("0x40", 64)):
            self.write(path, source.replace("count, MAX_ITEMS", "count, " + argument))
            self.commit()
            for strict in (False, True):
                report = check_pull_request(self.root, base, fail_on_conflict=strict)
                item, = report["code_limits"]
                self.assertEqual((item["name"], item["previous"], item["value"]), ("MAX_ITEMS", 80, value))
                self.assertEqual((item["clamp"], item["line"], item["declaration_line"]), ("Math.min", 4, 2))
                self.assertEqual(report["status"], "passed" if value < 80 else "blocked" if strict else "review")
                self.assertEqual(report["coverage"]["status"], "assessed")
                if value > 80:
                    self.assertIn("Math.min", markdown_report(report))
        for replacement in ("Math.max(count, 125)", "Math.min(other, 125)", "Math.min(count, size())",
                            "Math.min(count, 125) - 80", "Math.min(count, 125 + unknown)"):
            self.write(path, source.replace("Math.min(count, MAX_ITEMS)", replacement))
            self.commit()
            report = check_pull_request(self.root, base, fail_on_conflict=True)
            self.assertFalse(report["code_limits"])
            self.assertEqual(report["status"], "not_assessed")

    def test_removed_field_compares_the_java_literal_once_and_honors_input_ranges(self):
        (self.root / CODE).unlink()
        path = "src/main/java/ExampleService.java"
        field = "    private static final int MAX_ITEMS = 80;\n"
        source = ("public class ExampleService {\n" + field + "    int take(int n, boolean enabled) {\n"
                  "        return Math.min(n, MAX_ITEMS);\n    }\n}\n")
        rule = self.read(RULE)
        for high in (80, 120):
            self.write(RULE, rule + f"Requests are integers from 0 to {high}.\n")
            self.write(path, source)
            base = self.commit()
            for token, value in (("0x51", 81), ("0117", 79), ("80", 80)):
                with self.subTest(high=high, token=token):
                    self.write(path, source.replace(field, "").replace("n, MAX_ITEMS", "n, " + token))
                    self.commit()
                    report = check_pull_request(self.root, base, fail_on_conflict=True)
                    risk = value > 80 and high > 80
                    self.assertEqual(report["status"], "blocked" if risk else "passed")
                    self.assertEqual((report["comparisons"], report["potential_conflicts"]), (1, int(risk)))
                    item, = report["code_limits"]
                    self.assertTrue(item["declaration_removed"])
                    self.assertEqual((item["line"], item["declaration_line"], item["value"]), (3, 2, value))
                    self.assertEqual(item["input_range"]["max"], high)
                    self.assertFalse(report["inferred_renames"])
                    self.assertFalse(report["limit_enforcement"])

    def test_inlined_lower_bound_needs_a_reachable_violation(self):
        (self.root / CODE).unlink()
        path = "src/main/java/ExampleService.java"
        field = "    static final int MIN_ITEMS = 8;\n"
        source = ("public class ExampleService {\n" + field + "    int take(int n) {\n"
                  "        return Math.max(n, MIN_ITEMS);\n    }\n}\n")
        rule = self.read(RULE).replace("Maximum 80 (`MAX_ITEMS`)", "Minimum 8 (`MIN_ITEMS`)")
        for domain, expected in (("0 to 20", "blocked"), ("8 to 20", "passed"), ("30 to 20", "not_assessed")):
            with self.subTest(domain=domain):
                self.write(RULE, rule + f"Requests range from {domain}.\n")
                self.write(path, source)
                base = self.commit()
                self.write(path, source.replace(field, "").replace("n, MIN_ITEMS", "n, 6"))
                self.commit()
                report = check_pull_request(self.root, base, fail_on_conflict=True)
                self.assertEqual(report["status"], expected)
                if expected == "not_assessed":
                    self.assertFalse(report["comparisons"])
                    gap, = report["coverage"]["paths"][0]["gaps"]
                    self.assertEqual(gap["reason"], "unsupported_enforcement")
                    self.assertTrue(gap["input_range_lines"])

    def test_local_in_another_method_cannot_replace_a_removed_module_limit(self):
        (self.root / CODE).unlink()
        path = "src/ExampleService.ts"
        body = ("export class ExampleService {\n"
                "  take(n: number) {\n    return Math.min(n, MAX_ITEMS);\n  }\n}\n")
        self.write(path, "const MAX_ITEMS = 80;\n" + body)
        base = self.commit()
        unrelated = "  other() {\n    const MAX_ITEMS = 10 * (12 - 2);\n    return MAX_ITEMS;\n  }\n"
        self.write(path, body.replace("MAX_ITEMS", "80").replace("  take", unrelated + "  take"))
        self.commit()
        report = check_pull_request(self.root, base, fail_on_conflict=True)
        self.assertEqual((report["status"], report["comparisons"]), ("not_assessed", 0))
        gap, = report["coverage"]["paths"][0]["gaps"]
        self.assertEqual((gap["reason"], gap["line"]), ("unsupported_scope", 3))

    def test_typescript_shadow_and_rename_have_different_trust_in_strict_mode(self):
        (self.root / CODE).unlink()
        path = "src/ExampleService.ts"
        source = ("const MAX_ITEMS: number = 80;\nexport class ExampleService {\n"
                  "  take(n: number) {\n    return Math.min(n, MAX_ITEMS);\n  }\n}\n")
        self.write(path, source)
        base = self.commit()
        self.git("branch", "-f", "main", base)
        for expr, risk in (("3 * (30 - 1)", True), ("3 * (28 - 2)", False)):
            self.write(path, source.replace("MAX_ITEMS", "PAGE_LIMIT").replace("80", expr))
            self.commit()
            rename = self.check(fail_on_conflict=True)
            self.assertEqual((rename["status"], rename["comparisons"], rename["potential_conflicts"]),
                             ("review", 0, 0))
            item, = rename["inferred_renames"]
            self.assertEqual((item["potential_conflict"], item["trust_level"]), (risk, "inferred"))
            self.assertEqual(self.cli("--fail-on-conflict")[0], 0)
            self.assertIn("possible conflict" if risk else "verify binding", markdown_report(rename))
            self.write(path, source.replace("    return", f"    const MAX_ITEMS = {expr};\n    return"))
            self.commit()
            shadow = self.check(fail_on_conflict=True)
            self.assertEqual(shadow["status"], "blocked" if risk else "passed")
            self.assertEqual((shadow["comparisons"], shadow["coverage"]["status"]), (1, "assessed"))
            self.assertFalse(shadow["code_limits"])
            self.assertFalse(shadow["inferred_renames"])
            check, = shadow["limit_enforcement"]
            self.assertEqual((check["binding_line"], check["line"]), (4, 5))
            code, text = self.cli("--fail-on-conflict")
            self.assertEqual(code, int(risk))
            self.assertIn("local", text)
            if risk:
                self.assertIn("local", markdown_report(shadow))
                self.assertIn("input 81 returns 81", markdown_report(shadow))

    def test_complete_assignments_in_both_revisions_and_modes(self):
        java = "src/main/java/ExampleService.java"
        supported = {"0100": 64, "0x60": 96, "60 // 2 + 95": 125, "120 // 2": 60, "75\n + 50": 125, "80\n + 20": 100}
        for path, template, values in (
            (CODE, "MAX_ITEMS = {}\nclass ExampleService: pass\n", ("60 // 2 + 95", "120 // 2")),
            (java, "public class ExampleService {{\n static final int MAX_ITEMS = {};\n}}\n",
             ("75\n + 50", "120\n - 60", "0100", "80\n + 20", "0x60")),
        ):
            if path == java:
                (self.root / CODE).unlink()
            self.write(path, template.format("0120" if path == java else "80"))
            base = self.commit()
            for expr in values:
                self.write(path, template.format(expr))
                revision = self.commit()
                for strict in (False, True):
                    with self.subTest(expr=expr, strict=strict):
                        report = check_pull_request(self.root, base, fail_on_conflict=strict)
                        if expr in supported:
                            comparison, = report["code_limits"]
                            self.assertEqual(comparison["previous"], 80)
                            self.assertEqual(comparison["value"], supported[expr])
                            self.assertEqual(report["status"], "passed" if supported[expr] <= 80 else
                                             ("blocked" if strict else "review"))
                        else:
                            self.assertEqual(report["status"], "not_assessed")
                            self.assertEqual(report["comparisons"], 0)
                            gap, = report["coverage"]["paths"][0]["gaps"]
                            self.assertEqual(gap["reason"], "unsupported_expression")
                self.write(path, template.format("101"))
                self.commit()
                for strict in (False, True):
                    with self.subTest(base=expr, strict=strict):
                        report = check_pull_request(self.root, revision, fail_on_conflict=strict)
                        self.assertEqual(report["status"], "not_assessed")
                        gap, = report["coverage"]["paths"][0]["gaps"]
                        self.assertEqual(gap["reason"], "baseline_mismatch" if expr in supported
                                         else "unsupported_baseline")

    def test_enforcement_is_independent_of_declaration_comparisons(self):
        (self.root / CODE).unlink()
        ts = "src/ExampleService.ts"
        go = "internal/sample/ExampleService.go"
        self.write("contractmesh.yml", self.read("contractmesh.yml").replace(
            "  include:", "  include:\n    - internal/sample/**"))
        for path, source, guard, bypass, safe, line in (
            (ts, "const MAX_ITEMS: number = 80;\nexport class ExampleService {\n"
             "  pick(n: number): number {\n    return Math.min(n, MAX_ITEMS);\n  }\n}\n",
             "Math.min(n, MAX_ITEMS)", "n", "Math.max(0, Math.min(n, MAX_ITEMS))", 4),
            (go, "package sample\nconst MAX_ITEMS = 80\ntype ExampleService struct{}\n"
             "func (s *ExampleService) Pick(n int) int {\n    if n > MAX_ITEMS {\n"
             "        return MAX_ITEMS\n    }\n    return n\n}\n",
             "n > MAX_ITEMS", "n > MAX_ITEMS + 4", "n >= MAX_ITEMS", 5),
        ):
            self.write(path, source)
            base = self.commit()
            for replacement in (bypass, safe):
                for mixed in (False, True):
                    with self.subTest(path=path, replacement=replacement, mixed=mixed):
                        text = source.replace(guard, replacement)
                        self.write(path, text.replace("= 80", "= 79") if mixed else text)
                        self.commit()
                        report = check_pull_request(self.root, base, fail_on_conflict=True)
                        risk = replacement == bypass
                        self.assertEqual(report["status"], "blocked" if risk else "passed")
                        self.assertEqual(report["comparisons"], 1 + mixed)
                        self.assertEqual(report["potential_conflicts"], int(risk))
                        self.assertEqual(len(report["code_limits"]), int(mixed))
                        self.assertEqual(report["coverage"]["status"], "assessed")
                        self.assertIn("limit_enforcement", report["coverage"]["paths"][0]["checks"])
                        check, = report["limit_enforcement"]
                        self.assertEqual(check["name"], "MAX_ITEMS")
                        self.assertEqual(check["evidence"]["path"], RULE)
                        self.assertEqual((check["baseline_line"], check["line"]), (line, line))
                        if risk:
                            self.assertEqual(check["counterexample"], {"input": 81, "returned": 81})
                            self.assertIn("input 81 returns 81", markdown_report(report))
                            self.assertNotIn(guard, markdown_report(report))
                        else:
                            self.assertNotIn("counterexample", check)
            (self.root / path).unlink()

    def test_unclear_enforcement_leaves_a_gap_even_with_a_tighter_constant(self):
        (self.root / CODE).unlink()
        path = "src/ExampleService.ts"
        original = ("const MAX_ITEMS = 80;\nexport class ExampleService {\n"
                    "  run(count: number) {\n    return Math.min(count, MAX_ITEMS);\n  }\n}\n")
        self.write(path, original)
        base = self.commit()
        self.write(path, original.replace("= 80", "= 60").replace("Math.min(count, MAX_ITEMS)", "adjust(count)"))
        self.commit()
        result = check_pull_request(self.root, base, fail_on_conflict=True)
        self.assertEqual((result["status"], result["coverage"]["status"]), ("review", "partial"))
        self.assertEqual((result["comparisons"], result["potential_conflicts"]), (1, 0))
        gap, = result["coverage"]["paths"][0]["gaps"]
        self.assertEqual((gap["reason"], gap["name"]), ("unsupported_enforcement", "MAX_ITEMS"))
        self.assertEqual(gap["evidence"]["path"], RULE)
        self.write(path, original.replace("Math.min(count, MAX_ITEMS)", "count"))
        self.commit()
        self.assertEqual(check_pull_request(self.root, base)["status"], "review")
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(["--workspace", str(self.root), "pr", "check", "--base", base, "--fail-on-conflict"])
        self.assertEqual(code, 1)
        self.assertIn("input 81 returns 81", output.getvalue())

    def test_numeric_expressions_in_both_pr_revisions(self):
        (self.root / CODE).unlink()
        path = "src/ExampleService.ts"
        source = "const MAX_ITEMS: number = {};\nexport class ExampleService {{}}\n"
        self.write(path, source.format("0x50"))
        base = self.commit()
        for expr, expected, status in (
            ("9 * 10", 90, "blocked"), ("0X10 * 4", 64, "passed"),
            ("(7 + 2) * 10", 90, "blocked"), ("7 + 2 * 10", 27, "passed"),
        ):
            with self.subTest(expr=expr):
                self.write(path, source.format(expr))
                self.commit()
                report = check_pull_request(self.root, base, fail_on_conflict=True)
                self.assertEqual(report["status"], status)
                comparison, = report["code_limits"]
                self.assertEqual((comparison["previous"], comparison["value"]), (80, expected))

    def test_go_typed_limits_compare_both_revisions_and_keep_unreadable_values_as_gaps(self):
        (self.root / CODE).unlink()
        self.write("contractmesh.yml", self.read("contractmesh.yml").replace(
            "  include:", "  include:\n    - internal/sample/**"))
        path = "internal/sample/ExampleService.go"
        source = "package sample\nconst MAX_ITEMS int = {}\ntype ExampleService struct{{}}\n"
        self.write(path, source.format("0b101_0000"))
        base = self.commit()
        for expr, expected in (("0B1010001", 81), ("0b1001111", 79), ("0b10 + 1", None)):
            self.write(path, source.format(expr))
            self.commit()
            for strict in (False, True):
                with self.subTest(expr=expr, strict=strict):
                    report = check_pull_request(self.root, base, fail_on_conflict=strict)
                    if expected is None:
                        self.assertEqual((report["status"], report["comparisons"]), ("not_assessed", 0))
                        gap, = report["coverage"]["paths"][0]["gaps"]
                        self.assertEqual(gap["reason"], "unsupported_expression")
                        continue
                    check, = report["code_limits"]
                    self.assertEqual((check["previous"], check["value"], check["line"]), (80, expected, 2))
                    self.assertEqual(report["status"], "passed" if expected < 80 else "blocked" if strict else "review")

    def test_go_grouped_octal_preserves_line_and_rejects_overflow_and_implicit_values(self):
        (self.root / CODE).unlink()
        self.write("contractmesh.yml", self.read("contractmesh.yml").replace(
            "  include:", "  include:\n    - internal/sample/**"))
        path = "internal/sample/ExampleService.go"
        source = ("package sample\nconst (\n    unit = 80\n    MAX_ITEMS int8 = 80\n)\n"
                  "type ExampleService struct{}\n")
        self.write(path, source)
        base = self.commit()
        for expr, status in (("int8 = 0o121", "blocked"), ("int8 = 0o117", "passed"),
                             ("int8 = 0o200", "not_assessed"), ("= iota", "not_assessed"), ("", "not_assessed")):
            with self.subTest(expr=expr):
                self.write(path, source.replace("int8 = 80", expr))
                self.commit()
                report = check_pull_request(self.root, base, fail_on_conflict=True)
                self.assertEqual(report["status"], status)
                if status == "not_assessed":
                    gap, = report["coverage"]["paths"][0]["gaps"]
                    self.assertEqual((gap["reason"], gap["line"]), ("unsupported_expression", 4))
                else:
                    check, = report["code_limits"]
                    self.assertEqual((check["line"], check["value"]), (4, 81 if status == "blocked" else 79))

    def test_sum_in_baseline_and_change_with_a_compatible_proposal(self):
        self.write(CODE, self.read(CODE).replace("= 80", "= 40 + 40"))
        base = self.commit()
        self.write(CODE, self.read(CODE).replace("40 + 40", "100 + 25"))
        self.write(SPEC, "FR-001: Allow 60 items.\nAPP-CONTRACT-001\n")
        self.commit()
        for strict, expected in ((False, "review"), (True, "blocked")):
            report = check_pull_request(self.root, base, fail_on_conflict=strict)
            self.assertEqual(report["status"], expected)
            self.assertEqual(report["coverage"]["status"], "assessed")
            self.assertEqual((report["comparisons"], report["potential_conflicts"]), (2, 1))
            limit, = report["code_limits"]
            self.assertEqual((limit["previous"], limit["value"], limit["limit"]), (80, 125, 80))
        self.write(CODE, self.read(CODE).replace("100 + 25", "20 + 20"))
        self.commit()
        report = check_pull_request(self.root, base, fail_on_conflict=True)
        self.assertEqual((report["status"], report["code_limits"][0]["value"]), ("passed", 40))

    def test_unsupported_baseline_only_leaves_a_gap_for_a_changed_assignment(self):
        self.write(RULE, self.read(RULE) + "| `pages` | Maximum 10 (`MAX_PAGES`) |\n")
        self.write(CODE, "MAX_PAGES = 10\nMAX_ITEMS = (\n    80 / 2\n)\nclass ExampleService: pass\n")
        base = self.commit()
        self.write(CODE, self.read(CODE).replace("= 10", "= 7"))
        self.commit()
        self.assertEqual(check_pull_request(self.root, base)["status"], "passed")
        self.write(CODE, self.read(CODE).replace("80 / 2", "80 / 3"))
        self.commit()
        result = check_pull_request(self.root, base, fail_on_conflict=True)
        self.assertEqual((result["status"], result["coverage"]["status"]), ("review", "partial"))
        gap, = result["coverage"]["paths"][0]["gaps"]
        self.assertEqual((gap["name"], gap["reason"], gap["baseline_line"]),
                         ("MAX_ITEMS", "unsupported_baseline", 2))

    def test_unassessed_limit_is_visible_even_when_another_check_passes(self):
        self.write(CODE, self.read(CODE).replace("MAX_ITEMS = 80", "MAX_ITEMS = 5 * batch_size"))
        self.commit()
        alone = self.check(fail_on_conflict=True)
        self.assertEqual(alone["status"], "not_assessed")
        self.write(PAGE, 'import { Shell } from "../Shell";\n')
        self.commit()
        result = self.check(fail_on_conflict=True)
        self.assertEqual(result["completion"]["status"], "passed")
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["potential_conflicts"], 0)
        coverage = result["coverage"]
        self.assertEqual((coverage["status"], coverage["checked_paths"], coverage["total_paths"]),
                         ("partial", 1, 2))
        code, page = coverage["paths"]
        self.assertEqual((page["path"], page["checks"]), (PAGE, ["obligation"]))
        gap, = code["gaps"]
        self.assertEqual((code["path"], gap["name"], gap["reason"], gap["line"]),
                         (CODE, "MAX_ITEMS", "unsupported_expression", 1))
        self.assertEqual(gap["evidence"]["path"], RULE)
        exit_code, text = self.cli("--fail-on-conflict")
        self.assertEqual(exit_code, 0)
        for snippet in ("Coverage  partial", CODE, "MAX_ITEMS", "unsupported_expression"):
            self.assertIn(snippet, text)
        self.assertEqual(json.loads(self.cli("--fail-on-conflict", "--json")[1]), result)

    def test_rename_with_matching_reads_is_advisory_even_in_strict_mode(self):
        original = "MAX_ITEMS = 80\nclass ExampleService:\n    def limit(self):\n        return MAX_ITEMS\n"
        self.write(CODE, original)
        self.commit()
        self.git("branch", "-f", "main", "HEAD")
        for value, conflict in ((125, True), (60, False), (80, False)):
            with self.subTest(value=value):
                self.write(CODE, "\n" + original.replace("MAX_ITEMS", "BATCH_LIMIT").replace("80", str(value)))
                self.commit()
                report = self.check(fail_on_conflict=True)
                self.assertEqual((report["status"], report["comparisons"], report["potential_conflicts"]),
                                 ("review", 0, 0))
                self.assertEqual(report["coverage"]["status"], "not_assessed")
                self.assertEqual(report["coverage"]["paths"][0]["gaps"][0]["reason"], "inferred_rename")
                finding, = report["inferred_renames"]
                self.assertEqual((finding["name"], finding["new_name"]), ("MAX_ITEMS", "BATCH_LIMIT"))
                self.assertEqual((finding["previous"], finding["value"], finding["limit"]), (80, value, 80))
                self.assertEqual(finding["potential_conflict"], conflict)
                self.assertEqual(finding["trust_level"], "inferred")
                self.assertEqual(finding["evidence"]["path"], RULE)
                self.assertEqual(finding["uses"], [{"baseline_line": 4, "line": 5}])
                self.assertEqual(self.check(agent=True)["inferred_renames"], [finding])
                code, text = self.cli("--fail-on-conflict")
                self.assertEqual(code, 0)
                for output in (text, markdown_report(report)):
                    self.assertIn("Inferred rename", output)
                    self.assertIn("BATCH_LIMIT", output)
                    self.assertIn(RULE, output)
                    self.assertNotIn("return BATCH_LIMIT", output)
        self.write(SPEC, "FR-001: Allow 125 items.\nAPP-CONTRACT-001\n")
        self.commit()
        blocked = self.check(fail_on_conflict=True)
        self.assertEqual((blocked["status"], blocked["potential_conflicts"]), ("blocked", 1))
        self.assertEqual(blocked["coverage"]["status"], "partial")
        self.assertFalse(blocked["inferred_renames"][0]["potential_conflict"])

    def test_renamed_limit_with_local_is_review_only_and_reports_both_lines(self):
        original = ("MAX_ITEMS = 80\nclass ExampleService:\n    def collect(self, n):\n"
                    "        return min(n, MAX_ITEMS)\n")
        self.write(CODE, original)
        self.commit()
        self.git("branch", "-f", "main", "HEAD")
        for value in (93, 72):
            self.write(CODE, original.replace("MAX_ITEMS = 80", f"FETCH_CAP = {value}").replace(
                "return min(n, MAX_ITEMS)", "bound = FETCH_CAP\n        return min(n, bound)"))
            self.commit()
            report = self.check(fail_on_conflict=True)
            self.assertEqual((report["status"], report["comparisons"], report["potential_conflicts"]),
                             ("review", 0, 0))
            item, = report["inferred_renames"]
            self.assertEqual(item["potential_conflict"], value > 80)
            self.assertEqual(item["uses"], [{"baseline_line": 4, "alias_line": 4, "line": 5}])
            self.assertEqual(self.check(agent=True)["inferred_renames"], [item])
            self.assertEqual(report["coverage"]["paths"][0]["gaps"][0]["reason"], "inferred_rename")
            code, text = self.cli("--fail-on-conflict")
            self.assertEqual(code, 0)
            for output in (text, markdown_report(report)):
                self.assertIn("5 (via local at 4)", output)
                self.assertNotIn("bound = FETCH_CAP", output)

    def test_python_removed_cap_is_independent_of_the_constant_and_contract_edits(self):
        source = ("MAX_ITEMS = 80\nclass ExampleService:\n    def take(self, n):\n"
                  "        return min(n, MAX_ITEMS)\n")
        self.write(CODE, source)
        base = self.commit()
        self.git("branch", "-f", "main", base)
        rule = self.read(RULE)
        for limit, edit_rule in ((80, False), (60, False), (60, True)):
            with self.subTest(limit=limit, edit_rule=edit_rule):
                self.write(CODE, source.replace("= 80", f"= {limit}").replace(
                    "return min(n, MAX_ITEMS)", "# no cap\n        return n"))
                if edit_rule:
                    self.write(RULE, rule.replace("Maximum 80", "Maximum 60"))
                self.commit()
                report = self.check(fail_on_conflict=True)
                self.assertEqual((report["status"], report["potential_conflicts"]), ("blocked", 1))
                self.assertEqual(len(report["code_limits"]), int(limit != 80))
                item, = report["limit_enforcement"]
                self.assertEqual((item["owner"], item["method"], item["name"]),
                                 ("ExampleService", "take", "MAX_ITEMS"))
                self.assertEqual((item["baseline_line"], item["line"], item["limit"]), (4, 5, 80))
                self.assertEqual(item["evidence"]["path"], RULE)
                self.assertEqual(item["counterexample"], {"input": 81, "returned": 81})
                self.assertIn("input 81 returns 81", markdown_report(report))
        self.assertEqual(self.check()["status"], "review")
        exit_code, output = self.cli("--fail-on-conflict")
        self.assertEqual(exit_code, 1)
        self.assertIn("input 81 returns 81", output)

    def test_python_unknown_return_prevents_an_unqualified_pass(self):
        source = ("MAX_ITEMS = 80\nclass ExampleService:\n    def take(self, n):\n"
                  "        return min(n, MAX_ITEMS)\n")
        self.write(CODE, source)
        base = self.commit()
        self.write(CODE, source.replace("= 80", "= 60").replace("min(n, MAX_ITEMS)", "adjust(n)"))
        self.commit()
        report = check_pull_request(self.root, base, fail_on_conflict=True)
        self.assertEqual((report["status"], report["coverage"]["status"]), ("review", "partial"))
        self.assertEqual((report["comparisons"], report["potential_conflicts"]), (1, 0))
        self.assertEqual(report["coverage"]["paths"][0]["checks"], ["code_limit"])
        gap, = report["coverage"]["paths"][0]["gaps"]
        self.assertEqual((gap["reason"], gap["line"], gap["evidence"]["path"]),
                         ("unsupported_enforcement", 4, RULE))

    def test_python_rounding_before_and_after_the_limit(self):
        source = ("MAX_ITEMS = 80\nclass ExampleService:\n    def take(self, size: int):\n"
                  "        return min(size, MAX_ITEMS)\n")
        self.write(CODE, source)
        base = self.commit()
        for expr, status in (
            ("((min(size, MAX_ITEMS) + 5) // 6) * 6", "blocked"),
            ("min(((size + 5) // 6) * 6, MAX_ITEMS)", "passed"),
            ("((min(size, MAX_ITEMS) + 7) // 8) * 8", "passed"),
            ("((min(size, MAX_ITEMS) + 5) // 6) * 7", "not_assessed"),
            ("((min(size, MAX_ITEMS) + 5) // 0) * 0", "not_assessed"),
        ):
            self.write(CODE, source.replace("min(size, MAX_ITEMS)", expr))
            self.commit()
            result = check_pull_request(self.root, base, fail_on_conflict=True)
            self.assertEqual(result["status"], status)
            if status == "blocked":
                self.assertEqual(result["limit_enforcement"][0]["counterexample"]["returned"], 84)
        self.write(CODE, "min = custom\n" + source.replace("min(size, MAX_ITEMS)", "((min(size, MAX_ITEMS) + 5) // 6) * 6"))
        self.commit()
        self.assertFalse(check_pull_request(self.root, base)["comparisons"])

    def test_changed_python_return_gets_a_gap_without_guessing_its_result(self):
        self.write(CODE, "MAX_ITEMS = 80\nclass ExampleService:\n"
                         "    def load(self, n):\n        return min(n, MAX_ITEMS)\n")
        base = self.commit()
        self.write(CODE, self.read(CODE).replace("return min(n, MAX_ITEMS)", "return min(n, MAX_ITEMS) * 2"))
        self.commit()
        report = check_pull_request(self.root, base, fail_on_conflict=True)
        self.assertEqual((report["status"], report["comparisons"]), ("not_assessed", 0))
        gap, = report["coverage"]["paths"][0]["gaps"]
        self.assertEqual((gap["reason"], gap["name"], gap["line"]), ("unsupported_enforcement", "MAX_ITEMS", 4))

    def test_dependent_subtraction_checks_a_changed_factor_and_cites_both_inputs(self):
        source = "PACKS = 7\nUNITS = 12\nMAX_ITEMS = PACKS * UNITS - 4\nclass ExampleService: pass\n"
        self.write(CODE, source)
        base = self.commit()
        for units, status in ((13, "blocked"), (11, "passed"), (0, "not_assessed")):
            with self.subTest(units=units):
                self.write(CODE, source.replace("= 12", f"= {units}"))
                self.commit()
                report = check_pull_request(self.root, base, fail_on_conflict=True)
                self.assertEqual(report["status"], status)
                if not units:
                    self.assertEqual(report["coverage"]["paths"][0]["gaps"][0]["reason"], "unsupported_expression")
                    continue
                item, = report["code_limits"]
                self.assertEqual((item["previous"], item["value"], item["line"]), (80, units * 7 - 4, 3))
                self.assertEqual(item["dependencies"], [{"name": "PACKS", "line": 1}, {"name": "UNITS", "line": 2}])
                self.assertEqual(item["baseline_dependencies"], item["dependencies"])

    def test_change_to_a_dependency_cites_the_bound_and_its_inputs(self):
        source = "BASE_COUNT = 40\nMAX_ITEMS = BASE_COUNT * 2\nclass ExampleService: pass\n"
        self.write(CODE, source)
        base = self.commit()
        for value, status in ((41, "blocked"), (37, "passed")):
            with self.subTest(value=value):
                self.write(CODE, source.replace("= 40", f"= {value}"))
                self.commit()
                report = check_pull_request(self.root, base, fail_on_conflict=True)
                self.assertEqual(report["status"], status)
                item, = report["code_limits"]
                self.assertEqual((item["previous"], item["value"], item["line"]), (80, value * 2, 2))
                self.assertEqual(item["dependencies"], [{"name": "BASE_COUNT", "line": 1}])
                self.assertEqual(item["baseline_dependencies"], item["dependencies"])
                if status == "blocked":
                    self.assertIn("depends on lines 1", markdown_report(report))

    def test_two_local_rename_is_review_only_and_cites_the_whole_chain(self):
        before = ("MAX_ITEMS = 80\nclass ExampleService:\n    def collect(self, n):\n"
                  "        return min(n, MAX_ITEMS)\n")
        self.write(CODE, before)
        base = self.commit()
        for value in (92, 70):
            with self.subTest(value=value):
                self.write(CODE, before.replace("MAX_ITEMS = 80", f"FETCH_CAP = {value}").replace(
                    "return min(n, MAX_ITEMS)", "cap = FETCH_CAP\n        quota = cap\n        return min(n, quota)"))
                self.commit()
                report = check_pull_request(self.root, base, fail_on_conflict=True)
                self.assertEqual((report["status"], report["comparisons"], report["potential_conflicts"]),
                                 ("review", 0, 0))
                item, = report["inferred_renames"]
                self.assertEqual((item["potential_conflict"], item["trust_level"]), (value > 80, "inferred"))
                self.assertEqual(item["uses"], [{"baseline_line": 4, "alias_lines": [4, 5], "line": 6}])
                self.assertEqual(report["coverage"]["paths"][0]["gaps"][0]["reason"], "inferred_rename")
                self.assertIn("6 (via locals at 4, 5)", markdown_report(report))
                self.assertNotIn("quota = cap", markdown_report(report))

    def test_renamed_limit_and_ambiguous_assignment_are_not_compared(self):
        for replacement, reason in (
            ("OTHER_LIMIT = 125", "removed_or_renamed"),
            ("MAX_ITEMS = 125\nMAX_ITEMS = 80", "multiple_assignments"),
            ("MAX_ITEMS = 125\nMAX_ITEMS = get_limit()", "multiple_assignments"),
        ):
            with self.subTest(reason=reason):
                self.write(CODE, replacement + "\nclass ExampleService: pass\n")
                self.commit()
                result = self.check(fail_on_conflict=True)
                self.assertEqual(result["comparisons"], 0)
                self.assertFalse(result["inferred_renames"])
                self.assertEqual(result["coverage"]["status"], "not_assessed")
                self.assertEqual(result["coverage"]["paths"][0]["gaps"][0]["reason"], reason)

    def test_partial_coverage_for_two_limits_on_the_same_path(self):
        self.write(RULE, self.read(RULE) + "| `pages` | Maximum 10 (`MAX_PAGES`) |\n")
        self.write(CODE, "MAX_PAGES = 10\n" + self.read(CODE))
        base = self.commit()
        self.write(CODE, self.read(CODE).replace("= 10", "= 7").replace("= 80", "= calculate()"))
        self.commit()
        result = check_pull_request(self.root, base, fail_on_conflict=True)
        self.assertEqual((result["comparisons"], result["status"]), (1, "review"))
        self.assertEqual(result["coverage"]["status"], "partial")
        path, = result["coverage"]["paths"]
        self.assertEqual(path["checks"], ["code_limit"])
        self.assertEqual(path["gaps"][0]["name"], "MAX_ITEMS")
        self.write(CODE, self.read(CODE).replace("= 7", "= 20"))
        self.commit()
        blocked = check_pull_request(self.root, base, fail_on_conflict=True)
        self.assertEqual((blocked["status"], blocked["coverage"]["status"]), ("blocked", "partial"))

    def test_disabled_provider_is_visible_even_with_a_passing_check(self):
        path = "specs/002-catalog/spec.md"
        self.write("contractmesh.yml", self.read("contractmesh.yml").replace("    - spec-kit\n", ""))
        self.commit()
        self.git("branch", "disabled")
        self.write(path, "FR-002: Allow 250 items.")
        self.write(PAGE, 'import { Shell } from "../Shell";\n')
        self.commit()
        report = check_pull_request(self.root, "disabled")
        self.assertEqual(report["completion"]["status"], "passed")
        self.assertEqual(report["status"], "review")
        self.assertEqual(report["unindexed_proposals"], [path])
        self.assertEqual(report["coverage"]["status"], "partial")

    def test_unchanged_spec_sibling_does_not_cover_a_changed_plan(self):
        self.write(SPEC, "FR-001: Allow 60 items.\nAPP-CONTRACT-001\n")
        base = self.commit()
        self.write("specs/001-delivery/plan.md", "Implement FR-001.")
        self.write(PAGE, 'import { Shell } from "../Shell";\n')
        self.commit()
        report = check_pull_request(self.root, base)
        self.assertGreater(report["comparisons"], 0)
        self.assertEqual(report["coverage"]["status"], "partial")
        self.assertEqual(report["status"], "review")
        self.assertNotIn(SPEC, [row["path"] for row in report["coverage"]["paths"]])

    def test_unchecked_source_does_not_hide_behind_a_passing_check(self):
        self.write("src/other.py", "def work(): pass\n")
        self.write(PAGE, 'import { Shell } from "../Shell";\n')
        self.commit()
        result = self.check()
        self.assertEqual(result["coverage"]["status"], "partial")
        self.assertEqual(result["status"], "review")
        self.assertIn("src/other.py  no_baseline_source", self.cli()[1])

    def test_change_binding_is_read_from_destination(self):
        path = "docs/contracts/APP-CONTRACT-001.bindings.yml"
        self.write(path, """id: APP-CONTRACT-001
trust_level: confirmed
sections:
  "4":
    title: Delivery
    applies_to:
      paths:
        - src/example.py
""")
        self.commit()
        self.git("branch", "rules")
        (self.root / path).unlink()
        self.write(CODE, self.read(CODE) + "\n# change\n")
        self.commit()
        report = check_pull_request(self.root, "rules")
        review, = report["documentation_impact"]["required_reviews"]
        self.assertEqual((review["contract_id"], review["section"]), ("APP-CONTRACT-001", "4"))
        self.assertEqual(report["status"], "review")

    def test_blocking_reference_cannot_be_faked_by_comments_or_examples(self):
        for value in ('/*\nimport { Shell } from "../Shell";\n*/',
                      'const example = `\nimport "../Shell";\n`;'):
            self.write(PAGE, value + "\nexport const Page = 2;\n")
            self.commit()
            code, output = self.cli("--json")
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(output)["status"], "blocked")

    def test_invalid_destination_obligation_fails_the_job(self):
        self.git("checkout", "-q", "main")
        self.write(SIDECAR, OBLIGATION.replace("severity: block", "severity: blok"))
        self.commit()
        self.git("checkout", "-q", "feature")
        self.write(PAGE, "export const Page = 2;\n")
        self.commit()
        code, output = self.cli("--json")
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(output)["status"], "error")
        self.assertIn("severity", output)
        self.assertIn(SIDECAR, output)

    def test_removed_obligation_cannot_disable_the_block(self):
        self.write(PAGE, "export const Page = 2;\n")
        (self.root / SIDECAR).unlink()
        self.commit()
        code, output = self.cli()
        self.assertEqual(code, 1)
        self.assertIn("APP-CONTRACT-001.shell", output)
        self.assertIn("missing_reference", output)
        self.assertIn(PAGE, output)

    def test_valid_reference_and_deleted_page(self):
        self.write(PAGE, 'import { Shell } from "../Shell";\n')
        self.commit()
        self.assertEqual(self.check()["completion"]["status"], "passed")
        self.git("branch", "with-page")
        (self.root / PAGE).unlink()
        self.commit()
        result = check_pull_request(self.root, "with-page")
        self.assertEqual(result["completion"]["obligations"][0]["status"], "unresolved")
        self.assertEqual(result["status"], "review")

    def test_ignored_paths_and_symlinks_do_not_expose_data(self):
        self.write("private/secret.txt", "do-not-disclose")
        (self.root / "src/link.py").symlink_to("../private/secret.txt")
        self.write("src/not-imported.py", 'raise RuntimeError("should never run")\n')
        self.commit()
        result = self.check()
        self.assertEqual(result["status"], "not_assessed")
        self.assertEqual(result["completion"]["verification"], "no_applicable_obligations")
        self.assertNotIn("secret.txt", json.dumps(result))
        self.assertNotIn("do-not-disclose", json.dumps(result))
        self.assertGreater(result["excluded_count"], 0)

    def test_base_only_commits_are_not_pr_changes(self):
        self.write(SPEC, "FR-001: Return 70 items.\nAPP-CONTRACT-001")
        head = self.commit()
        self.git("checkout", "-q", "main")
        self.write(RULE, self.read(RULE).replace("Maximum 80", "Maximum 50"))
        self.commit()
        result = self.check(head=head)
        self.assertEqual(result["paths"], [SPEC])
        self.assertEqual(result["potential_conflicts"], 1)
        self.assertEqual(result["decision_changes"], [])

    def test_missing_refs_are_errors_instead_of_empty_pass(self):
        for ref in ("not-in-history", "--output", "HEAD:src"):
            code, text = self.cli("--head=" + ref, "--json")
            self.assertEqual(code, 2)
            self.assertEqual(json.loads(text)["status"], "error")

    def test_service_repo_uses_trusted_parent_policy(self):
        parent = self.root.parent
        self.root = parent
        self.git("init", "-q", "-b", "main")
        self.write("contractmesh.yml", """name: aggregate
repos:
  - name: api
    path: workspace
docs:
  contracts:
    - docs/contracts
index:
  mode: allowlist
  include:
    - api:docs/**
    - api:src/**
""")
        self.git("add", "--", "contractmesh.yml")
        self.git("commit", "-qm", "Policy")
        self.root = parent / "workspace"
        self.write(PAGE, "export const Page = 2;\n")
        self.commit()
        result = check_pull_request(parent, "main", repo="api")
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["paths"], ["workspace/" + PAGE])
        self.assertEqual(result["coverage"]["status"], "assessed")
        self.assertEqual(result["coverage"]["paths"][0]["path"], "workspace/" + PAGE)
