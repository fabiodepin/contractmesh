"""Concrete claims need a complete method and cited behavior."""
from __future__ import annotations

import unittest

from contractmesh.engine.draft_verification import verify_rules
from contractmesh.engine.referenced_anchors import masked_lines


ADMIT = """class Visit {
    static final int MIN_AGE = 8;
    static final int MAX_AGE = 16;
    void admit(int age, boolean accompanied) {
        if (age < MIN_AGE && !accompanied) throw new MissingAdult();
        if (age > MAX_AGE) throw new TooOld();
    }
}"""
SHIP = """class Parcel {
    static final int MIN_SIZE = 3;
    static final int MAX_SIZE = 5 * 6;
    void ship(int units) {
        if (units < MIN_SIZE) throw new Small();
        if (units > MAX_SIZE) {
            throw new Large();
        }
        if (units % 3 != 0) throw new Partial();
    }
}"""
CREDIT = """MIN_CART = 10
MAX_REWARD = MIN_CART * 2

class Customer:
    def credit(self, cents):
        if cents < MIN_CART:
            return 0
        return min(cents // 4, MAX_REWARD)
"""


class PointExampleTests(unittest.TestCase):
    def check(self, text, code, refs, path="Policy.java", kind="code"):
        rule = {"text": text, "citations": [f"S1:{i}" for i in refs]}
        result = verify_rules([rule], {"path": path, "kind": kind}, masked_lines(path, code), source=code)
        self.assertTrue(result["requires_human_review"])
        self.assertFalse(result["tests_executed"])
        return result["rules"][0]

    def test_age_and_companion_are_separate_inputs(self):
        for text, outcome in (
            ("An unaccompanied seven-year-old is admitted.", False),
            ("An accompanied seven-year-old is admitted.", True),
            ("An unaccompanied 8-year-old is admitted.", True),
            ("An accompanied 17-year-old is admitted.", False),
            ("Uma criança de 7 anos desacompanhada é admitida.", False),
            ("Uma criança de 7 anos acompanhada é admitida.", True),
        ):
            with self.subTest(text=text):
                check = self.check(text, ADMIT, [2, 3, 5, 6])
                self.assertEqual(check["status"], "supported" if outcome else "contradicted")
                self.assertEqual(check["example"]["outcome"], "accepted" if outcome else "rejected")
                self.assertEqual(check["unchecked_citations"], [])
        inverse = ADMIT.replace("age < MIN_AGE && !accompanied", "accompanied && age < MIN_AGE")
        result = self.check("An accompanied 6-year-old is admitted.", inverse, [2, 3, 5, 6])
        self.assertEqual(result["status"], "contradicted")

    def test_remainder_and_bounds_all_apply(self):
        for units, accepted in ((0, False), (3, True), (7, False), (9, True), (30, True), (33, False)):
            check = self.check(f"A shipment of {units} units succeeds.", SHIP, [2, 3, 5, 6, 7, 9])
            self.assertEqual(check["status"], "supported" if accepted else "contradicted")
            self.assertEqual(check["unchecked_citations"], [])
        check = self.check("Um envio de 11 unidades falha.", SHIP, [2, 3, 5, 6, 7, 9])
        self.assertEqual(check["status"], "supported")
        self.assertEqual(check["example"]["remainder"], 2)

    def test_partial_or_different_java_paths_are_inconclusive(self):
        shipment = "A shipment of 7 units succeeds."
        visit = "An unaccompanied 7-year-old is admitted."
        for text, code, refs in ((shipment, SHIP, [2, 3, 5, 6, 7, 9]), (visit, ADMIT, [2, 3, 5, 6])):
            for missing in refs:
                result = self.check(text, code, [line for line in refs if line != missing])
                self.assertEqual((result["status"], result["evidence"]), ("insufficient_evidence", []))
            for path, kind in (("X.java", "test"), ("X.ts", "code")):
                self.assertEqual(self.check(text, code, refs, path, kind)["status"], "insufficient_evidence")
            for variant in (text[:-1] + " unless waived.", "Never " + text, text + " Usually."):
                self.assertEqual(self.check(variant, code, refs)["status"], "insufficient_evidence")
        for before, after in (("&&", "||"), ("!accompanied", "!approved"), ("admit(", "inspect("),
                              ("boolean", "Boolean"), ("age >", "age + 2 >"), ("void", "int"),
                              ("if (age >", "log(); if (age >"), ("static final", "static")):
            self.assertEqual(self.check(visit, ADMIT.replace(before, after), [2, 3, 5, 6])["status"],
                             "insufficient_evidence")
        for before, after in (("units % 3", "units % 0"), ("!= 0", "!= 1"), ("units %", "count %"),
                              ("ship(", "quote("), ("Partial();", "Partial(); log();"),
                              ("    }\n}", "        charge();\n    }\n}"), ("throw new Large();", "return;")):
            self.assertEqual(self.check(shipment, SHIP.replace(before, after), [2, 3, 5, 6, 7, 9])["status"],
                             "insufficient_evidence")

    def test_credit_uses_guard_floor_and_cap(self):
        for cents, actual in ((9, 0), (10, 2), (47, 11), (48, 12), (128, 20)):
            for text, expected in (
                (f"Uma compra de {cents} centavos gera {actual} centavos de crédito.", "supported"),
                (f"A purchase of {cents} cents earns {actual + 1} cents of credit.", "contradicted"),
            ):
                check = self.check(text, CREDIT, [1, 2, 6, 7, 8], "purchase.py")
                self.assertEqual(check["status"], expected)
                self.assertEqual(check["example"]["credit"], actual)
                self.assertEqual(check["unchecked_citations"], [])

    def test_credit_does_not_assume_builtin_min_or_ignore_unknown_code(self):
        text = "A purchase of 47 cents earns 12 cents of credit."
        refs = [1, 2, 6, 7, 8]
        for missing in refs:
            self.assertEqual(self.check(text, CREDIT, [n for n in refs if n != missing], "x.py")["status"],
                             "insufficient_evidence")
        for old, new in (("min(", "max("), ("// 4", "/ 4"), ("// 4", "// 0"), ("// 4", "// factor"),
                         ("return 0", "return None"), ("credit(", "total("), ("cents", "dollars"),
                         ("class Customer:", "class Customer(Other):"), ("self, cents", "cents"),
                         ("< MIN_CART", "< MIN_CART or missing"), ("cents //", "amount //"),
                         ("return min", "cents += 1; return min"), ("MAX_REWARD =", "MAX_REWARD: str =")):
            with self.subTest(new=new):
                self.assertEqual(self.check(text, CREDIT.replace(old, new), refs, "x.py")["status"],
                                 "insufficient_evidence")
        for change in ("min = custom", "from x import min", "from x import *", "MAX_REWARD += 1",
                       "def credit(cents): return 3", "broken ("):
            self.assertEqual(self.check(text, CREDIT + "\n" + change, refs, "x.py")["status"],
                             "insufficient_evidence")
        for proposal in (text.replace("purchase", "refund"), text.replace("cents", "dollars"),
                         text.replace("earns", "could earn"), text[:-1] + " if approved."):
            self.assertEqual(self.check(proposal, CREDIT, refs, "x.py")["status"], "insufficient_evidence")
