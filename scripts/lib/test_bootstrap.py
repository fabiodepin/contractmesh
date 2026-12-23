"""Cold-start drafts, evidence locations and policy boundaries."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from contractmesh.cli.main import main
from contractmesh.engine.bootstrap_review import review_brief, review_groups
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
    static final int MAX_SIZE = 40;
    public int check(int size) {
        if (size > MAX_SIZE) {
            throw new BusinessException("private message");
        }
        return Math.min(Math.max(size, 1), MAX_SIZE);
    }
}
"""


JAVA_TEST = """class BatchServiceTest {
    @Test void smoke() { assertTrue(enabled); }
    @Test void rejectsLargeBatch() {
        String ignore = "BatchService.MAX_SIZE";
        // BatchService.MAX_SIZE
        int size = BatchService.MAX_SIZE + 1;
        assertThrows(BusinessException.class, () -> service.check(size));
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

    def indexed(self):
        sync_index(self.root, quiet=True)
        manifest, local = load_index(self.root)
        return suggest_bootstrap(self.root, manifest, local=local)

    def pair(self):
        self.put("api/src/main/java/pkg/BatchService.java", SERVICE)
        self.put("api/src/test/java/pkg/BatchServiceTest.java", JAVA_TEST)

    def test_ranked_groups_are_lossless_and_deterministic(self):
        self.pair()
        self.put("other/src/main/java/pkg/BatchService.java", SERVICE)
        self.put("api/src/test/java/other/BatchServiceTest.java", JAVA_TEST)
        payload = self.indexed()
        groups = payload["review_groups"]
        self.assertEqual(len(groups), 3)
        self.assertEqual(groups, review_groups(list(reversed(payload["contracts"]))))
        self.assertEqual(groups[0]["by_kind"], {"guard": 1, "limit": 1, "test": 2})
        self.assertEqual(groups[1]["repo"], "other")
        self.assertEqual(groups[1]["by_kind"], {"guard": 1, "limit": 1})
        self.assertEqual(groups[2]["by_kind"], {"test": 2})
        self.assertEqual(len({g["id"] for g in groups}), 3)
        self.assertCountEqual([i for g in groups for i in g["candidate_ids"]],
                              [d["id"] for d in payload["contracts"]])
        self.assertEqual(payload["summary"]["by_relevance"], {"high": 2, "medium": 1})

    def test_bound_used_twice_has_one_definition_and_exact_test_reference(self):
        self.pair()
        data = self.indexed()
        group, = data["review_groups"]
        link, = group["bound_links"]
        self.assertEqual((link["declaration_line"], link["usage_lines"]), (2, [4, 7]))
        self.assertEqual([e["line"] for e in link["test_references"]], [6])
        self.assertIn("test_mentions_bound", group["relevance"]["signals"])
        count = sum(len(d["evidence"]) for d in data["contracts"])
        self.assertEqual(group["evidence_count"], count - 1)
        selected = review_brief(data)["groups"][0]["examples"]
        self.assertIn(link["test_references"][0]["candidate_id"], [i["id"] for i in selected])

    def test_score_does_not_reward_volume_or_unrelated_references(self):
        self.pair()
        self.put("api/src/test/java/pkg/BatchServiceTest.java", JAVA_TEST.replace(
            "BatchService.MAX_SIZE +", "OtherService.MAX_SIZE +"))
        first = self.indexed()["review_groups"][0]
        self.assertNotIn("test_mentions_bound", first["relevance"]["signals"])
        self.put("api/src/test/java/pkg/BatchServiceTest.java", "class BatchServiceTest {\n" + "".join(
            f" @Test void check{i}() {{ assertTrue(enabled); }}\n" for i in range(25)) + "}")
        second = self.indexed()["review_groups"][0]
        self.assertEqual(second["relevance"], first["relevance"])
        self.assertEqual(second["id"], first["id"])
        self.assertEqual(second["by_kind"]["test"], 25)
        self.assertEqual(second["relevance"]["score"], sum(second["relevance"]["signals"].values()))

    def test_two_annotations_one_field_and_isolated_constant(self):
        self.put("api/src/main/java/BulkRequest.java", REQUEST)
        self.put("api/src/main/java/BatchService.java",
                 "public class BatchService {\n static final int MAX_SIZE = 9;\n}")
        data = self.indexed()
        validation, declaration = data["review_groups"]
        self.assertEqual(validation["bound_links"][0]["usage_lines"], [5])
        self.assertEqual(validation["relevance"]["score"], 45)
        self.assertEqual(declaration["relevance"]["level"], "low")
        self.assertEqual(declaration["bound_links"], [])

    def test_agent_focus_is_read_only_and_keeps_context(self):
        self.pair()
        self.put("other/src/main/java/BatchService.java", SERVICE)
        full = json.loads(self.run_cli("--dry-run", "--focus", "rejectslarge", "--top", "1")[0])
        self.assertEqual(len(full["review_groups"]), 2)
        self.assertEqual(full["shortlist"]["matching_groups"], 1)
        brief = json.loads(self.run_cli("--agent", "--focus", "rejectslarge", "--top", "1")[0])
        group, = brief["groups"]
        self.assertEqual(full["shortlist"]["group_ids"], [group["id"]])
        self.assertEqual(group["examples"][0]["kind"], "test")
        self.assertEqual(group["omitted_candidates"], 1)
        self.assertEqual(brief["trust_level"], "draft")
        self.assertNotIn("contracts", brief)
        self.assertNotIn(str(self.root), json.dumps(brief))
        self.assertNotIn("private message", json.dumps(brief))
        empty = json.loads(self.run_cli("--agent", "--focus", "not_present")[0])
        self.assertEqual(empty["groups"], [])
        self.assertFalse(self.out.exists())

    def test_shortlist_saves_all_groups_and_stays_bounded(self):
        for repo in ("api", "other"):
            self.put(f"{repo}/src/main/java/BatchService.java", SERVICE)
        message = self.run_cli("--top", "1")[0]
        self.assertIn("Showing 1 of 2", message)
        self.assertIn("bound linked to usage", message)
        saved = self.out.read_bytes()
        data = json.loads(saved)
        self.assertEqual(len(data["review_groups"]), 2)
        self.assertEqual(len(data["shortlist"]["group_ids"]), 1)
        result = json.loads(self.run_cli("--agent", "--top", "1")[0])
        self.assertEqual(result["omitted_groups"], 1)
        self.assertEqual(result["groups"][0]["repo"], "api")
        self.assertEqual(saved, self.out.read_bytes())
        for args in (("--top", "0"), ("--top", "21"), ("--focus", " ")):
            self.run_cli("--agent", *args, code=2)

    @unittest.skipUnless(find_spec("mcp"), "optional MCP dependency")
    def test_mcp_read_only_and_cli_agree(self):
        from contractmesh.mcp import server
        self.pair()
        with patch.object(server, "_workspace", return_value=self.root):
            self.assertEqual(json.loads(server.bootstrap_review())["error"], "index_not_found")
            self.assertFalse((self.root / ".contractmesh").exists())
            cli = json.loads(self.run_cli("--agent", "--repo", "api", "--focus", "max_size")[0])
            result = json.loads(server.bootstrap_review(repo="api", focus="max_size"))
            self.assertEqual(cli, result)
            for kwargs in ({"repo": "missing"}, {"limit": 0}, {"focus": " "}):
                self.assertEqual(json.loads(server.bootstrap_review(**kwargs))["error"], "invalid_query")
            self.assertFalse(self.out.exists())
