"""Independent controls for optional operation-specific PR citations."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from contractmesh.engine.pr_passages import select_passages
from contractmesh.engine.pr_semantic import _authorization_lines, _changes


class PassageTests(unittest.TestCase):
    def refactoring(self, before, after, rule):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "rule.md").write_text(rule, encoding="utf-8")
            doc = {"id": "d", "path": "rule.md", "kind": "contract", "trust_level": "confirmed"}
            blobs = before.encode(), after.encode()
            rows, _ = _changes(*blobs, set())
            _, picks = select_passages(root, "Orders.java", *blobs, rows, [doc], {}, {"d"})
            return {(rows[i]["side"], rows[i]["line"], why)
                    for i, items in picks.items() for _, _, why in items}

    def test_removed_method_needs_unique_declaration_and_exact_owner(self):
        old = "class Orders {\n public void recordSale() { }\n}\n"
        new = "class Orders {\n}\n"
        rule = "Always use `Orders.recordSale` for checkout."
        self.assertEqual(self.refactoring(old, new, rule), {("merge_base", 2, "removed_method")})
        for other in (rule.replace("Orders.", ""), rule.replace("Orders.", "Returns.")):
            self.assertFalse(self.refactoring(old, new, other))
        self.assertFalse(self.refactoring(old, old.replace("()", "(int n)"), rule))
        overload = old.replace("\n}", "\n public void recordSale(int n) { }\n}")
        self.assertFalse(self.refactoring(overload, new, rule))

    def test_extraction_requires_same_guard_and_action_on_both_sides(self):
        predicate = "stock.hasUnits() && stock.isReserved()"
        old = ("class Orders {\n public void recordSale() {\n"
               f"  if ({predicate}) {{\n   ledger.commit();\n  }}\n }}\n}}\n")
        new = old.replace(f"if ({predicate})", f"final boolean ready = {predicate};\n  if (ready)")
        rule = "`Orders.recordSale` requires reserved units."
        self.assertEqual(self.refactoring(old, new, rule),
                         {(side, line, "extracted_guard") for side, line in
                          (("merge_base", 3), ("head", 3), ("head", 4))})
        for alt in (new.replace("commit", "revert"), new.replace("isReserved", "isLost"),
                    new.replace("if (ready)", "ready = true;\n  if (ready)"),
                    new.replace("if (ready)", "if (!ready)")):
            self.assertFalse(self.refactoring(old, alt, rule))
        self.assertFalse(self.refactoring(old, new, "Use `Orders.recordSale` for checkout."))
        self.assertFalse(self.refactoring(old.replace("hasUnits()", 'hasUnits("boxes")'),
                                          new.replace("hasUnits()", 'hasUnits("bags")'), rule))

    def test_optional_field_and_unrelated_paragraph_subject(self):
        rule = "`groupCode` is required when creating a group."
        code = "@RequestParam(required = false) String groupCode"
        self.assertFalse(self.select(code, rule))
        self.assertEqual(self.select(code.replace("false", "true"), rule)[1][0][0], "field_requirement")
        paragraph = ("Warehouse inventory is available for `REGION`. " + "Details. " * 48
                     + "`REGION` requires active stores.")
        self.assertFalse(self.select("region.getActiveStores();", paragraph))
        self.assertEqual(self.select("warehouse.region.getActiveStores();", paragraph)[1][0][0],
                         "qualified_rule")

    def test_real_authorization_precedes_routine_lines_but_never_pinned_lines(self):
        text = ("/*\n@PreAuthorize(fake)\n*/\n" + "if (valid) return;\n" * 12
                + "@PreAuthorize(check)\n// @PreAuthorize(other)\n").encode()
        coords = _authorization_lines("Controller.java", b"", text)
        self.assertEqual(coords, {("head", 16)})
        rows, why = _changes(b"", text, {("head", 15)}, coords)
        self.assertEqual((why, len(rows)), ("line_limit", 10))
        self.assertEqual([r["line"] for r in rows[-2:]], [15, 16])
        self.assertFalse(_authorization_lines("Controller.java", text, text))
        self.assertFalse(_authorization_lines("Controller.java", b"", text + b"\0"))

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

    def test_method_needs_the_changed_call_not_the_owner_or_another_step(self):
        body = "private void processOrder() {\n  %s\n  ledger.bookPayment();\n}"
        rule = "`OrderService.processOrder` must book payment for the invoice before dispatch."
        for statement in ("if (orderService != null && !bookOrder) {", "order.getId(),",
                          "enrichOrderModelWithAddress(order);", "payment.cancelPayment(invoice);",
                          "} catch (OrderService.PaymentException e) {", "// ledger.bookPayment();"):
            with self.subTest(statement=statement):
                self.assertFalse(self.select(body % statement, rule, numbers=(2,)))
        for statement in ("ledger.bookPayment();", "payment.book();"):
            self.assertEqual(self.select(body % statement, rule, numbers=(2,))[2][0][0], "method")
        rule = "`processOrder` must call `reserveItems` before dispatch."
        self.assertEqual(self.select(body % "stock.reserveItems();", rule, numbers=(2,))[2][0][0], "method")
        rule = "`processOrder` skips Courier lookups for an invalid postcode."
        call = "provider.lookupViaCourier(address.getPostcode());"
        self.assertEqual(self.select(body % call, rule, numbers=(2,))[2][0][0], "method")
        self.assertFalse(self.select(body % call.replace("Courier", "Partner"), rule, numbers=(2,)))

    def test_authorization_prefers_a_rule_for_the_documented_resource_and_action(self):
        code = '@PutMapping("/orders/{id}")\n@CheckAuthorize(area = Area.ORDERS, action = Action.EDIT)'
        route = "| PUT | `/orders/{id}` | Replace order |"
        rule = "Writes require permission `ORDERS:WRITE`."
        wrong = ("Deletes require `ORDERS:DELETE`.\nWrites require `INVOICES:WRITE`.\n"
                 "PUT /internal requires `ORDERS:WRITE`.\n")
        doc = wrong + route + "\n" + rule
        (reason, q), = self.select(code, doc, numbers=(2,))[2]
        self.assertEqual((reason, q["text"]), ("route_permission", rule))
        self.assertIn(route, [s["text"] for s in self.pool])
        exact = "Edits require `ORDERS:EDIT`."
        self.assertEqual(self.select(code, doc + "\n" + exact, numbers=(2,))[2][0][1]["text"], exact)
        self.assertFalse(self.select(code, doc.replace("PUT |", "GET |"), numbers=(2,)))
        self.assertEqual(self.select(code, wrong + route, numbers=(2,))[2][0][0], "route_context")
        for replacement in ('@Operation(summary="Edit")', '// @CheckAuthorize(action=Action.EDIT)',
                            'String note = "@CheckAuthorize(area=Area.ORDERS, action=Action.EDIT)";'):
            result = self.select(code.splitlines()[0] + "\n" + replacement, doc, numbers=(2,))
            self.assertNotIn("route_permission", [r for r, _ in result.get(2, [])])

    def test_literal_pre_authorization_rejects_ambiguous_and_unrelated_permissions(self):
        code = """@DeleteMapping("/orders/{id}")
