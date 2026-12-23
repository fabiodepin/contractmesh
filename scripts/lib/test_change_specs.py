"""Spec-driven discovery, evidence, authority boundaries and incremental refresh."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from contractmesh.cli.symbols import symbol_report
from contractmesh.engine.documentation_impact import _normalize_path as docs_path
from contractmesh.engine.git_workspace_tools import _normalize_path as git_path
from contractmesh.engine.index_explain import explain_index_path
from contractmesh.engine.preflight_change import preflight_change
from contractmesh.engine.spec_extraction import extract
from contractmesh.engine.sync import sync_index
from contractmesh.engine.trust_metadata import infer_trust, trust_rank
from contractmesh.engine.workspace_search import (
    fetch_hits, index_status, load_index, read_chunk_by_id, read_doc_chunks,
    search_documents, search_hit_to_dict,
)

S = "specs/001-greeting/spec.md"
K = ".kiro/specs/greeting/requirements.md"
O = "openspec/changes/new-greeting/specs/messages/spec.md"
PROVIDERS = """  spec_driven:
    - spec-kit
    - kiro
    - openspec
"""
CONFIG = """name: sample
repos:
  - name: app
    path: .
docs:
  contracts:
    - docs/contracts
index:
  mode: allowlist
  include:
    - docs/**
    - specs/**
    - .kiro/specs/**
    - openspec/**
    - src/**
  exclude:
    - specs/private/**
"""
SPEC = """---
id: FAKE-CONTRACT-001
status: confirmed
owner:
  team: never
related_anchors:
  - Ignored
---
# Greeting
### User Story 1
**Acceptance Scenarios**:
1. **Given** an empty name, **When** requested, **Then** greet the guest.
## Functional Requirements
- **FR-001**: Use `ExampleService.greet` in `src/example.py`.
- **SC-001**: Every blank name succeeds.
See [contract](docs/contracts/greeting.md#rule), APP-CONTRACT-001 and ADR-APP-001.
"""


class ChangeSpecTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def put(self, path, body):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
        return target

    def build(self, config=CONFIG + PROVIDERS):
        self.put("contractmesh.yml", config)
        sync_index(self.root, quiet=True)
        self.manifest, self.local = load_index(self.root)
        self.docs = {doc["path"]: doc for doc in self.manifest["documents"]}
        self.assertEqual(len(self.local), len(self.manifest["documents"]))

    def hits(self, **filters):
        data, err = fetch_hits(self.root, self.manifest, self.local, **filters)
        self.assertIsNone(err)
        return data["hits"]

    def test_proposed_is_distinct_and_fixed(self):
        for status in ("accepted", "confirmed", "draft", None):
            self.assertEqual(infer_trust("change_spec", status), ("change_spec", "proposed"))
        self.assertLess(trust_rank("proposed"), trust_rank("confirmed"))
        self.assertEqual(infer_trust("contract", "proposed"), ("contract", "draft"))

    def test_disabled_by_default_and_explicit_provider_selection(self):
        for p in (S, K, O):
            self.put(p, SPEC)
        self.build(CONFIG)
        self.assertFalse(self.docs)
        self.assertEqual(explain_index_path(self.root, S)["why_not_indexed"], "spec_provider_disabled")
        self.build(CONFIG + "  spec_driven:\n    - 'kiro'\n")
        self.assertEqual(list(self.docs), [K])
        self.build(CONFIG + PROVIDERS.replace("    - spec-kit\n", ""))
        self.assertEqual(set(self.docs), {K, O})

    def test_rejects_invalid_providers(self):
        for invalid in (" true", " all", "\n    - typo", "\n    - kiro\n    - kiro"):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "index.spec_driven"):
                self.build(CONFIG + "  spec_driven:" + invalid + "\n")

    def test_kiro_dot_preserved_and_preflight_is_only_file_scope(self):
        self.put(K, "# Greeting\n")
        self.build()
        for normalize in (docs_path, git_path):
            self.assertEqual(normalize("./" + K), K)
        data, err = preflight_change(self.root, self.manifest, self.local, paths=[".\\\\" + K.replace("/", "\\")])
        self.assertIsNone(err)
        self.assertEqual(data["details"]["paths"], [K])
        self.assertEqual(data["details"]["change_specs"][0]["trust_level"], "proposed")
        self.assertIn("file scope only", data["card"]["text"])
        self.assertFalse(data["details"]["contracts"])
        for path in ("kiro/specs/greeting/requirements.md", "../" + K, "/" + K, "C:/" + K):
            _, err = preflight_change(self.root, self.manifest, self.local, paths=[path])
            self.assertTrue(err, path)

    def test_provider_never_bypasses_policy_or_symlinks(self):
        self.put(S, SPEC)
        self.put(K, SPEC)
        self.put("specs/private/spec.md", SPEC)
        self.put(".contractmeshignore", ".kiro/specs/greeting/**\n")
        outside = self.put("outside/spec.md", "# Hidden\n")
        (self.root / "specs/link").symlink_to(outside.parent, target_is_directory=True)
        (self.root / "specs/001-greeting/tasks.md").symlink_to(outside)
        (self.root / "openspec").symlink_to(outside.parent, target_is_directory=True)
        self.put("outside/changes/sample/proposal.md", SPEC)
        self.build()
        self.assertEqual(list(self.docs), [S])
        self.build((CONFIG + PROVIDERS).replace("    - specs/**\n", ""))
        denied = explain_index_path(self.root, S)
        self.assertFalse(denied["allowed"])
        self.assertNotIn("change_spec", denied)
        self.assertFalse(self.docs)

    def test_overlapping_roots_never_make_a_proposal_authoritative(self):
        for p in (S, "docs/" + S, O, K):
            self.put(p, SPEC)
        config = CONFIG.replace("    - docs/contracts", "    - specs\n    - .kiro/specs\n    - openspec")
        self.build(config + PROVIDERS)
        self.assertEqual(len(self.docs), 4)
        for doc in self.docs.values():
            self.assertEqual(doc["trust_level"], "proposed")
            self.assertEqual(doc["source_type"], "change_spec")
            self.assertEqual(doc["kind"], "change_spec")
            self.assertFalse(doc["known_gap_ids"])
            for key in ("owner", "status", "related_anchors", "external_id", "code_anchors"):
                self.assertNotIn(key, doc)
        self.build(config)
        self.assertFalse(self.docs)

    def test_only_supported_active_artifacts_across_repos(self):
        config = CONFIG.replace("    path: .", "    path: services/app\n  - name: web\n    path: web")
        config = config.replace("    - specs/**", "    - app:specs/**\n    - web:specs/**")
        active = ["services/app/" + S, "web/" + S, "services/app/specs/001-greeting/plan.md",
                  "web/specs/001-greeting/tasks.md", K, ".kiro/specs/login/bugfix.md",
                  ".kiro/specs/login/design.md", ".kiro/specs/login/tasks.md", O,
                  *["openspec/changes/new-greeting/" + f + ".md" for f in ("proposal", "design", "tasks")]]
        for p in active + ["openspec/changes/archive/old/specs/messages/spec.md", "openspec/specs/messages/spec.md",
                           "web/specs/001-greeting/notes.md", ".kiro/specs/login/notes.md",
                           "openspec/changes/new-greeting/other.md"]:
            self.put(p, "# Title")
        self.build(config + PROVIDERS)
        self.assertEqual(set(self.docs), set(active))
        self.assertEqual(self.docs[active[0]]["repo"], "app")
        self.assertEqual(self.docs[active[1]]["repo"], "web")
        self.assertEqual(self.docs[active[0]]["change_spec"]["scope"], "services/app/specs/001-greeting")
        self.assertEqual(self.docs[K]["repo"], "sample")
        self.assertEqual(index_status(self.root, deep=True)["chunk_path_collisions"], 0)
        self.assertEqual(len(self.hits(kind="change_spec", repo="web")), 2)

    def test_structured_provenance_survives_search_and_chunks(self):
        self.put(S, SPEC)
        self.build()
        self.assertFalse(self.hits(query="greeting"))
        self.assertFalse(self.hits(query="greeting", kind="contract"))
        hit, = self.hits(kind="change_spec", symbol="ExampleService.greet")
        self.assertEqual(hit["trust_level"], "proposed")
        self.assertEqual(hit["change_spec"]["requirements"], 1)
        self.assertEqual(hit["change_spec"]["acceptance_criteria"], 2)
        self.assertEqual(hit["change_spec"]["feature"], "001-greeting")
        self.assertEqual(self.hits(kind="change_spec")[0]["doc_id"], hit["doc_id"])
        hits, err = search_documents(self.root, self.manifest, self.local, kind="change_spec", query="FR-001")
        self.assertIsNone(err)
        self.assertEqual(search_hit_to_dict(hits[0])["change_spec"], hit["change_spec"])
        chunk = read_chunk_by_id(self.root, self.local, hit["chunk"]["chunk_id"], manifest=self.manifest)
        chunks = read_doc_chunks(self.root, self.local, hit["doc_id"], manifest=self.manifest)
        for row in (chunk, *chunks):
            self.assertEqual(row["trust_level"], "proposed")
            self.assertEqual(row["change_spec"], hit["change_spec"])
        info = explain_index_path(self.root, S)
        self.assertEqual(info["indexed_as"], "change_spec")
        self.assertEqual(info["change_spec"], self.docs[S]["change_spec"])

    def test_new_symbols_never_spend_reserve_change_review_or_reorder_search(self):
        self.put("docs/contracts/greeting.md", "# Greeting\nUse `AlphaService`.")
        self.put("src/example.py", "class AlphaService: pass\nclass ProposedService: pass\n")
        config = CONFIG + "  code_anchor_cap_per_repo: 1\n  documented_anchor_reserve_per_repo: 2\n"
        self.build(config)
        before = self.manifest
        issues = symbol_report(self.root)["issues"]
        hits = self.hits(query="greeting")
        self.put(S, SPEC + "\n`ProposedService` `UnknownService` APP-KG-777\n")
        self.build(config + PROVIDERS)
        self.assertEqual(self.manifest["documents"][:-1], before["documents"])
        self.assertEqual(symbol_report(self.root)["issues"], issues)
        self.assertEqual(self.hits(query="greeting"), hits)
        self.assertFalse(self.hits(gap="APP-KG-777"))
        self.assertEqual(index_status(self.root)["change_spec_count"], 1)

    def test_sync_handles_edits_deletion_and_noop(self):
        file = self.put(S, SPEC)
        self.build()
        self.assertFalse(sync_index(self.root, quiet=True))
        file.write_text("# Updated\n- FR-002: Something new\n")
        self.assertTrue(sync_index(self.root, quiet=True))
        self.assertEqual(explain_index_path(self.root, S)["change_spec"]["requirements"][0]["id"], "FR-002")
        file.unlink()
        self.assertTrue(sync_index(self.root, quiet=True))
        self.assertEqual(index_status(self.root)["change_spec_count"], 0)


class ExtractionTests(unittest.TestCase):
    def test_explicit_calls_and_paths_do_not_turn_single_words_into_symbol_hits(self):
        data = extract({"artifact": "design"}, """Use `create_account()` and `api.save()`.
Also `Store::commit()` and `AccountService`, at `src/users.py:18`.
States `Online` and `Offline`. See FR-1.
""")
        self.assertEqual([(r["kind"], r["value"]) for r in data["references"]], [
            ("symbol", "create_account"), ("symbol", "api.save"), ("symbol", "Store::commit"),
            ("symbol", "AccountService"), ("path", "src/users.py"), ("identifier", "Online"),
            ("identifier", "Offline"), ("requirement_id", "FR-1"),
        ])

    def test_spec_kit_and_literal_references(self):
        spec = extract({"artifact": "spec"}, SPEC)
        self.assertEqual(spec["requirements"], [{"line": 14, "id": "FR-001",
                         "text": "Use `ExampleService.greet` in `src/example.py`."}])
        self.assertEqual([c["line"] for c in spec["acceptance_criteria"]], [12, 15])
        refs = [(r["kind"], r["value"]) for r in spec["references"]]
        self.assertEqual(refs, [("symbol", "ExampleService.greet"), ("path", "src/example.py"),
                                ("path", "docs/contracts/greeting.md"), ("contract_id", "APP-CONTRACT-001"),
                                ("adr_id", "ADR-APP-001")])

    def test_kiro_acceptance_and_bugfix_sections(self):
        spec = extract({"artifact": "requirements"}, """### Requirement 2: Save
#### Acceptance Criteria
1. WHEN saved THEN the system SHALL persist.
2. WHEN rejected THEN the system SHALL retry.
### Requirement 3: Search
**Acceptance Criteria**
- WHEN requested THEN results SHALL appear.
""")
        self.assertEqual([c["requirement"] for c in spec["acceptance_criteria"]], ["2", "2", "3"])
        bug = extract({"artifact": "bugfix"}, "## Expected Behavior\n2.1 WHEN X THEN Y")
        self.assertEqual(bug["requirements"][0]["section"], "Expected Behavior")
        self.assertEqual(bug["requirements"][0]["id"], "2.1")

    def test_delta_requirements_and_scenarios(self):
        spec = extract({"artifact": "delta"}, """## MODIFIED Requirements
### Requirement: Save
The app SHALL persist.
#### Scenario: Success
- **WHEN** saved
- **THEN** data remains
## REMOVED Requirements
### Requirement: Reject
## ADDED Requirements
### Requirement: Retry
## RENAMED Requirements
- FROM: `### Requirement: Write`
- TO: `### Requirement: Store`
""")
        self.assertEqual([r["operation"] for r in spec["requirements"]],
                         ["modified", "removed", "added", "renamed"])
        self.assertEqual(spec["requirements"][-1]["to"]["line"], 13)
        self.assertEqual(spec["requirements"][0]["statements"][0]["line"], 3)
        scenario, = spec["acceptance_criteria"]
        self.assertEqual(scenario["requirement"], "Save")
        self.assertEqual([s["line"] for s in scenario["steps"]], [5, 6])

    def test_examples_comments_and_tasks_do_not_define_requirements(self):
        text = """<!--
- FR-008: `HiddenService`
-->
```md
- FR-009: `ExampleService`
```
~~~
`SampleService`
~~~
- [ ] T001 Use `Widget.save()` in src/widget.ts for FR-002.
See [external](https://example.org/file.md) or `../private/file.py`
"""
        data = extract({"artifact": "tasks"}, text)
        self.assertFalse(data["requirements"])
        self.assertEqual([(r["value"], r["line"]) for r in data["references"]],
                         [("Widget.save", 10), ("src/widget.ts", 10), ("FR-002", 10)])
        self.assertFalse(extract({"artifact": "spec"}, text)["requirements"])
