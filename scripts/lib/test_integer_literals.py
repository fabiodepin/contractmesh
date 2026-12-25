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
        checks = verify_rules(
            [{"text": f"MAX_SIZE = {number}", "citations": citations} for number in (claim, claim + 1)],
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
        self.check_readers("py", source, None, 60, lines=(5,))
        self.check_readers("py", "MAX_SIZE = 120 // 2", None, 120)
        self.check_readers("py", "MAX_SIZE = 120\f // 2", None, 120)
        self.check_readers("py", "MAX_SIZE = 60 \\\n    + 95", None, 60)
        self.check_readers("py", "MAX_SIZE: int = 60 # // 2 + 95", 60, 60)

    def test_terminators_comments_and_continuations(self):
        for right, prefix in (("75\n + 50;", 75), ("120 // explanation\n\n /* comment */ - 60;", 120),
                              ("80\n * 2;", 80), ("80", 80), ("80.5;", 80)):
            with self.subTest(right=right):
                self.check_readers("java", "static final int MAX_SIZE = " + right, None, prefix)
        self.check_readers("java", "static final int MAX_SIZE = 75 /* note */\n ;", 75, 75)
        self.check_readers("java", "static final int MAX_SIZE =\n   75; // items", 75, 75, lines=(1, 2))
        self.check_readers("ts", "export const MAX_SIZE = 75\n// comment\n + 50", None, 75)
        self.check_readers("ts", "export const MAX_SIZE = 75 // items\nexport const ok = true", 75, 75)
        self.check_readers("go", "const MAX_SIZE = 75 // items", 75, 75)
        self.check_readers("php", "const MAX_SIZE = 75\n + 5;", None, 75)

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

    def test_only_real_assignments_can_supply_a_limit(self):
        source = "fetch(\n MAX_SIZE = 60\n + 95\n)\nMAX_SIZE = 40"
        self.check_readers("py", source, 40, 40, lines=(5,))
        for quote in ("'''", '"""'):
            block = f"{quote}# ignore\nMAX_SIZE = 100\n{quote}\nMAX_SIZE = 40"
            self.check_readers("py", block, 40, 40, lines=(4,))
        self.check_readers("java", "final int MAX_SIZE = 40\n" + "\n" * 40 + " + 60;", None, 40)