@PreAuthorize("hasAuthority('PERMISSION_ORDERS:DELETE')")"""
        route = "DELETE /orders/{id} removes an order."
        doc = route + "\nDelete needs `ORDERS:DELETE`."
        result = self.select(code, doc, numbers=(2,), side="merge_base")
        self.assertEqual(result[2][0][0], "route_permission")
        for alt in (code.replace("ORDERS", "OPEN_ORDERS"), code.replace("DELETE", "CREATE"),
                    code.replace("hasAuthority", "!hasAuthority"), code.replace("hasAuthority", "hasAnyAuthority")):
            self.assertEqual(self.select(alt, doc, numbers=(2,))[2][0][0], "route_context")

    def test_export_requires_explicit_inheritance_and_a_unique_endpoint_in_its_section(self):
        code = '@GetMapping("/orders/export")\n@CheckAuthorize(action=Act.EXPORT, area=Area.ORDERS)'
        intro = "## Operations\n| GET | `/orders/export` | Render CSV |\nRead requires `ORDERS:READ`.\n"
        rule = "Export query: limit to 300 items. Same authorization as list."
        filler = "Orders export format details.\n" * 8
        result = self.select(code, intro + filler + rule, numbers=(2,))
        self.assertEqual((result[2][0][0], result[2][0][1]["text"]), ("route_authorization", rule))
        for other in ("## Other\n" + rule, "GET /other/export\n" + rule, "POST /orders/export\n" + rule,
                      "```\n" + rule + "\n```", "<!-- " + rule + " -->", "Export query: same filters as list.",
                      "GET /orders/dashboard uses the same auth as list."):
            with self.subTest(other=other):
                result = self.select(code, intro + other, numbers=(2,))
                self.assertEqual(result[2][0][0], "route_context")

    def test_authorization_window_keeps_the_endpoint_when_possible_and_late_conditions(self):
        code = '@GetMapping("/orders/summary")\n@CheckAuthorize(action=Act.VIEW, area=Area.ORDERS)'
        prefix = "  `GET /orders/summary` returns counts. "
        clause = "Same auth as list; staff only."
        for count in (1, 80):
            text = prefix + "More details. " * count + clause + " More examples." * 32
            result = self.select(code, text, numbers=(2,))
            (why, q), = result[2]
            self.assertEqual(why, "route_authorization")
            self.assertIn(clause, q["text"])
            self.assertEqual(q["column"], 3 if count == 1 else text.index(clause) + 1)
            self.assertTrue(q["truncated"])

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
