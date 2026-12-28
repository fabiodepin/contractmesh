"""Independent controls for optional operation-specific PR citations."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from contractmesh.engine.pr_passages import select_passages


class PassageTests(unittest.TestCase):
    def select(self, source, *documents, path="src/Worker.java", numbers=(1,), pinned=(), side="head"):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            docs = []
            for i, text in enumerate(documents):
                name = f"rule-{i}.md"
                (root / name).write_text(text, encoding="utf-8")
                docs.append({"id": str(i), "path": name, "kind": "contract", "trust_level": "confirmed"})
            rows = [{"line": n, "side": side, "text": source.splitlines()[n - 1]} for n in numbers]
            blobs = (b"", source.encode()) if side == "head" else (source.encode(), b"")
            preferred = {(path, key): lines for key, lines in pinned}
            pool, picks = select_passages(root, path, *blobs, rows, docs, preferred, {d["id"] for d in docs})
            self.assertLessEqual(len({key for key, _, _ in pool}), 3)
            quotes = {}
            for key, span, quote in pool:
                self.assertLessEqual(sum(k == key for k, _, _ in pool), 5)
                self.assertLessEqual(len(quote["text"]), 400)
                col = quote["column"] - 1
                actual = documents[int(key)].splitlines()[quote["line"] - 1]
                self.assertEqual(actual[col:col + len(quote["text"])], quote["text"])
                quotes[key, span] = quote
            self.assertTrue(all(len(items) <= 2 for items in picks.values()))
            self.pool = list(quotes.values())
            return {numbers[i]: [(reason, quotes[k, s]) for k, s, reason in items] for i, items in picks.items()}

    def test_route_uses_verb_root_and_table_row_before_document_limit(self):
        code = '@RequestMapping("/orders")\n@GetMapping("/{id}/notes")\n@Operation(summary="Read")'
        wrong = "Read the notes in the webhook.\n| POST | `/orders/{id}/notes` |\n"
        table = ("## History\n| Verb | Endpoint |\n| --- | --- |\n"
                 "| GET | `/orders/{id}/notes/archive` |\n| GET | `/orders/{id}/notes` |\n")
        result = self.select(code, wrong, wrong, wrong, wrong, "Unused payload\n" * 9 + table,
                             numbers=(3,), pinned=(("0", {1}),))
        (reason, hit), = result[3]
        self.assertEqual((reason, hit["doc_id"], hit["line"]), ("route", "4", 14))
        self.assertEqual((hit["section_line"], hit["table_header_line"]), (10, 11))
        self.assertTrue(any(q["doc_id"] == "0" and q["line"] == 1 for q in self.pool))
        for unrelated in (wrong, "GET /orders/{id}/notes/archive", "GET /customers/{id}/notes"):
            self.assertFalse(self.select(code, unrelated, numbers=(3,)))

    def test_late_sentence_keeps_qualification_and_source_coordinates(self):
        source = "private void refreshStock() {\n  inventory.readWarehouse();\n}"
        rule = "`refreshStock` must not read warehouse data unless the order is open."
        body = "   " + "Background. " * 70 + rule + " Later material." * 12
        for side in ("head", "merge_base"):
            result = self.select(source, body, side=side, numbers=(2,))
            (why, hit), = result[2]
            self.assertEqual((why, hit["text"], hit["column"]), ("method", rule, body.index(rule) + 1))
            self.assertTrue(hit["truncated"])
        self.assertFalse(self.select(source.replace("refreshStock", "otherMethod"), body, numbers=(2,)))

    def test_quoted_field_requires_matching_constraint_or_conditional_value(self):
        rule = "## Payment\nRequire `accountCode` when opening a wallet."
        check = "accountCode: validator.required()"
        self.assertEqual(self.select(check, rule)[1][0][0], "field_requirement")
        self.assertFalse(self.select(check, "Reports can display `accountCode`."))
        change = "allowSync: editor.mode === 'LOCAL' ? false : editor.allowSync,"
        other = "Import default for `allowSync` is false in LOCAL mode."
        line = "The editor exposes `allowSync`. " + "Layout. " * 60 + "LOCAL mode forces `false` on save."
        (why, q), = self.select(change, other, line, path="src/panel.ts")[1]
        self.assertEqual((why, q["doc_id"], q["text"]), ("conditional_field", "1", "LOCAL mode forces `false` on save."))
        for bad in (other, line.replace("LOCAL", "REMOTE"), line.replace("false", "true"),
                    line.replace("allowSync", "otherField")):
            self.assertFalse(self.select(change, bad, path="src/panel.ts"))

    def test_abstains_on_weak_context_and_hidden_or_nonproduction_mentions(self):
        code = "if (Event.SAVE_NOTE.equals(value)) {}"
        doc = "- `SAVE_NOTE`: retain the original author."
        for raw in ("---\ntitle: SAVE_NOTE\n---", "```ts\n" + doc + "\n```", "<!-- " + doc + " -->",
                    "> " + doc, "**Status:** SAVE_NOTE", "## SAVE_NOTE", "Other changes only."):
            self.assertFalse(self.select(code, raw))
        for text in ("// " + code, "var msg = 'SAVE_NOTE'", "import Event.SAVE_NOTE;", "return value;"):
            self.assertFalse(self.select(text, doc))
        self.assertFalse(self.select(code, doc, path="tests/Worker.java"))
        self.assertFalse(self.select("var field = editor.accountCode;", "Display `accountCode`."))

    def test_state_neighbours_must_share_owner_and_member_path_needs_all_parts(self):
        rule = "`OPEN` and `CLOSED` must count toward the total."
        source = "sum(Status.OPEN,\n    Status.CLOSED);"
        self.assertEqual(self.select(source, rule)[1][0][0], "state_pair")
        self.assertFalse(self.select(source.replace("Status.CLOSED", "Other.CLOSED"), rule))
        source = "const result = loadInvoices()\nconst body = result.items"
        self.assertEqual(self.select(source, "Read `result.body.items`.")[1][0][0], "member_path")
        self.assertFalse(self.select(source, "Read `result.body.other`."))

    def test_distinct_documents_and_fixed_budget_with_pinned_evidence(self):
        rule = "- `REVIEW_ORDER`: requires two approvals."
        source = "if (operation == Task.REVIEW_ORDER) {}"
        result = self.select(source, rule, rule + " Verify both.", rule + " Test.")
        self.assertEqual(len({q["doc_id"] for _, q in result[1]}), 2)
        rows = [f"Action.EMIT_EVENT_{n}();" for n in range(9)]
        rules = [f"- `EMIT_EVENT_{n}`: notify the customer." for n in range(9)]
        self.select("\n".join(rows), "\n".join(rules), pinned=(("0", {8, 9}),), numbers=range(1, 10))
        self.assertEqual(len(self.pool), 5)
        self.assertTrue({8, 9} <= {q["line"] for q in self.pool})

    def test_scoped_action_requires_operation_terms_and_the_matching_scope(self):
        source = "private void collectRegions() {\n    if (stock.getRegion() == StockScope.LOCAL) {}\n}"
        rule = "For `LOCAL` stock, each region must be counted separately."
        self.assertEqual(self.select(source, rule, numbers=(2,))[2][0][0], "scoped_constant")
        for wrong in (rule.replace("LOCAL", "GLOBAL"), "`LOCAL` stock needs approval.",
                      "For region owners, stock levels are updated at midnight."):
            self.assertFalse(self.select(source, wrong, numbers=(2,)))

    def test_rule_label_requires_subject_and_an_obligation(self):
        source = "validateInvoiceCurrency(tax, currency);"
        rule = "2. TAX rules must preserve invoice currency."
        self.assertEqual(self.select(source, rule)[1][0][0], "qualified_rule")
        for wrong in ("TAX is reported per invoice.", "TAX must be reported.",
                      "2. FEE rules must preserve invoice currency."):
            self.assertFalse(self.select(source, wrong))

    def test_section_breaks_ties_between_table_rows_without_creating_a_match(self):
        source = "if (parcel.action == Event.PREPARE_BOX) {}"
        table = "| Action | Effect |\n| --- | --- |\n| `PREPARE_BOX` | Verify contents. |\n"
        result = self.select(source, "## Returns\n" + table + "## Parcel\n" + table)
        (why, q), = result[1]
        self.assertEqual((why, q["line"], q["section_line"], q["table_header_line"]), ("constant", 8, 5, 6))
        self.assertFalse(self.select(source, "## Parcel\n" + table.replace("PREPARE_BOX", "REPORT_COST")))
