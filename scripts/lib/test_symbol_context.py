"""Regression tests for document intent before code, test and import resolution."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from contractmesh.cli.symbols import doctor_symbols, symbol_report
from contractmesh.engine.build_contract_crosslinks import iter_document_mentions
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import impact_analysis, load_index

CONFIG = """name: demo
repos:
  - path: .
    name: demo
docs:
  contracts:
    - docs/contracts
index:
  mode: allowlist
  include:
    - docs/**
    - src/**
  exclude:
    - src/private/**
  drift: true
"""


class TestSymbolContext(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.write("contractmesh.yml", CONFIG)
        self.write(".contractmeshignore", "src/ignored/**\n")

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def build(self, body):
        self.write("docs/contracts/demo.md", body)
        self.assertTrue(sync_index(self.root, quiet=True))
        self.manifest, self.local = load_index(self.root)
        self.report = symbol_report(self.root)
        self.doc = next(d for d in self.manifest["documents"] if d["path"] == "docs/contracts/demo.md")
        self.conflicts = [i for i in self.manifest.get("drift_findings", [])
                          if i["drift_type"] == "declared_absence"]
        return {i["symbol"]: i for i in self.doc["symbol_diagnostics"]}

    def impacted(self, symbol):
        result, error = impact_analysis(self.root, self.manifest, self.local, symbol=symbol)
        self.assertIsNone(error)
        return [d["path"] for d in result["contracts"]]

    def test_export_form_is_distinct_from_declaration_and_module_scope(self):
        path = "src/BrushView.ts"
        named = "This module does not export `BrushView` by name."
        default = "This module does not export `BrushView` as its default."
        for declaration, risk, control in (("export class", named, default), ("export default class", default, named)):
            with self.subTest(declaration=declaration):
                self.write(path, f"// export class BrushView\n{declaration} BrushView {{}}")
                self.assertTrue(self.build(risk)["BrushView"]["possible_contradiction"])
                self.assertNotIn("BrushView", self.build(control))
                self.assertTrue(self.doc["code_anchors"])
        self.write(path, "class BrushView {}\nexport { BrushView as Other };")
        self.assertEqual(self.build(named)["BrushView"]["reason"], "unverified_claim")
        self.assertTrue(self.doc["code_anchors"])
        self.assertEqual(self.report["symbol_review"]["pending"], 1)
        self.assertFalse(self.conflicts)

    def test_java_level_uses_masked_braces_and_paths_stay_exact(self):
        self.write("src/Box.java", 'class Box {\n    String key = "}";\n    class WidgetView {}\n}')
        self.assertTrue(self.build("There is no nested class named `WidgetView` in this file.")
                        ["WidgetView"]["possible_contradiction"])
        self.assertNotIn("WidgetView", self.build("There is no top-level class named `WidgetView` in this file."))
        move = "After the move, the class `WidgetView` is no longer defined in src/Box.java."
        self.assertTrue(self.build(move)["WidgetView"]["possible_contradiction"])
        for control in (move.replace("src/", "src/old/"), move.replace("After the move", "If enabled")):
            self.assertNotIn("WidgetView", self.build(control))

    def test_exclusive_subject_must_select_the_distinct_other_item(self):
        self.write("src/PageView.py", "class PageView:\n    pass")
        text = "Dos dois itens, a classe `PageView` e a lista global, apenas a lista existe neste módulo."
        self.assertTrue(self.build(text)["PageView"]["possible_contradiction"])
        for control in ("classe", "tarefa", "lista ou a classe"):
            self.assertNotIn("PageView", self.build(text.replace("lista existe", control + " existe")))

    def test_absent_page_detects_conflict_without_promoting_it(self):
        text = "There is **no** security menu and **no** `TenantSecurityPage`."
        self.assertEqual(self.build(text)["TenantSecurityPage"]["category"], "absence")
        self.assertFalse(self.conflicts)
        self.write("src/pages/TenantSecurityPage.tsx", "export function TenantSecurityPage() {}")
        issue = self.build(text)["TenantSecurityPage"]
        self.assertEqual(issue["reason"], "context_only")
        self.assertTrue(issue["possible_contradiction"])
        self.assertEqual(self.conflicts[0]["path"], self.doc["path"])
        self.assertEqual(self.conflicts[0]["candidates"], ["src/pages/TenantSecurityPage.tsx"])
        self.assertFalse(self.doc["code_anchors"])
        self.assertEqual(self.impacted("TenantSecurityPage"), [])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(doctor_symbols(self.root, False), 0)
        self.assertIn("[WARN]", out.getvalue())
        self.assertFalse(sync_index(self.root, quiet=True))

    def test_runtime_fallback_keeps_reference_and_real_absence_still_warns(self):
        self.write("src/SessionContext.java", "public class SessionContext {}")
        self.write("src/OldContext.java", "public class OldContext {}")
        issues = self.build("""Sem `SessionContext` de utilizador, `resolveZone` cai no valor padrão.
Sem `OldContext`. Não reintroduzir `OldContext`.""")
        self.assertNotIn("SessionContext", issues)
        self.assertEqual(self.impacted("SessionContext"), [self.doc["path"]])
        self.assertEqual([i["symbol"] for i in self.conflicts], ["OldContext"])
        self.assertTrue(issues["OldContext"]["possible_contradiction"])
        self.assertNotIn("SessionContext", self.doc["symbol_mentions"])

    def test_declaration_claims_flag_matching_code_in_both_languages(self):
        claims = (
            "The class `OldPanel` **no longer exists**.",
            "A classe `OldPanel` deixou de existir no código.",
            "The implementation of `OldPanel` has already been deleted.",
            "There is no declaration of `OldPanel` in this repository.",
            "`OldPanel` já foi removida do projeto.",
            "The codebase does not define `OldPanel`.",
            "Não há **definição** de `OldPanel` neste repositório.",
            "No implementation of `OldPanel`.",
            "O projeto não declara mais `OldPanel`.",
            "`OldPanel` não existe mais.",
            "Este repositório não implementa `OldPanel`.",
            "A implementação de `OldPanel` foi excluída.",
            "This repo  no longer declares `OldPanel`.",
            "Não existe uma implementação de `OldPanel`.",
            "We deleted `OldPanel` from our codebase.",
        )
        self.write("src/view.tsx", "export class OldPanel {}")
        for claim in claims:
            with self.subTest(claim=claim):
                issue = self.build("## Inventory\n" + claim).get("OldPanel")
                self.assertIsNotNone(issue)
                self.assertTrue(issue["possible_contradiction"])
                self.assertEqual(issue["evidence"], "absence on document line 2")
                self.assertEqual(issue["candidates"], ["src/view.tsx"])
                self.assertEqual([c["symbol"] for c in self.conflicts], ["OldPanel"])
                self.assertEqual(self.report["symbol_review"]["pending"], 1)
                self.assertFalse(self.doc["code_anchors"])

    def test_module_and_package_claims_require_a_matching_declaration(self):
        self.write("contractmesh.yml", CONFIG.replace("    - src/**", "    - src/**\n    - internal/**"))
        self.write("internal/orders/records.go", "package orders\ntype Parcel struct {}\nfunc Ship() {}")
        self.write("src/ColorStore.ts", "export class ColorStore {}")
        self.write("src/Queue.py", "class JobQueue:\n    pass")
        for claim, name in (
            ("The type `Parcel` has been removed from this package.", "Parcel"),
            ("A definição de `Parcel` não existe mais neste pacote.", "Parcel"),
            ("There is no function called `Ship` in this package.", "Ship"),
            ("This module no longer declares `ColorStore`.", "ColorStore"),
            ("`JobQueue` has been deleted from this module.", "JobQueue"),
            ("O módulo já não contém a classe `JobQueue`.", "JobQueue"),
            ("Este pacote não contém mais o tipo `Parcel`.", "Parcel"),
        ):
            with self.subTest(claim=claim):
                issue = self.build(claim)[name]
                self.assertTrue(issue["possible_contradiction"])
                self.assertEqual([c["symbol"] for c in self.conflicts], [name])
                self.assertFalse(self.doc["code_anchors"])
        for claim, name in (
            ("The function `Parcel` does not exist in this repository.", "Parcel"),
            ("There is no function called `Parcel` in this package.", "Parcel"),
            ("The interface `Parcel` is absent from this package.", "Parcel"),
            ("O pacote já não contém a classe `Parcel`.", "Parcel"),
            ("The type `Ship` no longer exists.", "Ship"),
            ("The interface `ColorStore` no longer exists.", "ColorStore"),
            ("A interface `ColorStore` foi excluída deste módulo.", "ColorStore"),
            ("This module no longer uses `ColorStore` as its default export.", "ColorStore"),
            ("Has `JobQueue` been deleted from this module?", "JobQueue"),
            ("O exemplo da documentação já não contém a classe `JobQueue`.", "JobQueue"),
            ("If `JobQueue` was removed from this module, stop.", "JobQueue"),
            ("`JobQueue` was removed from this module, but was restored.", "JobQueue"),
        ):
            with self.subTest(claim=claim):
                self.assertNotIn(name, self.build(claim))
                self.assertFalse(self.conflicts)
                self.assertEqual(self.impacted(name), [self.doc["path"]])

    def test_scoped_missing_predicates_require_the_declaration_as_subject(self):
        self.write("src/widgets/ClockView.ts", "export class ClockView { start() {} }")
        self.write("src/history/AuditService.py", "class AuditService:\n    pass")
        issues = self.build("""A classe `ClockView` não está mais definida neste módulo.
The declaration of `AuditService` is missing from src/history/AuditService.py.
A definição de `AuditService` está ausente em `src/history`.""")
        self.assertEqual(issues["ClockView"]["evidence"], "absence on document line 1")
        self.assertEqual(issues["AuditService"]["evidence"], "absence on document lines 2, 3")
        self.assertEqual(issues["AuditService"]["candidates"], ["src/history/AuditService.py"])
        self.assertEqual(len(self.doc["symbol_mentions"]["AuditService"]), 2)
        self.assertEqual({i["symbol"] for i in self.conflicts}, {"ClockView", "AuditService"})
        self.assertFalse(self.doc["code_anchors"])
        for claim in (
            "O método stop da classe `ClockView` não está mais definido neste módulo.",
            "A classe `ClockView` não está mais definida na sessão.",
            "Se a classe `ClockView` não está mais definida neste módulo, avise.",
            "A interface `ClockView` não está mais definida neste módulo.",
            "A classe `ClockView` não está mais definida neste módulo?",
            "A classe `ClockView` não está mais definida neste módulo, exceto na versão atual.",
            "If disabled, the class `ClockView` is missing from this module.",
            "The declaration of `ClockView` is missing from src/widgets, unless enabled.",
            "The declaration of `ClockView` is missing from src/archive/ClockView.ts.",
            "The declaration of `ClockView` is missing from the registry.",
            "The last instance of `ClockView` is missing from this module.",
            "`ClockView` is missing.",
            "A definição de `ClockView` está ausente em src/widget.",
            "A definição de `ClockView` está ausente em src/widgets-old.",
            "A definição de `ClockView` está ausente em src/../src/widgets.",
            "A definição de `ClockView` está ausente em src/widgets, mas voltou.",
        ):
            with self.subTest(claim=claim):
                self.assertNotIn("ClockView", self.build(claim))
                self.assertFalse(self.conflicts)
                self.assertEqual(self.impacted("ClockView"), [self.doc["path"]])

    def test_scoped_absence_honors_a_restoration_and_an_independent_reference(self):
        self.write("src/history/AuditService.py", "class AuditService:\n    pass")
        missing = "The declaration of `AuditService` is missing from src/history/AuditService.py."
        for claim in (
            missing + " It was restored.",
            missing + "\nIt has since been restored.",
            "A classe `AuditService` não está mais definida neste módulo. Ela foi restaurada.",
            "A definição de `AuditService` está ausente em src/history.\nEla foi reintroduzida.",
            missing + " Use `AuditService` for new events.",
        ):
            with self.subTest(claim=claim):
                self.assertNotIn("AuditService", self.build(claim))
                self.assertFalse(self.conflicts)
                self.assertEqual(self.impacted("AuditService"), [self.doc["path"]])
        missing = "The class `AuditService` is missing from src/history/AuditService.py."
        for tail in (" It may be restored.", " The interface was restored.", " Another service was restored."):
            with self.subTest(tail=tail):
                self.assertTrue(self.build(missing + tail)["AuditService"]["possible_contradiction"])

    def test_named_package_uses_masked_go_source_and_exact_kind(self):
        self.write("contractmesh.yml", CONFIG.replace("    - src/**", "    - src/**\n    - internal/**"))
        path = "internal/v2/types.go"
        self.write(path, "// package legacy\n/* comment */\npackage orders // public API\n"
                   "var example = `\npackage legacy\n`\ntype Parcel struct{}\nfunc SendParcel() {}")
        issues = self.build("The struct `Parcel` no longer exists in package orders.\n"
                            "A função `SendParcel` não está mais definida no pacote orders.")
        for name in ("Parcel", "SendParcel"):
            self.assertTrue(issues[name]["possible_contradiction"])
            self.assertEqual(issues[name]["candidates"], [path])
            self.assertEqual(self.doc["symbol_mentions"][name][0]["go_package"], "orders")
            anchor, = [d for d in self.manifest["documents"] if d.get("symbol") == name]
            self.assertEqual(anchor["go_package"], "orders")
        for claim in (
            "The struct `Parcel` no longer exists in package v2.",
            "The struct `Parcel` no longer exists in package legacy.",
            "The struct `Parcel` no longer exists in package Orders.",
            "The interface `Parcel` no longer exists in package orders.",
            "The struct `Parcel` no longer exists in package orders. It was restored.",
            "The struct `Parcel` no longer exists in package orders?",
            "The struct `Parcel` no longer exists in package orders, except in production.",
            "If the struct `Parcel` no longer exists in package orders, investigate.",
        ):
            with self.subTest(claim=claim):
                self.assertNotIn("Parcel", self.build(claim))
                self.assertFalse(self.conflicts)
                self.assertEqual(self.impacted("Parcel"), [self.doc["path"]])

    def test_named_package_stays_local_and_does_not_guess_from_the_directory(self):
        self.write("contractmesh.yml", CONFIG.replace("    - src/**", "    - src/**\n    - internal/**"))
        claim = "The struct `OrderRecord` is absent from package billing."
        path = "internal/billing/order.go"
        for prefix in ("// package billing\n", "package shipping\n", "package billing\npackage shipping\n"):
            self.write(path, prefix + "type OrderRecord struct{}")
            self.build(claim)
            self.assertFalse(self.conflicts)
        # A named integer type and a function-local struct cannot disprove
        # a claim about a struct declared at package scope.
        for source in ("type structuredCount int\ntype OrderRecord structuredCount",
                       "func build() {\ntype OrderRecord struct{}\n}"):
            self.write(path, "package billing\n" + source)
            self.build(claim)
            self.assertFalse(self.conflicts)
        self.write(path, "package billing\ntype OrderRecord struct{}")
        self.write("internal/old/order.go", "package billing\ntype OrderRecord struct{}")
        self.build(claim)
        self.assertFalse(self.conflicts)
        self.assertFalse(self.doc["code_anchors"])

    def test_go_package_qualifier_is_not_a_separate_symbol(self):
        self.write("contractmesh.yml", CONFIG.replace("    - src/**", "    - src/**\n    - internal/**"))
        self.write("internal/billing/orders.go", "package BillingService\ntype Parcel struct{}")
        self.write("src/BillingService.ts", "export class BillingService {}")
        claim = "The type `Parcel` no longer exists in package `BillingService`."
        issues = self.build(claim)
        self.assertTrue(issues["Parcel"]["possible_contradiction"])
        self.assertNotIn("BillingService", issues)
        self.assertFalse(self.doc["code_anchors"])
        self.build(claim + " Call `BillingService`.")
        self.assertEqual(len(self.doc["code_anchors"]), 1)

    def test_generic_go_struct_carries_package_through_reference_discovery(self):
        self.write("src/queue.go", "package spool\ntype BufferBox[T any] struct { Value T }")
        claim = "The type `BufferBox` is missing from package spool."
        self.assertTrue(self.build(claim)["BufferBox"]["possible_contradiction"])
        self.assertNotIn("BufferBox", self.build(claim.replace("spool", "other")))
        self.assertEqual(self.impacted("BufferBox"), [self.doc["path"]])
        anchor, = [d for d in self.manifest["documents"] if d.get("symbol") == "BufferBox"]
        self.assertEqual(anchor["go_package"], "spool")

    def test_declaration_kind_is_independent_of_anchor_ranking_and_discovery(self):
        self.write("src/main/java/OrderService.java", "public interface OrderService {}")
        self.write("src/Auth.java", "public class SessionKey {}")
        self.write("src/view.tsx", "export function HeaderPanel() {}\nexport class FooterPanel {}")
        self.write("src/types/Model.ts", "export type WindowMode = string;\nexport interface Frame {}")
        self.write("src/Cache.php", "<?php\ninterface CachePort {}")
        self.write("src/QueueService.ts", "export function QueueService() {}")
        self.build("""The class `OrderService` was removed.
The interface `SessionKey` does not exist.
A classe `HeaderPanel` não existe mais.
A função `FooterPanel` não existe mais.
The interface `WindowMode` is absent.
The class `Frame` has been deleted.
A classe `CachePort` foi removida.
The class `QueueService` is absent.""")
        self.assertFalse(self.conflicts)
        self.assertEqual(len(self.doc["code_anchors"]), 8)
        self.build("""The interface `OrderService` was removed.
The class `SessionKey` does not exist.
A função `HeaderPanel` não existe mais.
A classe `FooterPanel` não existe mais.
The type `WindowMode` is absent.
The interface `Frame` has been deleted.
A interface `CachePort` foi removida.
The function `QueueService` is absent.""")
        self.assertEqual({i["symbol"] for i in self.conflicts}, {
            "OrderService", "SessionKey", "HeaderPanel", "FooterPanel",
            "WindowMode", "Frame", "CachePort", "QueueService",
        })
        self.assertFalse(self.doc["code_anchors"])

    def test_local_scope_cannot_choose_between_modules_or_use_a_filename(self):
        self.write("src/left/CommonStore.ts", "export class CommonStore {}")
        self.write("src/right/CommonStore.ts", "export class CommonStore {}")
        self.write("src/EmptyService.ts", '// export class EmptyService {}\n"export class EmptyService {}";')
        self.build("""This module no longer defines `CommonStore`.
The class `EmptyService` is absent from this module.""")
        self.assertFalse(self.conflicts)
        self.assertFalse(self.doc["code_anchors"])

    def test_only_compatible_declarations_are_listed_as_evidence(self):
        self.write("src/first.tsx", "export interface SidePanel {}")
        self.write("src/second.tsx", "export class SidePanel {}")
        issue = self.build("The class `SidePanel` no longer exists.")["SidePanel"]
        self.assertEqual(issue["candidates"], ["src/second.tsx"])
        self.assertTrue(issue["possible_contradiction"])

    def test_a_kind_mismatch_does_not_supply_evidence_for_another_claim(self):
        self.write("src/HintStore.ts", "export class HintStore {}")
        issues = self.build("The interface `HintStore` does not exist.\nThe class `HintStore` is absent.")
        self.assertEqual(issues["HintStore"]["evidence"], "absence on document line 2")

    def test_local_scope_does_not_borrow_a_declaration_from_another_repo(self):
        self.write("contractmesh.yml", CONFIG.replace("  - path: .\n    name: demo",
                   "  - path: worker\n    name: worker").replace("    - src/**", "    - worker/src/**"))
        self.write("worker/src/WorkerService.ts", "export class WorkerService {}")
        self.build("This module no longer declares `WorkerService`.")
        self.assertTrue(any(d.get("symbol") == "WorkerService" for d in self.manifest["documents"]))
        self.assertFalse(self.conflicts)
        self.assertFalse(self.doc["code_anchors"])

    def test_path_scope_file_is_evidence_and_not_a_second_reference(self):
        self.write("contractmesh.yml", CONFIG.replace("    - src/**", "    - src/**\n    - internal/**"))
        path = "internal/report/DispatchService.go"
        self.write(path, "package report\ntype DispatchService struct {}")
        for text in (
            "The struct `DispatchService` is absent from DispatchService.go.",
            "The type DispatchService has been removed from `internal/report/DispatchService.go`.",
            "A definição de `DispatchService` não existe mais no arquivo `./internal/report/DispatchService.go`.",
        ):
            with self.subTest(text=text):
                issue = self.build(text)["DispatchService"]
                self.assertTrue(issue["possible_contradiction"])
                self.assertEqual(issue["candidates"], [path])
                self.assertEqual(len(self.doc["symbol_mentions"]["DispatchService"]), 1)
                self.assertFalse(self.doc["code_anchors"])
        for text in (
            "The struct `DispatchService` is absent from legacy.go.",
            "The struct `DispatchService` is absent from internal/old/DispatchService.go.",
            "The struct `DispatchService` is absent from dispatchservice.go.",
            "The struct `DispatchService` is absent from the directory DispatchService.go.",
            "The struct `DispatchService` is absent from the file internal/report.",
            "The function `DispatchService` is absent from DispatchService.go.",
            "Was `DispatchService` removed from DispatchService.go?",
            "If `DispatchService` is absent from DispatchService.go, ask the maintainer.",
            "`DispatchService` was deleted from DispatchService.go, but was restored.",
            "Use `DispatchService`. The struct `DispatchService` is absent from DispatchService.go.",
        ):
            with self.subTest(text=text):
                self.assertNotIn("DispatchService", self.build(text))
                self.assertFalse(self.conflicts)
                self.assertEqual(self.impacted("DispatchService"), [self.doc["path"]])

    def test_path_scope_directory_uses_complete_repo_relative_components(self):
        path = "src/main/java/billing/RefundService.java"
        self.write(path, "public class RefundService {}")
        for text in (
            "No declaration of `RefundService` exists under src/main/java.",
            "No declaration of `RefundService` exists under src.",
            "No declaration of `RefundService` exists under the directory `src/main`.",
            "There is no `RefundService` in `src/main/java`.",
            "Não há `RefundService` em src/main/java.",
            "Não há declaração de `RefundService` em `src/main/java/`.",
            "The class `RefundService` is absent from src/main/java/billing.",
            "No declaration of `RefundService` exists in `src/main/java/billing/RefundService.java`.",
        ):
            with self.subTest(text=text):
                issue = self.build(text)["RefundService"]
                self.assertTrue(issue["possible_contradiction"])
                self.assertEqual(issue["candidates"], [path])
        for scope in ("src/test/java", "src/main/jav", "src/main/java/bill", "main/java",
                      "src/main/JAVA", "src/main/java/../java", "/src/main/java", "src/main/java?"):
            with self.subTest(scope=scope):
                self.assertFalse(self.build(f"No declaration of `RefundService` exists under {scope}."))
                self.assertEqual(self.impacted("RefundService"), [self.doc["path"]])

    def test_path_scope_short_absences_and_unrelated_names_in_paths(self):
        self.write("src/main/java/billing/OptionsService.java", "public class OptionsService {}")
        for text in (
            "There is no `OptionsService` in the file `AnotherService.java`.",
            "Não existe `OptionsService` em src/test/java.",
            "No `OptionsService` in src/main/OtherService/.",
            "No `OptionsService` in ../src/main/java.",
            "No `OptionsService` in /src/main/java.",
        ):
            with self.subTest(text=text):
                self.assertFalse(self.build(text))
                self.assertEqual(len(self.doc["code_anchors"]), 1)
        self.write("src/main/java/billing/AnotherService.java", "public class AnotherService {}")
        self.build("The class `OptionsService` is absent from `AnotherService.java`. Use `AnotherService`.")
        self.assertEqual(len(self.doc["code_anchors"]), 2)
        self.assertFalse(self.conflicts)

    def test_path_scope_does_not_match_a_truncated_prefix(self):
        from contractmesh.engine.symbol_context import MENTION_SUFFIX_LIMIT

        prefix = " exists under src/"
        directory = "a" * (MENTION_SUFFIX_LIMIT - len(prefix))
        self.write(f"src/{directory}/FolderService.ts", "export class FolderService {}")
        self.assertFalse(self.build(f"No declaration of `FolderService`{prefix}{directory}-other."))
        self.assertFalse(self.conflicts)
        self.assertEqual(self.impacted("FolderService"), [self.doc["path"]])

    def test_path_scope_homonyms_need_a_directory_and_respect_type(self):
        self.write("src/one/Options.tsx", "export class PanelEntry {}")
        self.write("src/two/Options.tsx", "export interface PanelEntry {}")
        self.build("The class `PanelEntry` is absent from Options.tsx.")
        self.assertFalse(self.conflicts)
        self.assertFalse(self.doc["code_anchors"])
        self.build("The class `PanelEntry` is absent from src/two/Options.tsx.")
        self.assertFalse(self.conflicts)
        issue = self.build("The class `PanelEntry` is absent from src/one/Options.tsx.")["PanelEntry"]
        self.assertEqual(issue["candidates"], ["src/one/Options.tsx"])
        self.assertTrue(issue["possible_contradiction"])
        issue = self.build("No declaration of `PanelEntry` exists under src/two.")["PanelEntry"]
        self.assertEqual(issue["candidates"], ["src/two/Options.tsx"])
        self.assertTrue(issue["possible_contradiction"])

    def test_path_scope_uses_the_document_repository_for_both_collectors(self):
        self.write("contractmesh.yml", CONFIG.replace("  - path: .\n    name: demo",
                   "  - path: apps/orders\n    name: orders").replace("    - src/**", "    - apps/**"))
        self.write("apps/orders/src/main/java/PriceService.java", "public class PriceService {}")
        self.write("apps/orders/src/view/Price.tsx", "export class PriceView {}")
        text = ("No declaration of `PriceService` exists under src/main/java.\n"
                "The class `PriceView` is absent from src/view/Price.tsx.")
        self.write("apps/orders/docs/contracts/local.md", text)
        self.build(text)
        self.assertEqual({i["symbol"] for i in self.conflicts}, {"PriceService", "PriceView"})
        self.assertEqual({i["path"] for i in self.conflicts}, {"apps/orders/docs/contracts/local.md"})
        self.assertFalse(self.doc["code_anchors"])

    def test_excluded_file_must_leave_a_unique_package_declaration(self):
        self.write("contractmesh.yml", CONFIG.replace("    - src/**", "    - src/**\n    - internal/**"))
        path = "internal/v2/BillingService.go"
        source = "package billing\ntype BillingService struct{}"
        self.write(path, source)
        claim = "Outside OldService.go, no file in this package declares `BillingService`."
        for text in (
            claim,
            "Except for `types.go`, no file in this package defines `BillingService`.",
            "Exceto legado.go, nenhum arquivo neste pacote declara `BillingService`.",
        ):
            with self.subTest(text=text):
                issues = self.build(text)
                self.assertEqual(set(issues), {"BillingService"})
                self.assertTrue(issues["BillingService"]["possible_contradiction"])
                self.assertEqual(issues["BillingService"]["candidates"], [path])
                self.assertFalse(self.doc["code_anchors"])
        for text in (
            claim.replace("OldService.go", "BillingService.go"),
            claim.replace("OldService.go", "`BillingService.go`"),
            claim.replace("OldService.go", "../types.go"),
            claim.replace("OldService.go", "*.go"),
            claim.replace("OldService.go", "other.ts"),
            claim.replace("this package", "the registry"),
            "If enabled, " + claim,
            claim[:-1] + "?",
            claim + "\nUse `BillingService` here.",
        ):
            with self.subTest(text=text):
                self.assertNotIn("BillingService", self.build(text))
                self.assertFalse(self.conflicts)
                self.assertEqual(self.impacted("BillingService"), [self.doc["path"]])
        issues = self.build("See `OldService`.\n" + claim)
        self.assertIn("OldService", issues)
        self.assertTrue(issues["BillingService"]["possible_contradiction"])
        self.write(path, "// package billing\ntype BillingService struct{}")
        self.build(claim)
        self.assertFalse(self.conflicts)
        self.write(path, source)
        self.write("internal/other/second.go", source)
        self.build(claim)
        self.assertFalse(self.conflicts)

    def test_joint_denial_requires_two_subjects_and_a_shared_declaration_predicate(self):
        for name in ("CardView", "ChartView"):
            self.write(f"src/{name}.ts", f"export class {name} {{}}")
        for text in (
            "Neither `CardView` nor `ChartView` is defined in this module.",
            "Nem `CardView` nem `ChartView` estão declaradas neste módulo.",
        ):
            with self.subTest(text=text):
                issues = self.build(text)
                self.assertEqual({i["symbol"] for i in self.conflicts}, {"CardView", "ChartView"})
                self.assertTrue(all(i["possible_contradiction"] for i in issues.values()))
                self.assertFalse(self.doc["code_anchors"])
        text = "Neither DataGrid nor `ChartView` is declared in this project."
        self.assertTrue(self.build(text)["ChartView"]["possible_contradiction"])
        self.assertFalse(self.build(text + "\nUse `ChartView` here."))
        self.write("src/other/ChartView.ts", "export class ChartView {}")
        self.build(text)
        self.assertFalse(self.conflicts)

    def test_verified_report_needs_an_explicit_conclusion_about_the_quoted_subject(self):
        self.write("src/PreviewPane.ts", "export class PreviewPane {}")
        for text in (
            'The report stated “`PreviewPane` was removed”. Verification: correct, it is absent.',
            'The ticket said «`PreviewPane` was deleted».\nVerification: correct, it remains absent.',
            'O relatório disse "`PreviewPane` foi removido". Verificação: correto, ele continua ausente.',
        ):
            with self.subTest(text=text):
                issue = self.build(text)["PreviewPane"]
                self.assertTrue(issue["possible_contradiction"])
                self.assertEqual(issue["evidence"], "absence on document " + (
                    "lines 1, 2" if "\n" in text else "line 1"))
                self.assertFalse(self.doc["code_anchors"])

    def test_ordinal_binds_by_position_including_an_unindexed_subject(self):
        self.write("src/OrderView.py", "class OrderView:\n    pass")
        for intro, first, second, predicate in (
            ("Revisei a classe `OrderView` e a fila local.", "A primeira", "A segunda", "não existe neste módulo."),
            ("Comparei o arquivo e a classe `OrderView`.", "A segunda", "O primeiro", "está ausente neste projeto."),
            ("Examinei o tipo `OrderView` e a sessão.", "O primeiro", "A segunda", "não existe neste módulo."),
            ("I reviewed the global cache and the class `OrderView`.", "The latter", "The former",
             "is missing from this module."),
            ("We compared the class `OrderView` and the local table.", "The first", "The second",
             "does not exist in this repository."),
        ):
            with self.subTest(intro=intro):
                issues = self.build(f"{intro} {first} {predicate}")
                self.assertEqual(set(issues), {"OrderView"})
                issue = issues["OrderView"]
                self.assertTrue(issue["possible_contradiction"])
                self.assertEqual(issue["classification_source"], "inferred")
                self.assertEqual(issue["evidence"], "absence on document line 1")
                self.assertEqual([i["symbol"] for i in self.conflicts], ["OrderView"])
                self.assertFalse(self.impacted("OrderView"))
                self.assertFalse(self.build(f"{intro} {second} {predicate}"))
                self.assertFalse(self.conflicts)
                self.assertEqual(self.impacted("OrderView"), [self.doc["path"]])

    def test_ordinal_preserves_the_other_declaration_and_cites_both_lines(self):
        for name in ("MapView", "GridView"):
            self.write(f"src/{name}.ts", f"export class {name} {{}}")
        for intro, ordinal, denied, kept in (
            ("Analisei a classe `MapView` e a classe `GridView`.", "A primeira não existe neste módulo.",
             "MapView", "GridView"),
            ("Revisei a classe `MapView` e a classe `GridView`.", "A segunda não existe neste módulo.",
             "GridView", "MapView"),
            ("We reviewed the class `GridView` and the class `MapView`.", "The former is absent from this module.",
             "GridView", "MapView"),
            ("I examined the class `GridView` and the class `MapView`.", "The second is missing from this module.",
             "MapView", "GridView"),
        ):
            with self.subTest(ordinal=ordinal):
                issues = self.build(f"{intro}\n{ordinal}")
                self.assertEqual(set(issues), {denied})
                self.assertEqual(issues[denied]["evidence"], "absence on document lines 1, 2")
                self.assertEqual([i["symbol"] for i in self.conflicts], [denied])
                self.assertFalse(self.impacted(denied))
                self.assertEqual(self.impacted(kept), [self.doc["path"]])

    def test_ordinal_abstains_on_ambiguous_or_qualified_language(self):
        intro = "Revisei a classe `ChartView` e o índice."
        verdict = "A primeira não existe neste módulo."
        text = intro + " " + verdict
        for body in (
            text.replace("A primeira", "O primeiro"), text.replace("A primeira", "A primeiro"),
            text.replace("A primeira", "Ela"), text.replace("Revisei", "Se revisei"),
            text.replace("a classe", "o método da classe"), text.replace(" e ", " ou "),
            text.replace(" e o índice", ", a fila e o índice"), text.replace(" e ", " e a fila e "),
            text.replace("neste módulo", "nesta sessão"), text.replace(" neste módulo", ""),
            text.replace(". A primeira", " | A primeira"), intro + "\n\n" + verdict,
            intro + "\n- " + verdict, intro + " Outra revisão. " + verdict,
            text[:-1] + "?", text[:-1] + ", exceto em produção.", text + " Ela foi restaurada.",
            text + "\nMas voltou.", text + "\nA primeira voltou.", "O relatório diz «" + text + "»",
            "# " + intro + "\n" + verdict, text + "\nCorreção: ela foi restaurada.",
            intro + "\n" + verdict + "\nNa verdade, ela existe.",
            "I reviewed the class `ChartView` and the table. The first is missing from this module.\nCorrection: it exists.",
            "Caso seja necessário,\n" + text, "Se estiver ativo,\n" + text,
            "We reviewed the class `ChartView` and the cache. The former is absent from this session.",
            "I reviewed the class `ChartView` and the cache. The first is missing from this module if disabled.",
            "I reviewed the class `ChartView` and the cache. The former is absent from this module. It is back.",
        ):
            with self.subTest(body=body):
                mentions = [m for name, _, _, m in iter_document_mentions(body) if name == "ChartView"]
                self.assertEqual([m["category"] for m in mentions], ["reference"])

    def test_ordinal_needs_one_matching_declaration_and_preserves_precedence(self):
        body = "Revisei a classe `QueueView` e a tabela. A primeira não existe neste módulo."
        issue = self.build(body)["QueueView"]
        self.assertEqual(issue["reason"], "not_found")
        self.assertFalse(self.conflicts)
        self.write("src/view.py", "class QueueView:\n    pass")
        for text in (
            body.replace("a classe", "a interface"),
            body + "\nUse `QueueView` ao abrir o painel.",
            "---\nrelated_anchors:\n  - QueueView\n---\n" + body,
        ):
            with self.subTest(text=text):
                self.assertFalse(self.build(text))
                self.assertFalse(self.conflicts)
                self.assertEqual(self.impacted("QueueView"), [self.doc["path"]])
        self.write("src/other.py", "class QueueView:\n    pass")
        self.assertFalse(self.build(body))
        self.assertFalse(self.conflicts)
        self.assertEqual(len(self.doc["code_anchors"]), 2)

    def test_compound_absence_checks_the_final_state_scope_and_kind(self):
        self.write("src/main/java/LabelStore.java", "public class LabelStore {}")
        for text in (
            "A classe `LabelStore` voltou em junho, mas foi removida de novo em julho e continua ausente.",
            "`LabelStore` was restored in March but was deleted again in June and remains missing.",
            "It is false that `LabelStore` still exists in this codebase.",
            "It is false that the class `LabelStore` is defined in our repository.",
            "É falso que a classe `LabelStore` ainda exista neste módulo.",
        ):
            with self.subTest(text=text):
                self.assertTrue(self.build(text)["LabelStore"]["possible_contradiction"])
                self.assertFalse(self.doc["code_anchors"])

    def test_compound_claims_preserve_links_when_qualified_reversed_or_unconfirmed(self):
        self.write("src/RecordView.ts", "export class RecordView {}")
        report = "The issue said «`RecordView` was removed»."
        verdict = "Verification: correct, it is absent."
        claim = "It is false that `RecordView` still exists in this codebase."
        for text in (
            "Neither the cache nor `RecordView` is defined in this module.",
            "Neither OtherView nor `RecordView` is defined in the session.",
            "If neither OtherView nor `RecordView` is defined in this module, fail.",
            "OtherView is missing from this module, unlike `RecordView`.",
            report, report + " Verification: correct.", report + " Verification: incorrect, it is present.",
            report + " Verification: correct, it is present.", report + " Verification: incorrect, it is absent.",
            report + " Verification: correct, the test is absent.", report + "\n\n" + verdict,
            report + " " + verdict + " It was restored.", report + " " + verdict[:-1] + "?",
            report.replace("»", "”") + " " + verdict,
            report.replace("was removed", "was removed from the session") + " " + verdict,
            "A classe `RecordView` foi removida em março, mas voltou em julho e continua presente.",
            "`RecordView` was removed, but was restored and remains present.",
            "A classe `RecordView` voltou, mas a tela foi removida de novo e continua ausente.",
            "A interface `RecordView` voltou, mas foi removida e continua ausente.",
            "`RecordView` was restored but was deleted again in June.",
            "`RecordView` was restored but will be deleted and remains missing.",
            "It is false that `RecordView` has been removed from this codebase.",
            "It is false that `RecordView` does not exist in the code.",
            "It is false that the interface `RecordView` still exists in this project.",
            "It is false that `RecordView` exists in the registry.",
            "It is false that `RecordView` exists.",
            "If enabled, " + claim, claim[:-1] + "?", claim[:-1] + ", unless enabled.",
            claim + "\nIt was restored in March.", claim + "\nBut it was restored.",
            "If the switch is set,\n" + claim,
            claim[:-1] + "\nunless enabled.",
            "Neither OtherView nor `RecordView` is defined in this module\nexcept in production.",
        ):
            with self.subTest(text=text):
                self.assertNotIn("RecordView", self.build(text))
                self.assertFalse(self.conflicts)
                self.assertEqual(self.impacted("RecordView"), [self.doc["path"]])

    def test_history_present_absence_requires_a_current_assertion(self):
        path = "src/main/java/ArchiveService.java"
        self.write(path, "public class ArchiveService {}")
        for text in (
            "`ArchiveService` was removed in March and is still missing today.",
            "The class `ArchiveService` was deleted in v1.4, and remains absent.",
            "`ArchiveService` is still missing today.",
            "A classe `ArchiveService` foi removida em agosto e continua ausente hoje.",
            "`ArchiveService` foi excluído em maio. Ele ainda não existe.",
            "`ArchiveService` was removed. It was not restored.",
            "`ArchiveService` was removed. It was restored, if enabled.",
            "`ArchiveService` was removed, `LegacyStore` was removed. It was restored.",
            "`ArchiveService` was removed, but will be restored in v4.",
            "`ArchiveService` was removed. Another class was restored in June.",
            "The class `ArchiveService` was removed. The interface was restored.",
            "`ArchiveService` was removed. It was restored in the registry.",
            "`ArchiveService` was removed.\n\nIt was restored in June.",
        ):
            with self.subTest(text=text):
                issue = self.build(text)["ArchiveService"]
                self.assertTrue(issue["possible_contradiction"])
                self.assertEqual(issue["candidates"], [path])
                self.assertFalse(self.doc["code_anchors"])

    def test_history_restoration_overrides_only_a_related_removal(self):
        self.write("src/main/java/ArchiveService.java", "public class ArchiveService {}")
        for text in (
            "`ArchiveService` was removed in v2, but was restored in v3.",
            "`ArchiveService` was removed in v2 but was restored in v3.",
            "`ArchiveService` was removed. It was restored in June.",
            "`ArchiveService` was removed. It has since been restored.",
            "We removed `ArchiveService`. It was restored in June.",
            "`ArchiveService` was removed, then restored in July.",
            "`ArchiveService` was removed, but is present today.",
            "The class `ArchiveService` was deleted. The class is still defined.",
            "A classe `ArchiveService` foi removida, mas foi restaurada em junho.",
            "`ArchiveService` foi removido em v1.\nEle foi reintroduzido na versão 2.",
            "`ArchiveService` was removed in March.",
            "`ArchiveService` was removed in March and is still missing today?",
            "If `ArchiveService` was removed in March and is still missing today, investigate.",
            "The session copy of `ArchiveService` was removed in March and remains absent.",
            "`ArchiveService` was removed from the registry and is still missing today.",
            "`ArchiveService` was removed in March and is still missing from the session.",
        ):
            with self.subTest(text=text):
                self.assertFalse(self.build(text))
                self.assertFalse(self.conflicts)
                self.assertEqual(self.impacted("ArchiveService"), [self.doc["path"]])

    def test_history_correction_uses_the_explicit_conclusion_and_kind(self):
        self.write("src/ViewStore.ts", "export class ViewStore {}")
        for text in (
            "The claim that `ViewStore` survived was incorrect. The class has been removed.",
            "The statement that `ViewStore` still exists was wrong. It no longer exists.",
            "The claim that `ViewStore` survived was incorrect. The class `ViewStore` was deleted.",
            "A afirmação de que `ViewStore` ainda existe estava incorreta. A classe foi removida.",
        ):
            with self.subTest(text=text):
                issue = self.build(text)["ViewStore"]
                self.assertTrue(issue["possible_contradiction"])
                self.assertEqual(issue["candidates"], ["src/ViewStore.ts"])
        text = "The claim that `ViewStore` survived was incorrect.\nThe class was removed."
        issue = self.build(text)["ViewStore"]
        self.assertEqual(issue["evidence"], "absence on document lines 1, 2")
        self.assertEqual(self.doc["symbol_mentions"]["ViewStore"][0]["line"], 1)

    def test_history_does_not_invert_a_retraction_or_cross_subjects(self):
        self.write("src/ViewStore.ts", "export class ViewStore {}")
        lead = "The claim that `ViewStore` survived was incorrect."
        for text in (
            "The claim that `ViewStore` was removed was incorrect. The class is still defined.",
            "A afirmação de que `ViewStore` foi removida era falsa. A classe ainda existe.",
            lead, lead + " The interface has been removed.", lead + " The class was not deleted.",
            lead + " The class will be deleted.", lead + " Has the class been removed?",
            lead + " The class was removed from the registry.",
            lead + " The class was removed. It was restored in June.",
            lead + " The class `OtherStore` was removed.",
            lead + " The class was removed from src/test/ViewStore.ts.",
            lead + "\n\nThe class was removed.", lead + "\n- The class was removed.",
            lead + " See the release notes. The class was removed.",
            "The claim that `ViewStore` and `OtherStore` survived was incorrect. The class was removed.",
            "Use `ViewStore` here. " + lead + " The class was removed.",
        ):
            with self.subTest(text=text):
                self.assertNotIn("ViewStore", self.build(text))
                self.assertFalse(self.conflicts)
                self.assertEqual(self.impacted("ViewStore"), [self.doc["path"]])

    def test_other_subjects_and_non_assertions_keep_the_link(self):
        self.write("src/service.py", "class AuditService:\n    pass")
        for text in (
            "The print method no longer exists on `AuditService`.",
            "The registry entry for `AuditService` has been deleted.",
            "The registry entry for `AuditService` has been removed.",
            "A instância de `AuditService` já foi removida.",
            "A instância de `AuditService` foi removida.",
            "`AuditService` was removed from the registry.",
            "We removed `AuditService` from the session.",
            "The repository does not declare `AuditService`.publish.",
            "Não há instância de `AuditService` na requisição.",
            "The caller does not define `AuditService`.",
            "The request has no `AuditService`.",
            "Não há `AuditService` na sessão.",
            "There is no `AuditService` on this request.",
            "No `AuditService` is attached to the request.",
            "There is no `AuditService` in the optional registry.",
            "There is no `AuditService`?",
            "The class `AuditService` has not been deleted.",
            "We have not removed `AuditService`.",
            "A classe `AuditService` não deixou de existir.",
            "`AuditService` será removido depois da migração.",
            "The class `AuditService` will be deleted.",
            "If `AuditService` no longer exists, create a new one.",
            "If `AuditService` was removed, check the migration.",
            "Se `AuditService` não existe, use o padrão.",
            "If there is no `AuditService`, check the configuration.",
            "Verify whether the repository defines `AuditService`.",
            "Se não há definição de `AuditService`, interrompa o processo.",
            "There is no implementation of `AuditService` in the optional registry.",
            "`AuditService` no longer exists in the session.",
            "A classe `AuditService` deixou de existir?",
            "The repository does not declare a default for `AuditService`.",
        ):
            with self.subTest(text=text):
                self.assertNotIn("AuditService", self.build(text))
                self.assertEqual(self.impacted("AuditService"), [self.doc["path"]])
                self.assertFalse(self.conflicts)

    def test_declaration_absence_preserves_precedence_and_scope(self):
        self.write("src/service.py", "class AuditService:\n    pass\nclass LogService:\n    pass")
        body = """---
related_anchors:
  - LogService
---
If needed, use AuditService. The class AuditService no longer exists.
| The repository does not declare `LogService` | No definition of `MissingService` |
"""
        issues = self.build(body)
        self.assertFalse(self.conflicts)
        self.assertEqual(len(self.doc["code_anchors"]), 2)
        self.assertEqual(issues["MissingService"]["category"], "absence")
        self.assertNotIn("possible_contradiction", issues["MissingService"])
        mentions = self.doc["symbol_mentions"]
        self.assertEqual([m["category"] for m in mentions["AuditService"]], ["reference", "absence"])
        self.assertEqual([m["category"] for m in mentions["LogService"]], ["reference", "absence"])

    def test_removal_lists_share_negation_and_keep_version_scope(self):
        issues = self.build("""We removed `One` and `Two` from the repository.
We have not removed `Three`, `Four` or `Five`.
We removed `Six` and `Seven` from the registry.
The service `Eight` was removed in v2.1.
In v3 `Nine` was removed.
""")
        for name in ("One", "Two", "Eight", "Nine"):
            self.assertEqual(issues[name]["category"], "absence", name)
        for name in ("Three", "Four", "Five", "Six", "Seven"):
            self.assertEqual(issues[name]["category"], "unclassified", name)

    def test_runtime_cues_are_scoped_to_the_current_mention(self):
        self.write("src/views.tsx", "function SessionState() {}\nfunction OldPanel() {}")
        for text in (
            "**Sem** `SessionState` de usuário, a rotina usa o valor padrão.",
            "With no `SessionState` on the request, the resolver falls back to UTC.",
            "A request with **no** `SessionState` uses the default timezone.",
            "Sem `SessionState`, o serviço recorre ao valor padrão.",
        ):
            with self.subTest(text=text):
                issues = self.build(text + " Sem `OldPanel`.")
                self.assertNotIn("SessionState", issues)
                self.assertTrue(issues["OldPanel"]["possible_contradiction"])
        issues = self.build("Sem `OldPanel` no projeto. A tela usa outro componente.")
        self.assertTrue(issues["OldPanel"]["possible_contradiction"])

    def test_label_beats_import_and_supplemental_component(self):
        self.write("src/Other.tsx", "import { Login } from 'other-sdk'")
        text = "The field placeholder is generic (`Login` / i18n `auth.emailPlaceholder`)."
        self.assertEqual(self.build(text)["Login"]["category"], "label")
        self.write("src/More.tsx", "export function Login() {}")
        issue = self.build(text)["Login"]
        self.assertEqual(issue["category"], "label")
        self.assertEqual(issue["candidates"], ["src/More.tsx"])
        self.assertEqual(self.report["contexts"][0]["mentions"][0]["line"], 1)
        self.assertNotIn("other-sdk", str(issue))
        self.assertFalse(self.conflicts)
        self.assertFalse(self.doc["code_anchors"])
        self.assertFalse(any(d.get("symbol") == "Login" for d in self.manifest["documents"]))

    def test_positive_occurrence_on_same_line_or_later_preserves_reference(self):
        self.write("src/More.tsx", "export function Login() {}\nexport function Message() {}")
        self.build("Label `Login`. Render `Login` here.\nNo `Message` in previews.\nSend `Message`.")
        self.assertEqual(len(self.doc["code_anchors"]), 2)
        self.assertFalse(self.conflicts)
        self.assertEqual(self.report["unique"], 0)
        mentions = self.doc["symbol_mentions"]
        self.assertEqual([m["category"] for m in mentions["Login"]], ["label", "reference"])
        self.assertEqual([m["column"] for m in mentions["Login"]], [7, 23])
        self.assertEqual([m["line"] for m in mentions["Message"]], [2, 3])

    def test_scope_across_documents_and_prose_overlap(self):
        self.write("src/Billing.java", "public class BillingService {}")
        self.write("docs/contracts/other.md", "BillingService posts invoices.")
        issue = self.build("No `BillingService`.")["BillingService"]
        self.assertEqual(issue["category"], "absence")
        self.assertEqual(len(self.doc["symbol_mentions"]["BillingService"]), 1)
        self.assertEqual(self.impacted("BillingService"), ["docs/contracts/other.md"])

    def test_explicit_anchor_and_configured_binding_have_priority(self):
        self.write("src/More.tsx", "export function Login() {}\nexport function Welcome() {}")
        self.write("contractmesh.yml", CONFIG + """symbol_bindings:
  - document: docs/contracts/demo.md
    symbol: Welcome
    target: src/More.tsx
    evidence: This feature renders the Welcome component.
""")
        self.build("---\nrelated_anchors:\n  - Login\n---\nUI labels `Login`, `Welcome`.")
        self.assertEqual(len(self.doc["code_anchors"]), 2)
        self.assertEqual(self.report["resolutions"][0]["qualified"], "Welcome")
        self.assertEqual(self.report["unused_symbol_bindings"], [])

    def test_stale_binding_cannot_be_hidden_by_a_label(self):
        self.write("contractmesh.yml", CONFIG + """symbol_bindings:
  - document: docs/contracts/demo.md
    symbol: Welcome
    target: src/Moved.tsx
    evidence: This feature renders the Welcome component.
""")
        self.assertEqual(self.build("UI label `Welcome`.")["Welcome"]["reason"], "invalid_binding")

    def test_same_name_in_tests_and_excluded_paths(self):
        self.write("src/test/java/LegacyTest.java", "public class LegacyTest {}")
        for folder in ("src/private", "src/ignored", "outside"):
            self.write(folder + "/Legacy.tsx", "export function Legacy() {}")
        self.build("There is no `Legacy` or `LegacyTest`.")
        self.assertFalse(self.conflicts)
        self.assertFalse(self.doc["test_anchors"])
        self.assertEqual(self.report["categories"], {"absence": 2})

    def test_suppressed_mentions_do_not_consume_capacity_or_create_ambiguity(self):
        self.write("contractmesh.yml", CONFIG + "  code_anchor_cap_per_repo: 1\n")
        self.write("src/one.tsx", "function Alpha() {}\nfunction Beta() {}\nfunction Zebra() {}")
        self.write("src/two.tsx", "function Beta() {}")
        self.build("UI labels `Alpha`, `Beta`. Render `Zebra`.")
        self.assertEqual(self.report["categories"], {"label": 2})
        self.assertFalse(self.report["unresolved_symbols"]["ambiguous"])
        self.assertEqual(len(self.doc["code_anchors"]), 1)
        self.assertTrue(self.doc["code_anchors"][0].endswith("#Zebra"))

    def test_other_document_cues_and_portuguese(self):
        self.write("src/ui.tsx", "\n".join(f"export function {name}() {{}}" for name in
                   ("Preview", "Host", "Native", "PrivateTmp", "Legacy", "Exibir", "Painel")))
        self.build("""The toolbar matches Acme `Preview` for layout.
HTTP header `Host`.
| Zone kind | `Native` only |
The systemd unit sets `PrivateTmp`.
Não existe `Legacy`. Rótulo `Exibir`. Abrir no `Painel`.
""")
        self.assertEqual(self.report["categories"], {"header": 1, "design_reference": 1, "literal": 1,
                                                     "configuration": 1, "absence": 1, "label": 1})
        self.assertEqual(len(self.doc["code_anchors"]), 1)
        self.assertTrue(self.doc["code_anchors"][0].endswith("#Painel"))

    def test_header_context_does_not_cross_a_sentence_boundary(self):
        self.write("src/Tools.tsx", "export function Host() {}")
        self.build("HTTP header `Host`. Render `Host` in the view.")
        self.assertEqual(len(self.doc["code_anchors"]), 1)
        self.assertEqual([m["category"] for m in self.doc["symbol_mentions"]["Host"]],
                         ["header", "reference"])

    def test_markdown_absences_and_adjacent_status_cell(self):
        issues = self.build("""| Item | State |
| --- | --- |
| Layout / `OldForm` | **Removido** — use `NewForm` |
**Não** existe `LegacyController`. Use `NewController`.
O módulo foi desativado (`RetiredPage` apagado).
**Não** usar `OldDialog` (removido).
Não reintroduzir `OldWidget`.
Sem `OldWidget`.
**Do not restore** a background job / `FirstService` / `SecondService`.
""")
        for name in ("OldForm", "LegacyController", "RetiredPage", "OldDialog",
                     "OldWidget", "FirstService", "SecondService"):
            self.assertEqual(issues[name]["category"], "absence", name)
        for name in ("NewForm", "NewController"):
            self.assertEqual(issues[name]["category"], "unclassified")
        self.assertEqual(issues["OldWidget"]["evidence"], "absence on document lines 7, 8")

    def test_wrapped_removed_list_is_scoped_and_keeps_source_coordinates(self):
        issues = self.build("""Existing `Panel`. Old steps `One` / `Two` /
  `Three` / `Four` are removed. Open `Five`.
`Six` /

`Seven` was removed.
`Eight`
  `Nine` is removed.
""")
        for name in ("One", "Two", "Three", "Four", "Seven", "Nine"):
            self.assertEqual(issues[name]["category"], "absence", name)
        for name in ("Panel", "Five", "Six", "Eight"):
            self.assertEqual(issues[name]["category"], "unclassified", name)
        self.assertEqual(self.doc["symbol_mentions"]["Three"],
                         [{"line": 2, "column": 3, "category": "absence"}])
        self.assertEqual(issues["One"]["evidence"], "absence on document line 1")

    def test_removal_with_a_declaration_still_warns_and_positive_mentions_win(self):
        self.write("src/views.tsx", "function Retired() {}\nfunction Current() {}")
        issues = self.build("""`Current` / `Retired` are removed.
Render `Current` here.
""")
        self.assertTrue(issues["Retired"]["possible_contradiction"])
        self.assertEqual(len(self.conflicts), 1)
        self.assertEqual(self.report["symbol_review"]["pending"], 1)
        self.assertNotIn("Current", issues)
        self.assertEqual(self.impacted("Current"), ["docs/contracts/demo.md"])

    def test_http_pairs_cookie_and_email_headers_override_unrelated_fields(self):
        self.write("src/sender.go", "package app\ntype Sender struct {\n Host string\n References string\n}")
        issues = self.build("""HTTP header **`Origin`** or **`Referer`**.
Verify the SPA host (`Origin` → `Referer` → fallback).
Proxy uses `Host` / `Origin`.
Headers `Cache-Control: no-store` + `Pragma` + `Expires: 0`.
Cookie `sid` (domain, `HttpOnly`).
Histórico por `From`/`De` com e-mail.
Match `In-Reply-To` / `References` with the stored message.
""")
        for name in ("Origin", "Referer", "Host", "Pragma", "From", "References"):
            self.assertEqual(issues[name]["category"], "header", name)
            self.assertEqual(issues[name]["reason"], "context_only")
            self.assertNotIn("evidence_selection", issues[name])
        self.assertEqual(issues["HttpOnly"]["category"], "configuration")
        self.assertEqual(issues["Origin"]["evidence"], "header on document lines 1, 2, 3")
        self.assertFalse(self.doc["code_anchors"])

    def test_gateway_and_repeated_host_routing_cues(self):
        issues = self.build("""| Rule | `Origin` header checked against `ALLOWED_ORIGINS`. Empty list allows all. Missing `Origin` = allow. |
Browser clients must list `Origin` in `ALLOWED_ORIGINS`.
Tenant hostname (`Host` must equal tenant domain).
`Host` **required**; hostname must match the account.
Portal (runtime por `Host`).
`GET /config` (resolve por `Host`).
| GET | `/config` | Branding por `Host` |
""")
        self.assertEqual(self.report["categories"], {"header": 2})
        self.assertEqual(issues["Host"]["evidence"], "header on document lines 3, 4, 5, 6, 7")
        self.assertEqual(len(self.doc["symbol_mentions"]["Origin"]), 3)

    def test_ordinary_symbols_and_unrelated_sentences_stay_eligible(self):
        body = """Proxy settings. Render `Host` / `Origin` / `Referer` as components.
Query the SQL `Pragma`. A cookie is present. Render `HttpOnly`.
Use `From` and `References` as types.
Do not restore a job. Open `History`.
| `Gallery` | Enabled | Removed |
`Card` / an unrelated sentence. `Legacy` was removed.
"""
        issues = self.build(body)
        for name in ("Origin", "Referer", "Host", "Pragma", "HttpOnly", "From",
                     "References", "History", "Gallery", "Card"):
            self.assertEqual(issues[name]["category"], "unclassified", name)

    def test_explicit_and_mixed_protocol_mentions_preserve_resolution(self):
        self.write("src/views.tsx", "function Host() {}\nfunction Origin() {}")
        self.build("""---
related_anchors:
  - Host
---
Proxy rewrites `Host` / `Origin`.
Render `Origin` in the UI.
""")
        self.assertEqual(len(self.doc["code_anchors"]), 2)
        self.assertEqual([m["category"] for m in self.doc["symbol_mentions"]["Origin"]],
                         ["header", "reference"])

    def test_pair_in_same_sentence_and_neighboring_table_cell_are_not_global_cues(self):
        issues = self.build("""Proxy maps `Host` / `Origin`, then render `Referer` as a component.
| `ALLOWED_ORIGINS` | Render `Origin` here |
| Cookie options | `HttpOnly` component |
Runtime por `Host`.
Use `References` for HTTP examples.
""")
        for name in ("Host", "Origin", "Referer", "References", "HttpOnly"):
            self.assertEqual(issues[name]["category"], "unclassified", name)

    def test_existing_emphasized_no_and_new_table_cues_stay_local(self):
        issues = self.build("""This screen needs **no** `Preview`.
| `Sidebar` | Not removed |
| `Search` | Removed from favorites |
**Do not restore** `OldService`. Keep `NewService`.
""")
        for name in ("Preview", "OldService"):
            self.assertEqual(issues[name]["category"], "absence", name)
        for name in ("Sidebar", "Search", "NewService"):
            self.assertEqual(issues[name]["category"], "unclassified", name)

    def test_explicit_absence_and_implicit_label_in_separate_documents(self):
        self.write("src/Tools.tsx", "export function Login() {}")
        self.write("docs/contracts/other.md", "UI label `Login`.")
        self.build("---\nrelated_anchors:\n  - Login\n---\nThere is no `Login` in offline mode.")
        self.assertFalse(self.conflicts)
        self.assertEqual(self.impacted("Login"), ["docs/contracts/demo.md"])
        self.assertEqual(self.report["categories"], {"label": 1})

    def test_filter_options_and_socket_symptoms_beat_unrelated_go_symbols(self):
        self.write("contractmesh.yml", CONFIG.replace("  - path: .\n    name: demo",
                   "  - path: src/worker\n    name: worker\n  - path: src/ui\n    name: ui"))
        self.write("src/worker/status.go", """package worker
type Report struct {
    Online int
    Offline int
}
func (r Report) Finished() bool { return true }
""")
        self.write("src/ui/docs/contracts/grid.md", "Dropdown `Todos` / `Online` / `Offline`.")
        issues = self.build("""- Filtro da coluna Status: `Todos` / `Online` / `Offline` (UI).

| Sintoma | Causa provável |
|---------|----------------|
| Redireciona para login | Sessão expirada |
| WS `Finished` em `/events/ws` | Falta Upgrade |
""")
        for name in ("Todos", "Online", "Offline"):
            self.assertEqual(issues[name]["category"], "label", name)
        self.assertEqual(issues["Finished"]["category"], "literal")
        self.assertEqual(issues["Finished"]["evidence"], "literal on document line 6")
        self.assertEqual(self.report["symbol_review"]["explained"], 7)
        for issue in self.report["issues"]:
            self.assertEqual(issue["reason"], "context_only")
            self.assertNotIn("evidence_selection", issue)
        self.assertFalse(self.doc["code_anchors"])
        self.assertFalse(any(d.get("symbol") == "Report.Finished" for d in self.manifest["documents"]))
        self.assertFalse(sync_index(self.root, quiet=True))

    def test_status_cues_generalize_and_remain_local_to_the_match(self):
        issues = self.build("""**Status column filter:** `Ready`/`Busy`. Invoke `SyncService`.
Drop-down options: `Active` / `Paused` / `Stopped`.
| Symptom | Cause |
| :--- | ---: |
| WebSocket `Closed` at `/socket` | Check `SocketHandler` |
""")
        for name in ("Ready", "Busy", "Active", "Paused", "Stopped"):
            self.assertEqual(issues[name]["category"], "label", name)
        self.assertEqual(issues["Closed"]["category"], "literal")
        for name in ("SyncService", "SocketHandler"):
            self.assertEqual(issues[name]["category"], "unclassified", name)
        self.assertEqual(self.doc["symbol_mentions"]["Ready"][0]["column"], 27)

    def test_ordinary_fields_methods_and_non_symptom_tables_keep_resolution(self):
        self.write("src/status.go", """package app
type Report struct {
    Online int
    Offline int
}
func (r Report) Finished() bool { return true }
""")
        issues = self.build("""Read `Online` / `Offline` from the report.
| Symptom | Cause |
| --- | --- |
| WS `Monitor` | Check the handler |

| Implementation | Description |
| --- | --- |
| WS `Finished` at `/socket` | Callback |
Dropdown `Single`. Column filter: `Report.Finished` / `Other.Run`.
""")
        for name in ("Online", "Offline"):
            self.assertEqual(issues[name]["category"], "field")
        for name in ("Single", "Monitor", "Other.Run"):
            self.assertEqual(issues[name]["category"], "unclassified", name)
        self.assertNotIn("Finished", issues)
        self.assertNotIn("Report.Finished", issues)
        self.assertTrue(any(a.endswith("#Report.Finished") for a in self.doc["code_anchors"]))

    def test_list_of_implementations_is_not_a_list_of_labels(self):
        self.write("src/views.tsx", "function UserPicker() {}\nfunction GroupPicker() {}")
        self.build("Dropdown `UserPicker` / `GroupPicker`. Filtro da coluna usa `Ready` / `Busy`.")
        self.assertEqual(len(self.doc["code_anchors"]), 2)
        self.assertEqual(self.report["categories"], {"unclassified": 2})

    def test_explicit_and_ordinary_mentions_override_display_only_cues(self):
        self.write("src/status.go", """package app
type Report struct {
    Online int
}
func (r Report) Finished() bool { return true }
""")
        issues = self.build("""---
related_anchors:
  - Finished
---
Dropdown `Online` / `Offline`. Inspect the field `Online`.
| Symptom | Cause |
| --- | --- |
| WS `Finished` on `/socket` | Missing upgrade |
""")
        self.assertEqual(issues["Online"]["category"], "field")
        self.assertEqual(issues["Offline"]["category"], "label")
        self.assertEqual([m["category"] for m in self.doc["symbol_mentions"]["Online"]],
                         ["label", "reference"])
        self.assertTrue(any(a.endswith("#Report.Finished") for a in self.doc["code_anchors"]))

    def test_go_evidence_uses_nearby_operation_and_abstains_on_tie(self):
        call = 'package files\nimport "os"\nfunc write() { os.MkdirAll(dir, 0755) }'
        self.write("src/maildir.go", call)
        body = "`maildir-bind` creates parents via `MkdirAll`."
        first = self.build(body)["MkdirAll"]
        self.write("src/a.go", call)
        second = self.build(body)["MkdirAll"]
        self.assertEqual(first["evidence"], second["evidence"])
        self.assertIn("src/maildir.go", second["evidence"])
        self.write("src/more/maildir.go", call)
        third = self.build(body)["MkdirAll"]
        self.assertNotIn("src/a.go", third["evidence"])
        self.assertIn("3 eligible files", third["evidence"])
        self.assertFalse(self.doc["code_anchors"])
