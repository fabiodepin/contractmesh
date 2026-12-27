"""The PR, bootstrap and independent reviewer must never use a prefix as a limit."""
import unittest

from contractmesh.engine.bootstrap_rules import extract
from contractmesh.engine.draft_verification import verify_rules
from contractmesh.engine.pr_check import _literals
from contractmesh.engine.referenced_anchors import mask_source, masked_lines


class IntegerLiteralTests(unittest.TestCase):
    def check_readers(self, path, source, value, claim, *, lines=(1,)):
        path = "BatchService." + path
        code = masked_lines(path, source)
        skipped = {}
        actual = _literals(path, source, skipped=skipped)
        observations = list(extract(path, source, "BatchService", False, set()))
        citations = [f"S1:{n}" for n in lines]
        other = claim - 1 if claim else 1
        checks = verify_rules(
            [{"text": f"MAX_SIZE = {number}", "citations": citations} for number in (claim, other)],
            {"kind": "implementation", "path": path}, code,
        )["rules"]
        if value is None:
            self.assertEqual(actual, {})
            self.assertIn("MAX_SIZE", skipped)
            self.assertFalse(observations)
            self.assertEqual([c["status"] for c in checks], ["insufficient_evidence"] * 2)
        else:
            self.assertEqual(actual, {"MAX_SIZE": (value, lines[0])})
            self.assertFalse(skipped)
            declaration, = observations
            self.assertEqual(declaration.title, f"MAX_SIZE declares {value} (usage unverified)")
            self.assertEqual([e.line for e in declaration.evidence], list(lines))
            self.assertEqual([c["status"] for c in checks], ["supported", "contradicted"])
            self.assertEqual(checks[0]["evidence"], citations)

    def test_python_division_is_code_and_hash_is_a_comment(self):
        source = '"""# //\nMAX_SIZE = 9\n"""\nlabel = "# fake"  # //\nMAX_SIZE = 60 // 2 + 95 # comment'
        masked = mask_source("app.py", source)
        self.assertEqual(len(masked), len(source))
        self.assertEqual([line.rstrip() for line in masked.splitlines()],
                         ["", "", "", "label =", "MAX_SIZE = 60 // 2 + 95"])
        self.check_readers("py", source, 125, 125, lines=(5,))
        self.check_readers("py", "MAX_SIZE = 120 // 2", 60, 60)
        self.check_readers("py", "MAX_SIZE = 120\f // 2", 60, 60)
        self.check_readers("py", "MAX_SIZE = 60 \\\n    + 95", None, 60)
        self.check_readers("py", "MAX_SIZE: int = 60 # // 2 + 95", 60, 60)

    def test_terminators_comments_and_continuations(self):
        for right, prefix in (("75\n + getLimit();", 75), ("120 // explanation\n\n /* comment */ - 60;", 120),
                              ("80\n * factor;", 80), ("80", 80), ("80.5;", 80)):
            with self.subTest(right=right):
                self.check_readers("java", "static final int MAX_SIZE = " + right, None, prefix)
        self.check_readers("java", "static final int MAX_SIZE = 75 /* note */\n ;", 75, 75)
        self.check_readers("java", "static final int MAX_SIZE =\n   75; // items", 75, 75, lines=(1, 2))
        self.check_readers("ts", "export const MAX_SIZE = 75\n// comment\n + 50", None, 75)
        self.check_readers("ts", "export const MAX_SIZE = 75 // items\nexport const ok = true", 75, 75)
        self.check_readers("go", "const MAX_SIZE = 75 // items", 75, 75)
        self.check_readers("php", "const MAX_SIZE = 75\n + 5;", None, 75)

    def test_bounded_addition_uses_complete_language_specific_literals(self):
        for expr, value in (("20 + 20", 40), ("0 + 0", 0), ("100+25", 125),
                            ("(0o100 + 0x10) + 1_000", 1080), ("999_999_998 + 1", 999999999),
                            ("1+2+3+4+5+6+7+8", 36)):
            with self.subTest(expr=expr):
                self.check_readers("py", f"MAX_SIZE = {expr} # + 50", value, value)
        self.check_readers("py", "MAX_SIZE = (60 +\n 20)", 80, 80, lines=(1, 2))
        self.check_readers("py", "MAX_SIZE = (\n 60\n +\n 20\n)", 80, 80, lines=(1, 2, 4))
        self.check_readers("java", "final int MAX_SIZE = 75\n + 50;", 125, 125, lines=(1, 2))
        self.check_readers("java", "final long MAX_SIZE = 0100L /* + 90 */ + 0x10;", 80, 80)

    def test_precedence_intermediate_values_and_language_specific_operators(self):
        for expression, value in (("2 * 15", 30), ("95 // 4", 23), ("100 // 7 * 2", 28),
                                  ("3 + 5 * 2", 13), ("(3 + 5) * 2", 16), ("2 << 1 + 3", 32),
                                  ("1 + 3 << 3 >> 1", 16), ("0b11 * 0x20 // 0o10", 12),
                                  ("1 << 29", 536870912), ("0 * 100", 0)):
            with self.subTest(expression=expression):
                self.check_readers("py", f"MAX_SIZE = {expression}", value, value)
        self.check_readers("py", "MAX_SIZE = (7 *\n 10 // 3)", 23, 23, lines=(1, 2))
        self.check_readers("java", "final long MAX_SIZE = 010L +\n 2 * 3;", 14, 14, lines=(1, 2))
        self.check_readers("java", "final int MAX_SIZE = 60 // 2\n ;", 60, 60)

    def test_typescript_hex_and_products_are_shared_by_all_readers(self):
        for expr, expected in (
            ("0x50", 80), ("0X2f", 47), ("2 * 9", 18), ("0xa * (2 * 3)", 60),
            ("7 /* items */ * 0", 0), ("0x3b9ac9ff", 999_999_999),
        ):
            with self.subTest(expr=expr):
                self.check_readers("ts", f"export const MAX_SIZE: number = {expr};", expected, expected)
        self.check_readers("ts", "const MAX_SIZE = 0xA\n * 7", 70, 70, lines=(1, 2))

    def test_typescript_sums_obey_precedence_and_grouping_in_each_reader(self):
        for expr, expected in (
            ("2 * 9 + 1", 19), ("3 + 4 * 7", 31), ("(3 + 4) * 7", 49),
            ("7 * (0x10 + 2)", 126), ("1 + 2 * (3 + 4) + 5", 20),
            ("0x10 /* base */ + 0X04", 20), ("999999998 + 1", 999_999_999),
        ):
            with self.subTest(expr=expr):
                self.check_readers("ts", f"export const MAX_SIZE: number = {expr};", expected, expected)

    def test_typescript_subtraction_is_bounded_and_single_line(self):
        for expression, value in (("8 - 3", 5), ("5 * (0x11 - 1)", 80), ("10 - 2 * 3 - 4", 0)):
            self.check_readers("ts", f"const MAX_SIZE: number = {expression};", value, value)
        for expression in ("2 - 3 + 5", "3 - -1", "9--1", "2 - 1n", "5 - '1'", "9 - n",
                           "9 -\n 3", "9\n - 3", "0x40000000 - 4", "500000000 * 2 - 2"):
            with self.subTest(expression=expression):
                self.check_readers("ts", f"const MAX_SIZE = {expression};", None, 8)

    def test_typescript_computed_guard_requires_the_definition_and_use(self):
        path = "Upload.ts"
        lines = ["const MAX_BYTES = 4 * (2 + 5);",
                 "if (data.length >= MAX_BYTES) throw new RangeError();"]
        for limit, refs, expected in (
            (27, [1, 2], "contradicted"), (28, [1, 2], "supported"),
            (28, [2], "insufficient_evidence"), (28, [1], "insufficient_evidence"),
        ):
            with self.subTest(limit=limit, refs=refs):
                citations = [f"S1:{n}" for n in refs]
                rule = {"text": f"data.length >= {limit} triggers RangeError", "citations": citations}
                result, = verify_rules([rule], {"path": path, "kind": "implementation"}, lines)["rules"]
                self.assertEqual(result["status"], expected)
                self.assertEqual(result["evidence"], citations if len(refs) == 2 else [])

    def test_typescript_requires_a_complete_bounded_number_expression(self):
        for expr in (
            "0x", "0x10n", "0x10L", "0x1_0", "0x3b9aca00", "0x10 as number", "0x10\n + 5",
            "0x10 ** 2", "1 << 2", "3 - 8", "2 * rate", "2 * getSize()", "2 * '9'",
            "2 * 3.5", "2 * 3n", "2 * -3", "2 *", "2 * 9\n * factor",
            "7 + '5'", "'5' + 7", "7 + `2` + 4", "7 + 2n", "7 + cost()", "7 + OTHER",
            "7 +", "+7", "7 ++ 2", "(7 + 2", "7 + 2)", "7 + 2\n * 3", "7 + 2\n + suffix",
            "(999999999 + 1) * 0", "1+" * 8 + "1", "(((((1 + 2)))))",
            "500000000 * 2 * 0", "1*" * 8 + "1", "(((((2 * 9)))))",
        ):
            with self.subTest(expr=expr):
                self.check_readers("ts", f"const MAX_SIZE = {expr};", None, 16)
        self.check_readers("ts", "const MAX_SIZE = 0x10;\nconst MAX_SIZE = 2 * n;", None, 16)
        self.check_readers("js", "const MAX_SIZE = 0x10 * 2;", None, 32)

    def test_go_integer_constants_accept_binary_literals_with_or_without_a_type(self):
        for declaration, expected in (
            ("MAX_SIZE = 0b1010", 10), ("MAX_SIZE int = 0B_1010_0101", 165),
            ("MAX_SIZE uint16 = 0b1111_0000", 240), ("MAX_SIZE int8 = 127", 127),
            ("MAX_SIZE byte = 0b11111111", 255), ("MAX_SIZE uint32 = 999999999", 999_999_999),
            ("MAX_SIZE int64 = 0b0", 0), ("MAX_SIZE /* size */ int = 42", 42),
        ):
            with self.subTest(declaration=declaration):
                self.check_readers("go", f"package app\nconst {declaration} // units", expected,
                                   expected, lines=(2,))

    def test_go_binary_requires_a_complete_literal_and_a_representable_integer_type(self):
        for kind, token in (
            ("int", "0b"), ("int", "0b_"), ("int", "0b__1"), ("int", "0b1_"),
            ("int", "0b1__0"), ("uint", "0b102"), ("int", "0b11L"), ("int", "0b11 + 1"),
            ("int", "0b11 << 2"), ("int", "0b1.1"), ("int", "0b1i"), ("int", "iota"),
            ("int8", "0b10000000"), ("byte", "256"), ("uint16", "65536"),
            ("float64", "0b11"), ("Count", "3"), ("uint64", bin(1_000_000_000)),
            ("int", "0B" + "0" * 64 + "1"),
        ):
            with self.subTest(kind=kind, token=token):
                self.check_readers("go", f"const MAX_SIZE {kind} = {token}", None, 3)
        self.check_readers("go", "const MAX_SIZE = 3\nconst MAX_SIZE int = 0b11", None, 3)
        self.check_readers("go", "const MAX_SIZE = 3\nconst MAX_SIZE Count = 3", None, 3)
        self.check_readers("ts", "const MAX_SIZE = 0b11;", None, 3)
        for path, source in (("App.ts", "const MAX_SIZE int = 3;"), ("App.go", "var MAX_SIZE int = 0b11"),
                             ("App.go", "var s = `\nconst MAX_SIZE int = 0b11\n`")):
            with self.subTest(path=path, source=source):
                self.assertFalse(_literals(path, source))
                self.assertFalse(list(extract(path, source, "App", False, set())))

    def test_go_package_constant_groups_preserve_type_and_source_line(self):
        for spec, expected in (("= 53", 53), ("int = 0o65", 53), ("uint8 = 0O_3_77", 255),
                               ("int16 = 0b1_000", 8), ("byte = 0o400", None), ("int8 = 0o200", None),
                               ("Count = 3", None), ("int = iota", None), ("= 5 + 2", None), ("", None)):
            with self.subTest(spec=spec):
                source = ("package app\nconst /* group */ (\n    unit = 1\n    // in bytes\n"
                          f"    MAX_SIZE {spec} // value\n)\n")
                self.check_readers("go", source, expected, expected or 1, lines=(5,))
        self.check_readers("go", "const MAX_SIZE = 0O_1_00", 64, 64)
        for bad in ("0o", "0o8", "0o_7_", "0o1__7", "0o__21", "0o30i", "077", "0o1 << 3",
                    oct(1_000_000_000), "0o" + "0" * 65):
            with self.subTest(bad=bad):
                self.check_readers("go", "const MAX_SIZE int = " + bad, None, 3)

    def test_go_groups_do_not_promote_locals_strings_or_incomplete_declarations(self):
        group = "const (\n MAX_SIZE int = 0o20\n)"
        for code in (f"func run() {{\n{group}\n}}", f"var doc = `\n{group}\n`",
                     f"/*\n{group}\n*/", group[:-1], group.replace("const", "var")):
            with self.subTest(code=code):
                self.assertFalse(_literals("app.go", code))
                self.assertFalse(list(extract("app.go", code, "App", False, set())))
        self.check_readers("go", group + "\nconst MAX_SIZE int = 16", None, 16)
        self.check_readers("go", "const MAX_SIZE = 16\nconst (\n MAX_SIZE = iota\n)", None, 16)

    def test_python_subtraction_preserves_bounds_and_precedence(self):
        for expr, expected in (("1 + 2 - 3", 0), ("18 - 3 - 2", 13), ("3 * (12 - 4) - 1", 23),
                               ("12 - 6 // 2", 9), ("1 << 5 - 2", 8)):
            with self.subTest(expr=expr):
                self.check_readers("py", f"MAX_SIZE = {expr}", expected, expected)
        self.check_readers("py", "MAX_SIZE = (17 * 2\n - 3)", 31, 31, lines=(1, 2))
        for expr in ("1 - 2 + 3", "10 - -1", "1_000_000_000 - 3", "500000000 * 2 - 1",
                     "-1 + 2", "3 - load()", "10 - 1.0", "10 -", "1 - True"):
            with self.subTest(expr=expr):
                self.check_readers("py", f"MAX_SIZE = {expr}", None, 10)

    def test_java_binary_subtraction_preserves_precedence_and_bounds(self):
        for expr, expected in (
            ("96 - 25", 71), ("100 - 10 - 2", 88), ("10 + 2 - 3 * 4", 0),
            ("7 * (35 - 18)", 119), ("0x40L - 2", 62), ("999999999 - 0", 999_999_999),
        ):
            with self.subTest(expr=expr):
                self.check_readers("java", f"final long MAX_SIZE = {expr};", expected, expected)
        for expr in ("9 - 10", "9 - 10 + 1", "500000000 * 2 - 1", "4--3", "4 - -3",
                     "10 - n", "10 - 1.5", "10 -", "10 -\n 2", "10 - 2\n * 3"):
            with self.subTest(expr=expr):
                self.check_readers("java", f"final int MAX_SIZE = {expr};", None, 10)

    def test_arithmetic_never_executes_or_ignores_unsupported_terms(self):
        for expr in ("1 + fn()", "1 + OTHER", "1 + True", "1 + '40'", "1 + 2 + 'x'",
                     "1 // 0", "1 // (2 * 0)", "1 << 999999999", "1 ** 2", "1 / 2", "1 < < 3",
                     "1 << 30 >> 1", "500000000 * 2 // 10", "1 << -2", "1 + 2 - 4", "1 + -2", "1 ++ 2", "+1 + 2",
                     "1 + 0.5", "1 + 2e3", "1 + 0100", "1 + 0x", "1 +", "1 + ()",
                     "1 + (2", "1 + 2)", "1 + 2(3)", "1 + 2; OTHER = 1", "1 + 2 if ok else 3",
                     "999999999 + 1", "1+" * 8 + "1", "(" * 5 + "1 + 2" + ")" * 5,
                     "1" + " " * 260 + "+ 2"):
            with self.subTest(expr=expr):
                self.check_readers("py", f"MAX_SIZE = {expr}", None, 1)
        for rhs in ("1 + 2", "1 + 2\n * n;", "1 << 2;", "1 + 08;", "1 + 2.0;", "1 + 2 + 0xffffffff;"):
            with self.subTest(rhs=rhs):
                self.check_readers("java", "final int MAX_SIZE = " + rhs, None, 1)

    def test_base_and_suffix_are_language_specific(self):
        for token, value in (("0100", 64), ("0", 0), ("0x50L", 80), ("0b101_0000", 80),
                             ("1_000", 1000), ("099", None), ("0o100", None), ("0xffffffff", None),
                             ("5_", None), ("1.5e3", None), ("1_000_000_000", None)):
            with self.subTest(token=token):
                self.check_readers("java", f"static final long MAX_SIZE = {token};", value, value or 0)
        self.check_readers("py", "MAX_SIZE = 0o100", 64, 64)
        self.check_readers("py", "MAX_SIZE = 0100", None, 100)
        self.check_readers("py", "MAX_SIZE = 40L", None, 40)
        self.check_readers("ts", "export const MAX_SIZE = 0100;", None, 100)

    def test_unreadable_duplicate_is_still_ambiguous(self):
        self.check_readers("py", "MAX_SIZE = 40\nMAX_SIZE = 120 // 2", None, 40)
        self.check_readers("java", "final int MAX_SIZE = 40;\nfinal int MAX_SIZE = getSize();", None, 40)

    def test_python_dependencies_preserve_each_declaration_and_citation(self):
        path = "BatchService.py"
        source = ("BASE_UNITS = (3 << 2) + 1\nRATE = 4\n"
                  "MIN_SIZE = (BASE_UNITS *\n            RATE)\nMAX_SIZE = MIN_SIZE + BASE_UNITS\n")
        self.assertEqual(_literals(path, source)["MAX_SIZE"], (65, 5))
        item, = (c for c in extract(path, source, "BatchService", False, set())
                 if c.title.startswith("MAX_SIZE "))
        self.assertEqual(item.title, "MAX_SIZE declares 65 (usage unverified)")
        self.assertEqual([(e.symbol, e.line) for e in item.evidence],
                         [("MAX_SIZE", 5), ("BASE_UNITS", 1), ("RATE", 2), ("MIN_SIZE", 3), ("MIN_SIZE", 4)])
        refs = [f"S1:{n}" for n in range(1, 6)]
        rules = [{"text": f"MAX_SIZE = {n}", "citations": refs} for n in (65, 64)]
        rules.extend({"text": "MAX_SIZE = 64", "citations": [r for r in refs if r != missing]}
                     for missing in refs)
        results = verify_rules(rules, {"path": path, "kind": "implementation"},
                               masked_lines(path, source))["rules"]
        self.assertEqual([r["status"] for r in results[:2]], ["supported", "contradicted"])
        for r in results[:2]:
            self.assertEqual((r["evidence"], r["unchecked_citations"]), (refs, []))
        for r in results[2:]:
            self.assertEqual((r["status"], r["reason"], r["evidence"]),
                             ("insufficient_evidence", "missing_definition", []))

    def test_dependencies_fit_the_draft_citation_budget(self):
        for length in (10, 11):
            lines = ["AMOUNT_0 = 7"] + [f"AMOUNT_{i} = AMOUNT_{i-1} + 1" for i in range(1, length - 1)]
            lines.append(f"MAX_SIZE = AMOUNT_{length - 2}")
            limits = _literals("example.py", "\n".join(lines))
            self.assertEqual(limits.get("MAX_SIZE"), (15, 10) if length == 10 else None)

    def test_python_dependency_resolution_abstains_on_ambiguity_or_unsafe_arithmetic(self):
        definition = "BASE = 10\nMAX_SIZE = BASE * 2\n"
        for text in (
            "MAX_SIZE = BASE * 2\nBASE = 10", "BASE = MAX_SIZE\nMAX_SIZE = BASE",
            "from settings import BASE\nMAX_SIZE = BASE * 2", "from settings import *\n" + definition,
            "BASE = 5\n" + definition, definition + "BASE += 1", definition + "del BASE",
            definition + "def f(BASE): return BASE", definition + "import tools as BASE",
            "if enabled:\n    BASE = 10\nMAX_SIZE = BASE * 2",
            "BASE = 10\nif enabled:\n    MAX_SIZE = BASE * 2",
            "BASE = 10\ndef f():\n    MAX_SIZE = BASE * 2",
            definition.replace("10", "False"), definition.replace("10", "load()"),
            definition.replace("10", "500000000"), definition.replace("BASE * 2", "BASE // 0"),
            definition.replace("BASE * 2", "BASE - 11 + 2"), "BASE = MAX_SIZE - 1\nMAX_SIZE = BASE - 1",
            definition.replace("BASE * 2", "BASE ** 2"), definition.replace("BASE * 2", "obj.BASE * 2"),
            definition.replace("BASE * 2", "BASE + other()"), definition.replace("10", "'10'"),
            definition.replace("10", "10\nrefresh()"), definition + "if (",
        ):
            with self.subTest(text=text):
                self.assertNotIn("MAX_SIZE", _literals("example.py", text))
                candidates = list(extract("example.py", text, "Example", False, set()))
                self.assertFalse(any(c.title.startswith("MAX_SIZE ") for c in candidates))
                refs = [f"S1:{n}" for n in range(1, len(text.splitlines()) + 1)]
                check, = verify_rules([{"text": "MAX_SIZE = 20", "citations": refs}],
                                      {"path": "example.py", "kind": "implementation"},
                                      masked_lines("example.py", text))["rules"]
                self.assertEqual(check["status"], "insufficient_evidence")

    def test_only_real_assignments_can_supply_a_limit(self):
        source = "fetch(\n MAX_SIZE = 60\n + 95\n)\nMAX_SIZE = 40"
        self.check_readers("py", source, 40, 40, lines=(5,))
        for quote in ("'''", '"""'):
            block = f"{quote}# ignore\nMAX_SIZE = 100\n{quote}\nMAX_SIZE = 40"
            self.check_readers("py", block, 40, 40, lines=(4,))
        self.check_readers("java", "final int MAX_SIZE = 40\n" + "\n" * 40 + " + 60;", None, 40)
