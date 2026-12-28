"""Point examples must identify the method and cover every operation."""
import unittest

from contractmesh.engine.draft_verification import verify_rules
from contractmesh.engine.referenced_anchors import masked_lines

ACCESS = """class Hall {
    static final int MAX_GUESTS = 25;
    void visit(int guests, boolean member) {
        if (guests >= MAX_GUESTS && !member) throw new Full();
    }
}"""
BATCH = """class PrintTask {
    static final int MAX_PAGES = 21;
    void run(int pages) {
        if (pages > MAX_PAGES) throw new Large();
        if (pages % 4 != 0) throw new Partial();
    }
}"""
PRICE = """class Call {
    int bill(int minutes) {
        return (minutes + 5) / 6;
    }
}"""
TEXT = """class Account {
    static final int MAX_LETTERS = 3;
    void validate(String handle) {
        if (handle.codePointCount(0, handle.length()) > MAX_LETTERS) throw new TooLong();
    }
}"""
QUEUE = """const MAX_ROWS: number = (5 + 3) * 2;
export class Grid {
    append(queued: number, incoming: number) {
        if (incoming + queued > MAX_ROWS) throw new RangeError();
    }
    grant(used: number, requested: number) {
        return Math.min(requested, MAX_ROWS - used);
    }
}"""
FARE = """BASE = 3
MAX_COST = BASE * 7
class Trip:
    def fare(self, rides):
        return min(max(0, rides - 3) * 5, MAX_COST)
"""


def scenario(method, arguments, expected):
    return {"method": method, "arguments": arguments, "expected": expected}


