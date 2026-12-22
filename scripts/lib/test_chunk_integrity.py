"""Portable chunk filenames and document identity checks."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_paths import workspace_layout
from contractmesh.engine.workspace_search import (
    best_chunks_for_doc, index_status, load_index, read_chunk_by_id, read_doc_chunks,
)


class ChunkIntegrityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.write("contractmesh.yml", """name: app
repos:
  - path: .
    name: app
index:
  mode: allowlist
  include:
    - src/**
    - docs/**
""")
        self.write("src/global/types/search.ts",
                   "export interface queryFilter { text: string }\n"
                   "export type QueryFilter = queryFilter\n")
        self.write("docs/contracts/a-b.md", "# One\n## Notes\nFirst\n")
        self.write("docs/contracts/a/b.md", "# Two\nSecond\n")
        self.write("docs/" + "é" * 95 + "/" + "é" * 95 + ".md", "# Long path\n")

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def build(self):
        sync_index(self.root, quiet=True)
        manifest, self.local = load_index(self.root)
        self.ids = {d["symbol"]: d["id"] for d in manifest["documents"] if "symbol" in d}

    def test_distinct_files_and_stable_public_ids(self):
        self.build()
        self.assertEqual(set(self.ids), {"queryFilter", "QueryFilter"})
        self.assertEqual(len(self.local), 5)
        paths = {key: d["chunk_path"] for key, d in self.local.items()}
        self.assertEqual(len({path.casefold() for path in paths.values()}), len(paths))
        for sym, doc_id in self.ids.items():
            self.assertEqual(doc_id, f"anchor:app:src/global/types/search.ts#{sym}")
            row = read_chunk_by_id(self.root, self.local, doc_id + "#0")
            self.assertEqual((row["doc_id"], row["heading"]), (doc_id, sym))
        for doc_id, path in paths.items():
            self.assertLessEqual(len(Path(path).name.encode()), 255)
            rows = read_doc_chunks(self.root, self.local, doc_id)
            self.assertEqual([r["chunk_id"] for r in rows],
                             [f"{doc_id}#{i}" for i in range(self.local[doc_id]["chunk_count"])])
        sync_index(self.root, force=True, quiet=True)
        self.assertEqual(paths, {k: d["chunk_path"] for k, d in load_index(self.root)[1].items()})
        self.assertFalse(sync_index(self.root, quiet=True))

    def test_legacy_collision_triggers_sync(self):
        self.build()
        path = workspace_layout(self.root).local_index_path
        index = json.loads(path.read_bytes())
        for entry in index["documents"]:
            if entry["id"] in self.ids.values():
                symbol = entry["id"].split("#")[-1]
                legacy = f".contractmesh/index/chunks/app/{symbol}.jsonl"
                self.write(legacy, (self.root / entry["chunk_path"]).read_text(encoding="utf-8"))
                entry["chunk_path"] = legacy
        path.write_text(json.dumps(index), encoding="utf-8")
        status = index_status(self.root)
        self.assertEqual(status["chunk_path_collisions"], 1)
        self.assertTrue(status["recommend_rebuild"])
        self.assertTrue(sync_index(self.root, quiet=True))
        self.assertFalse(index_status(self.root, deep=True)["recommend_rebuild"])

    def test_long_anchor_names_and_openapi(self):
        self.write("src/global/types/" + "x" * 170 + ".ts",
                   "export type First = string\nexport type Second = string\n")
        self.write("docs/openapi.json", '{"openapi":"3.0.0"}')
        self.build()
        self.assertIn("First", self.ids)
        self.assertIn("Second", self.ids)
        st = index_status(self.root, deep=True)
        self.assertEqual(st["openapi_spec_count"], 1)
        self.assertEqual(st["invalid_chunk_files_count"], 0)
        self.assertEqual(st["chunk_path_collisions"], 0)

    def test_repeated_definition_has_one_consistent_anchor(self):
        # Workspaces created by older basic templates declare a service twice.
        self.write("src/example.py", "class WidgetService:\n    old = True\n"
                   "class WidgetService:\n    current = True\n")
        self.build()
        doc_id = self.ids["WidgetService"]
        manifest, local = load_index(self.root)
        entries = [doc for doc in manifest["documents"] if doc["id"] == doc_id]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["line_start"], 3)
        row = read_chunk_by_id(self.root, local, doc_id + "#0")
        self.assertIn("current = True", row["text"])
        self.assertNotIn("old = True", row["text"])
        self.assertFalse(index_status(self.root, deep=True)["recommend_rebuild"])

    def test_check_reports_mismatched_files(self):
        self.build()
        target = self.root / self.local[self.ids["QueryFilter"]]["chunk_path"]
        other = self.root / self.local[self.ids["queryFilter"]]["chunk_path"]
        target.write_bytes(other.read_bytes())
        result = subprocess.run(
            [sys.executable, "-m", "contractmesh.cli.main", "--workspace", str(self.root), "check"],
            text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("1 invalid", result.stdout)
        self.assertIn("contractmesh sync --force", result.stdout)

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "requires the MCP extra")
    def test_mcp_rejects_a_foreign_chunk(self):
        from contractmesh.mcp import server

        self.build()
        key = self.ids["QueryFilter"]
        with patch.object(server, "_workspace", return_value=self.root):
            row = json.loads(server.get_doc_chunks(key))["chunks"][0]
            self.assertEqual(row["doc_id"], key)
            (self.root / self.local[key]["chunk_path"]).write_text(
                json.dumps({**row, "doc_id": self.ids["queryFilter"]}), encoding="utf-8")
            self.assertEqual(json.loads(server.get_chunk(key + "#0"))["error"], "chunk_not_found")
            self.assertEqual(json.loads(server.get_doc_chunks(key))["error"], "chunk_not_found")
            self.assertTrue(json.loads(server.index_status(deep=True))["recommend_rebuild"])

    def test_mismatched_rows_are_never_served(self):
        self.build()
        doc_id = self.ids["QueryFilter"]
        other = self.ids["queryFilter"]
        path = self.root / self.local[doc_id]["chunk_path"]
        row = json.loads(path.read_bytes())
        for changes in ({"doc_id": other}, {"chunk_id": other + "#0"}, {"chunk_id": doc_id + "#1"}):
            with self.subTest(changes=changes):
                path.write_text(json.dumps({**row, **changes}), encoding="utf-8")
                self.assertIsNone(read_chunk_by_id(self.root, self.local, doc_id + "#0"))
                self.assertFalse(read_doc_chunks(self.root, self.local, doc_id))
                self.assertEqual(best_chunks_for_doc(self.root, self.local, doc_id, [])[0], [])
                status = index_status(self.root, deep=True)
                self.assertEqual(status["invalid_chunk_files_count"], 1)
                self.assertTrue(status["recommend_rebuild"])

    def test_corrupt_section_does_not_produce_partial_results(self):
        self.build()
        doc = next(d for d in self.local.values() if d["chunk_count"] > 1)
        path = self.root / doc["chunk_path"]
        first = path.read_bytes().splitlines(keepends=True)[0]
        for tail in (b"", b"{", b"null", first, b"\xff"):
            with self.subTest(tail=tail):
                path.write_bytes(first + tail)
                self.assertFalse(read_doc_chunks(self.root, self.local, doc["id"]))
                self.assertEqual(index_status(self.root, deep=True)["invalid_chunk_files_count"], 1)
