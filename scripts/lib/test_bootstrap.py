"""Cold-start drafts, evidence locations and policy boundaries."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from contractmesh.cli.main import main
from contractmesh.engine.bootstrap_rules import extract
from contractmesh.engine.bootstrap_suggest import suggest_bootstrap, write_bootstrap_suggestions
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import load_index

CONFIG = """name: sample
repos:
  - name: api
    path: api
  - name: other
    path: other
docs:
  contracts:
    - docs/contracts
index:
  mode: allowlist
  include:
    - api:src/**
    - other:src/**
  exclude:
    - api:src/main/java/private/**
"""
REQUEST = """public class BulkRequest {
    public static final int MAX_ITEMS = 80;
    @NotEmpty(message = "private message")
    @Size(max = MAX_ITEMS)
    private List<Long> items;
}
"""
SERVICE = """public class BatchService {
    private static final int MAX_SIZE = 40;
    public int check(int size) {
        if (size > MAX_SIZE) {
            throw new BusinessException("private message");
        }
        return Math.min(Math.max(size, 1), MAX_SIZE);
    }
}
"""


class BootstrapRulesTest(unittest.TestCase):
    def rules(self, source, path="App.java", test=False, services=()):
        return list(extract(path, source, "App", test, set(services)))

    def test_comments_strings_and_unrelated_service_fields_are_silent(self):
        source = '''
        // @RestController
        /* if (rows > 4) throw new ApiException(); */
        private final BatchService service;
        String sample = "if (size == 0) throw new DomainException();";
        String note = """
        private static final int MAX_ALLOW = 4;
        @Min(23) private int count;
        """;
        if (value == null) return;
        throw new DomainException();
        '''
        self.assertEqual(self.rules(source, services=["BatchService"]), [])
        self.assertFalse(self.rules("// @Test void fake() { assertTrue(x); }", test=True))

    def test_guard_and_limit_include_definition_and_usage(self):
        guard, limit = self.rules(SERVICE)
        self.assertEqual(guard.title, "size > MAX_SIZE (MAX_SIZE = 40) triggers BusinessException")
        self.assertEqual([(e.kind, e.line) for e in guard.evidence],
                         [("guard", 4), ("exception", 5), ("constant", 2)])
        self.assertEqual(limit.kind, "limit")
        self.assertEqual([e.line for e in limit.evidence], [2, 7])
        inline, = self.rules("if (!user.active()) throw new UserDisabledException();")
        self.assertEqual([e.line for e in inline.evidence], [1, 1])
        self.assertEqual(inline.evidence[0].symbol, "active")
        self.assertFalse(self.rules("if (size == 0) {\n  log();\n  throw new BusinessException();"))

    def test_guard_uses_actual_symbol_even_with_filename_anchor(self):
        item, = self.rules("if (!this.isConfigured()) {\n throw new NotConfiguredError();\n}", "service.ts")
        self.assertEqual(item.evidence[0].symbol, "isConfigured")

    def test_limit_accepts_simple_accessors_and_requires_paired_parentheses(self):
        source = "private static final int MAX_ROWS = 500;\n"
        limit, = self.rules(source + "int value = Math.min(Math.max(filter.getRows(), 1), MAX_ROWS);")
        self.assertEqual(limit.title, "MAX_ROWS (500) is the upper bound for filter.getRows()")
        declaration, = self.rules(source + "log(Math.min(rows, 1), MAX_ROWS);")
        self.assertEqual(declaration.kind, "declaration")

    def test_constants_do_not_imply_enforcement(self):
        item, = self.rules("private static final int MAX_ROWS = 42;\nint MAX_WRITABLE = 100;")
        self.assertEqual(item.kind, "declaration")
        self.assertIn("usage unverified", item.title)
        self.assertFalse(self.rules("const MAX_ROWS = 5;\nconst MAX_ROWS = 6;", "src/a.ts"))

    def test_field_constraints_bind_only_to_adjacent_fields(self):
        field, = self.rules(REQUEST)
        self.assertEqual(field.title, "items declares @NotEmpty, @Size(max=80)")
        self.assertEqual([e.line for e in field.evidence], [3, 4, 5, 2])
        other, = self.rules("@Min(value=1) @Max(50) private int size;\n"
                            "@NotBlank\npublic void reset() {}\nprivate String ignored;")
        self.assertEqual(other.title, "size declares @Min(1), @Max(50)")

    def test_test_assertions_are_scoped_and_have_line_numbers(self):
        source = """class AppTest {
    @Test void empty() { String s = "assertTrue(ignored)"; }
    @Test
    void acceptsOne() {
        assertEquals(1, result.get());
        assertFalse(rejected);
    }
    void helper() { assertTrue(unrelated); }
    @Test void rejectsTwo() { assertThrows(LimitException.class, () -> add(2)); }
}"""
        first, second = self.rules(source, test=True)
        self.assertEqual(first.title, "acceptsOne checks result.get() == 1, rejected == false")
        self.assertEqual([e.line for e in first.evidence], [4, 5, 6])
        self.assertEqual(second.title, "rejectsTwo checks exception LimitException")
        self.assertEqual(second.evidence[-1].line, 9)

    def test_python_ts_go_checks(self):
        py, = self.rules("def test_counter():\n    assert result == 3\n\n"
                         "def other():\n    assert unrelated == 2\n", "test_app.py", True)
        self.assertEqual(py.title, "test_counter checks result == 3")
        ts, = self.rules("it('private message', () => {\n  expect(total).toBe(3);\n});\n"
                         "test('ignore', () => { expect(x).not.toBe(2); });", "a.spec.ts", True)
        self.assertEqual(ts.title, "it checks total == 3")
        go, = self.rules("func TestLimit(t *testing.T) {\n if err != nil {\n t.Fatal(err)\n }\n"
                         " if size != 4 {\n t.Fatal(size)\n }\n}", "a_test.go", True)
        self.assertEqual(go.title, "TestLimit checks size == 4")

    def test_http_requires_annotation_field_and_matching_edge(self):
        code = "@RestController\nclass App {\n @Autowired\n private OrderService service;\n}"
        self.assertFalse(self.rules(code, services=["UnknownService"]))
        self.assertFalse(self.rules(code, test=True, services=["OrderService"]))
        http, = self.rules(code, services=["OrderService"])
        self.assertEqual(http.kind, "http_surface")
        self.assertEqual([(e.symbol, e.line) for e in http.evidence], [("App", 1), ("OrderService", 4)])


class BootstrapTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.put("contractmesh.yml", CONFIG)
        self.out = self.root / ".contractmesh/generated/bootstrap-suggestions/suggestions.json"
        (self.root / "other").mkdir()
        (self.root / "api").mkdir()

    def put(self, path, body):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
        return target

    def run_cli(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = main(["--workspace", str(self.root), "bootstrap", "--suggest", *args])
        self.assertEqual(result, code, err.getvalue())
        return out.getvalue(), err.getvalue()

    def test_no_evidence_no_generic_suggestions(self):
        result = suggest_bootstrap(self.root, {"structural_edges": [
            {"edge_type": "uses_service", "source": "SomeTest", "target": "SomeService"}]})
        for key in ("contracts", "gaps", "adrs"):
            self.assertEqual(result[key], [])
        self.assertNotIn("owner_default", result)

    def test_unindexed_dto_respects_policy_ignore_and_links(self):
        rel = "api/src/main/java/BulkRequest.java"
        self.put(rel, REQUEST)
        self.put("api/src/main/java/private/Hidden.java", REQUEST)
        self.put("api/src/main/java/Ignored.java", REQUEST)
        self.put(".contractmeshignore", "Ignored.java\n")
        outside = self.put("outside/Other.java", REQUEST)
        (self.root / "api/src/main/java/Link.java").symlink_to(outside)
        (self.root / "api/src/main/java/dir").symlink_to(outside.parent, target_is_directory=True)
        self.put("api/src/main/java/Service.java", SERVICE)
        data = suggest_bootstrap(self.root, {})
        item, = data["contracts"]
        self.assertEqual(item["source"], "validation_scan")
        self.assertEqual(item["related_anchors"], [])
        self.assertEqual({e["path"] for e in item["evidence"]}, {rel})
        self.assertEqual(item["kind"], "validation")

    def test_stale_missing_and_outside_paths_are_skipped(self):
        file = self.put("api/src/main/java/BatchService.java", SERVICE)
        sync_index(self.root, quiet=True)
        manifest, local = load_index(self.root)
        self.assertTrue(manifest["documents"])
        manifest["documents"].append(dict(manifest["documents"][0], path="../outside.java"))
        file.write_text(REQUEST)
        data = suggest_bootstrap(self.root, manifest, local=local)
        self.assertFalse(data["contracts"])
        self.assertEqual(data["summary"]["files_skipped"], {"outside_policy": 1, "stale": 1})
        file.unlink()
        self.assertEqual(suggest_bootstrap(self.root, manifest, local=local)
                         ["summary"]["files_skipped"]["missing"], 1)

    def test_repo_filter_dry_run_and_deterministic_drafts(self):
        for base in ("api", "other"):
            self.put(f"{base}/src/main/java/BatchService.java", SERVICE)
        preview = json.loads(self.run_cli("--dry-run")[0])
        self.assertFalse(self.out.exists())
        self.assertEqual(preview["summary"]["by_kind"], {"limit": 2, "guard": 2})
        self.assertEqual(len({d["id"] for d in preview["contracts"]}), 4)
        self.assertNotIn("private message", json.dumps(preview))
        self.assertNotIn(str(self.root), json.dumps(preview))
        for draft in preview["contracts"]:
            self.assertEqual((draft["trust_level"], draft["status"]), ("draft", "draft"))
            self.assertTrue(draft["evidence"])
            for ref in draft["evidence"]:
                self.assertTrue(ref["symbol"] and ref["line"] >= 1)
                self.assertTrue(ref["path"].startswith(draft["repo"] + "/"))
        message = self.run_cli("--repo", "api", "--index")[0]
        self.assertIn("BatchService.java:2", message)
        saved = self.out.read_bytes()
        self.assertEqual(json.loads(saved)["contracts"], [d for d in preview["contracts"] if d["repo"] == "api"])
        self.run_cli("--dry-run")
        self.assertIn("Unknown repository", self.run_cli("--repo", "missing", code=2)[1])
        self.assertEqual(self.out.read_bytes(), saved)
        self.assertFalse((self.root / "docs").exists())

    def test_output_refuses_link(self):
        self.out.parent.mkdir(parents=True)
        target = self.put("original", "original content")
        self.out.symlink_to(target)
        with self.assertRaises(ValueError):
            write_bootstrap_suggestions(self.root, {})
        self.assertEqual(target.read_text(), "original content")