class ScenarioTests(unittest.TestCase):
    def check(self, code, claim, refs, ext="java", kind="code"):
        path = f"Demo.{ext}"
        key = "text" if isinstance(claim, str) else "scenario"
        rule = {key: claim, "citations": [f"S1:{n}" for n in refs]}
        report = verify_rules([rule], {"path": path, "kind": kind}, masked_lines(path, code), source=code)
        self.assertTrue(report["requires_human_review"])
        self.assertFalse(report["tests_executed"])
        return report["rules"][0]

    def test_integer_helper_must_be_pure_local_and_fully_cited(self):
        code = """class Pages {
    static final int PAGE_SIZE = 8;
    int pages(int n) {
        return (n + PAGE_SIZE - 1) / PAGE_SIZE;
    }
    int empty(int rows) {
        return pages(rows) * PAGE_SIZE - rows;
    }
}"""
        for count, expected in ((0, 0), (8, 1), (9, 2)):
            case = scenario("pages", {"n": count}, expected)
            self.assertEqual(self.check(code, case, [2, 3, 4])["status"], "supported")
        refs = [2, 3, 4, 6, 7]
        claim = "For 19 rows, empty returns 5."
        self.assertEqual(self.check(code, claim, refs)["status"], "supported")
        self.assertEqual(self.check(code, claim.replace("5.", "3."), refs)["status"], "contradicted")
        for removed in refs:
            self.assertEqual(self.check(code, claim, [n for n in refs if n != removed])["status"],
                             "insufficient_evidence")
        for change in (code.replace("int empty", "}\nclass B {\n    int empty"),
                       code.replace("return (n", "save(); return (n"),
                       code.replace("pages(rows)", "pages(rows + 1)"), code.replace("8;", "0;"),
                       code.replace("int empty", "int pages(long n) { return 1; }\n    int empty")):
            self.assertEqual(self.check(change, claim, range(1, 12))["status"], "insufficient_evidence")

    def test_explicit_string_operations_keep_bytes_and_units_distinct(self):
        code = """import java.nio.charset.StandardCharsets;
class Record {
    static final int BYTE_CAP = 6;
    void send(String name) {
        if (name.getBytes(StandardCharsets.UTF_8).length > BYTE_CAP) throw new Large();
    }
    int width(String name) {
        return name.strip().length();
    }
}"""
        for name, outcome in (("é🍕", "accepted"), ("aé🍕", "rejected")):
            claim = scenario("send", {"name": name}, outcome)
            result = self.check(code, claim, [3, 4, 5])
            self.assertEqual(result["status"], "supported")
            self.assertEqual(result["utf8_bytes"], len(name.encode("utf-8")))
            self.assertNotIn(name, str(result))
        for src in (code.replace("java.nio", "custom"), code.replace("UTF_8", "UTF_16"),
                    code.replace("void send", "Object StandardCharsets;\n    void send")):
            self.assertEqual(self.check(src, claim, range(1, 8))["status"], "insufficient_evidence")
        width = 'width returns 4 for the name " é 🍕 ".'
        self.assertEqual(self.check(code, width, [7, 8])["status"], "supported")
        self.assertEqual(self.check(code, width, [8])["status"], "insufficient_evidence")
        self.assertEqual(self.check(code.replace("strip", "trim"), width, [7, 8])["status"], "insufficient_evidence")

    def test_compound_guard_checks_the_total_and_relative_limit(self):
        code = QUEUE.replace("> MAX_ROWS", "> MAX_ROWS || incoming >= 3 * queued")
        for a, b, outcome in ((3, 8, "accepted"), (3, 9, "rejected"), (11, 6, "rejected")):
            case = scenario("append", {"queued": a, "incoming": b}, outcome)
            self.assertEqual(self.check(code, case, [1, 3, 4], "ts")["status"], "supported")
        for src in (code.replace("||", "&&"), code.replace("3 * queued", "3 * x"),
                    code.replace("3 * queued", "3 * queued || active")):
            self.assertEqual(self.check(src, case, [1, 3, 4], "ts")["status"], "insufficient_evidence")

    def test_python_remainder_and_independent_calls_require_explicit_operations(self):
        code = """def round_up(amount):
    units, extra = divmod(amount, 10)
    return units + int(extra > 4)
"""
        for amount, expected in ((14, 1), (15, 2), (20, 2)):
            case = scenario("round_up", {"amount": amount}, expected)
            self.assertEqual(self.check(code, case, [1, 2, 3], "py")["status"], "supported")
        for src in (code.replace("10", "0"), code.replace("extra >", "amount >"),
                    code + "int = other", code + "from math import divmod", code.replace("> 4", "> 4 < 6")):
            self.assertEqual(self.check(src, case, [1, 2, 3], "py")["status"], "insufficient_evidence")
        self.assertEqual(self.check(code, case, [1, 3], "py")["status"], "insufficient_evidence")
        claim = "Três chamadas independentes a fare com 5 viagens cada somam 30 créditos."
        result = self.check(FARE, claim, [1, 2, 4, 5], "py")
        self.assertEqual(result["status"], "supported")
        self.assertEqual(result["example"]["per_call"], 10)
        for src in (FARE.replace("return min", "self.update(); return min"), FARE.replace("rides -", "self.rides -")):
            self.assertEqual(self.check(src, claim, [1, 2, 4, 5], "py")["status"], "insufficient_evidence")

    def test_prose_examples_use_other_names_boundaries_and_counts(self):
        pairs = (
            (ACCESS, "java", [2, 4], "A group of 25 non-member guests can visit.",
             "A group of 25 member guests can visit."),
            (BATCH, "java", [2, 4, 5], "A print run of 14 pages succeeds.", "A print run of 16 pages succeeds."),
            (PRICE, "java", [2, 3], "A 13-minute call is billed as 2 blocks.", "A 13-minute call is billed as 3 blocks."),
            (TEXT, "java", [2, 4], 'The handle "A🌎b" is rejected.', 'The handle "A🌎b" is accepted.'),
            (QUEUE, "ts", [1, 3, 4], "With 10 queued rows, append accepts 7 more.", "With 10 queued rows, append accepts 6 more."),
            (QUEUE, "ts", [1, 6, 7], "With 13 slots used, grant returns 7 for a request of 7.",
             "With 13 slots used, grant returns 3 for a request of 7."),
            (FARE, "py", [1, 2, 4, 5], "A tarifa de 6 viagens é 30.", "A tarifa de 6 viagens é 15."),
        )
        for src, ext, refs, risk, control in pairs:
            with self.subTest(risk=risk):
                for text, status in ((risk, "contradicted"), (control, "supported")):
                    result = self.check(src, text, refs, ext)
                    self.assertEqual(result["status"], status)
                    self.assertFalse(result["unchecked_citations"])
                for missing in refs:
                    result = self.check(src, risk, [n for n in refs if n != missing], ext)
                    self.assertEqual((result["status"], result["evidence"]), ("insufficient_evidence", []))
                for variant in (risk[:-1] + " unless enabled.", "Possibly " + risk, risk[:-1] + "?"):
                    self.assertEqual(self.check(src, variant, refs, ext)["status"], "insufficient_evidence")

    def test_structured_inputs_do_not_depend_on_business_vocabulary(self):
        for src, ext, refs, method, args, actual, wrong in (
            (ACCESS.replace("visit", "check"), "java", [2, 3, 4], "check", {"member": False, "guests": 25},
             "rejected", "accepted"),
            (BATCH.replace("run(", "send("), "java", [2, 3, 4, 5], "send", {"pages": 24}, "rejected", "accepted"),
            (PRICE.replace("bill", "count"), "java", [2, 3], "count", {"minutes": 12}, 2, 3),
            (TEXT, "java", [2, 3, 4], "validate", {"handle": "a👋x"}, "accepted", "rejected"),
            (QUEUE, "ts", [1, 3, 4], "append", {"incoming": 7, "queued": 10}, "rejected", "accepted"),
            (QUEUE, "ts", [1, 6, 7], "grant", {"used": 13, "requested": 1}, 1, 3),
            (FARE.replace("fare", "estimate"), "py", [1, 2, 4, 5], "estimate", {"rides": 8}, 21, 25),
        ):
            with self.subTest(method=method):
                claim = scenario(method, args, actual)
                result = self.check(src, claim, refs, ext)
                self.assertEqual((result["status"], result["origin"]), ("supported", "agent"))
                self.assertEqual(result["example"]["method"], method)
                self.assertEqual(result["unchecked_citations"], [])
                self.assertEqual(self.check(src, scenario(method, args, wrong), refs, ext)["status"], "contradicted")
                for missing in refs:
                    self.assertEqual(self.check(src, claim, [n for n in refs if n != missing], ext)["status"],
                                     "insufficient_evidence")
                for other in (scenario(method.upper(), args, actual), scenario(method, {"x": 5}, actual)):
                    self.assertEqual(self.check(src, other, refs, ext)["status"], "insufficient_evidence")
                self.assertEqual(self.check(src, claim, refs, ext, "test")["reason"], "test_only")

    def test_scenarios_accept_cited_constants_without_requiring_limit_prefixes(self):
        priced = """FREE_TRIPS = 2
UNIT_COST = 4
DAILY_CAP = 21
def charge(trips):
    return min(max(0, trips - FREE_TRIPS) * UNIT_COST, DAILY_CAP)
"""
        for src, ext, refs, case in (
            (priced, "py", [1, 2, 3, 4, 5], scenario("charge", {"trips": 5}, 12)),
            (QUEUE.replace("MAX_ROWS", "CAPACITY"), "ts", [1, 6, 7],
             scenario("grant", {"used": 14, "requested": 5}, 2)),
            (BATCH.replace("MAX_PAGES", "PAPER_LIMIT"), "java", [2, 3, 4, 5],
             scenario("run", {"pages": 16}, "accepted")),
        ):
            with self.subTest(ext=ext):
                self.assertEqual(self.check(src, case, refs, ext)["status"], "supported")
                for missing in refs:
                    self.assertEqual(self.check(src, case, [n for n in refs if n != missing], ext)["status"],
                                     "insufficient_evidence")

    def test_java_unicode_follows_the_exact_operation(self):
        claim = 'The handle "A🌎b" is accepted.'
        result = self.check(TEXT, claim, [2, 4])
        self.assertEqual((result["code_points"], result["utf16_units"]), (3, 4))
        self.assertNotIn("A🌎b", str(result))
        length = TEXT.replace("handle.codePointCount(0, handle.length())", "handle.length()")
        self.assertEqual(self.check(length, claim, [2, 4])["status"], "contradicted")
        self.assertEqual(self.check(TEXT, 'The handle "éab" is accepted.', [2, 4])["status"], "contradicted")
        for change in (TEXT.replace("(0,", "(1,"), TEXT.replace("handle.length()", "other.length()"),
                       TEXT.replace("handle.length()", "handle.length() - 1"), "import custom.String;\n" + TEXT,
                       TEXT.replace("    }\n}", "        log();\n    }\n}")):
            self.assertEqual(self.check(change, claim, [2, 4])["status"], "insufficient_evidence")

    def test_guards_reject_ambiguity_non_boolean_flags_and_incomplete_methods(self):
        case = scenario("visit", {"member": False, "guests": 25}, "accepted")
        for code in (ACCESS.replace("&&", "||"), ACCESS.replace("!member", "!admin"),
                     ACCESS.replace("void", "int"), ACCESS.replace("boolean", "Boolean"),
                     ACCESS.replace("    }\n}", "        log();\n    }\n}"), ACCESS + "\n" + ACCESS):
            self.assertEqual(self.check(code, case, [2, 3, 4])["status"], "insufficient_evidence")
        for args in ({"member": 0, "guests": 25}, {"member": False, "guests": True}):
            self.assertEqual(self.check(ACCESS, scenario("visit", args, "accepted"), [2, 3, 4])["status"],
                             "insufficient_evidence")
        for src in (PRICE.replace("/ 6", "/ 0"), PRICE.replace("int minutes", "double minutes"),
                    PRICE.replace("+ 5", "+ fee"), PRICE.replace("return", "log(); return")):
            self.assertEqual(self.check(src, scenario("bill", {"minutes": 7}, 1), [2, 3])["status"],
                             "insufficient_evidence")

    def test_scenarios_reject_overloads_and_unrelated_or_shadowed_bindings(self):
        claim = scenario("visit", {"guests": 26, "member": False}, "accepted")
        for src in (
            ACCESS.replace("    }\n}", "    }\n    void visit(long n) {}\n}"),
            ACCESS.replace("    void visit", "}\nclass Other {\n    void visit"),
            ACCESS.replace("MAX_GUESTS = 25;", "MAX_GUESTS = 25;\n    void foo() {}").replace("int guests", "int count"),
            ACCESS.replace("static final int", "static final double"),
        ):
            with self.subTest(src=src):
                self.assertEqual(self.check(src, claim, [2, 3, 4, 5, 6])["status"], "insufficient_evidence")
        for src in (
            QUEUE.replace("const MAX_ROWS", "function other() {\nconst MAX_ROWS").replace("export class", "}\nexport class"),
            QUEUE + "\nclass Other {\n    append(x: string) {}\n}",
            QUEUE.replace("export class", "function scope(MAX_ROWS: number) {\nclass") + "\n}",
            QUEUE.replace("incoming + queued", "incoming + queued + 1"),
            QUEUE.replace("throw new RangeError();", "throw new RangeError(); log();"),
        ):
            with self.subTest(src=src):
                refs = [1, 2, 3, 4, 5, 6]
                self.assertEqual(self.check(src, "With 10 queued rows, append accepts 7 more.", refs, "ts")["status"],
                                 "insufficient_evidence")
        changed = QUEUE.replace("queued", "MAX_ROWS")
        shadow = scenario("append", {"incoming": 6, "MAX_ROWS": 1}, "accepted")
        self.assertEqual(self.check(changed, shadow, [1, 3, 4], "ts")["status"], "insufficient_evidence")

    def test_cap_and_free_tier_respect_operations_bindings_and_zero(self):
        for count, fare in ((0, 0), (3, 0), (4, 5), (12, 21)):
            result = self.check(FARE, scenario("fare", {"rides": count}, fare), [1, 2, 4, 5], "py")
            self.assertEqual(result["status"], "supported")
        trip = "A tarifa de 6 viagens é 15."
        for src in (FARE + "\nmax = other", FARE + "\nfrom a import min", FARE + "\nMAX_COST += 1",
                    FARE.replace("rides - 3", "3 - rides"), FARE.replace("max(0", "max(1"),
                    FARE.replace("return min", "rides += 1; return min"), FARE.replace(" * 5", " / 5"),
                    FARE.replace("fare(", "tax("), FARE.replace("class Trip:", "class Trip(Other):")):
            self.assertEqual(self.check(src, trip, [1, 2, 4, 5], "py")["status"], "insufficient_evidence")
        for changed in ("used - MAX_ROWS", "MAX_ROWS + used", "MAX_ROWS - debit", "MAX_ROWS - used + 1"):
            src = QUEUE.replace("MAX_ROWS - used", changed)
            case = scenario("grant", {"used": 10, "requested": 7}, 6)
            self.assertEqual(self.check(src, case, [1, 6, 7], "ts")["status"], "insufficient_evidence")
        for src in (QUEUE + "\nconst Math = custom;", QUEUE.replace("return Math", "return customMath")):
            case = scenario("grant", {"used": 10, "requested": 7}, 6)
            self.assertEqual(self.check(src, case, [1, 6, 7], "ts")["status"], "insufficient_evidence")
        for variant in ("With 10 queued boxes, append accepts 7 more.", "With 10 queued rows, remove accepts 7 more."):
            self.assertEqual(self.check(QUEUE, variant, [1, 3, 4], "ts")["status"], "insufficient_evidence")
