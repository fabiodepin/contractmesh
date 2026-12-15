"""Reference-driven PHP and Go indexing, from policy to retrieval."""
from pathlib import Path
import tempfile
import unittest

from contractmesh.engine.index_explain import explain_index_path
from contractmesh.engine.preflight_change import preflight_change
from contractmesh.engine.workspace_search import load_index, run_build


class PHPGoTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.config = """name: example
repos:
  - path: .
    name: example
docs:
  contracts:
    - docs/contracts
index:
  mode: allowlist
  include:
    - docs/**
    - apps/mod_*/lib/**/*.php
    - pkg/**/*.go
  exclude:
    - apps/mod_a/lib/private/**
"""
        self.write(".contractmeshignore", "ignored.php\n")

    def write(self, path, text):
        dest = self.root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
        return dest

    def build(self, body, explicit=""):
        self.write("contractmesh.yml", self.config)
        header = "---\nid: API-001\n"
        if explicit:
            header += "related_anchors:\n  - " + explicit + "\n"
        self.write("docs/contracts/api.md", header + "---\n# API\n" + body)
        run_build(self.root)
        m, local = load_index(self.root)
        self.args = self.root, m, local
        self.contract = next(d for d in m["documents"] if d["kind"] == "contract")
        self.issues = {i["symbol"]: i for i in self.contract["symbol_diagnostics"]}
        self.anchors = {d["symbol"]: d for d in m["documents"] if d["kind"] == "code_anchor"}
        for a in self.anchors.values():
            self.assertTrue((self.root / local[a["id"]]["chunk_path"]).is_file())

    def test_php_types_imports_and_lines(self):
        path = "apps/mod_a/lib/Handlers/Receiver.php"
        self.write(path, r"""<?php
namespace App\Handlers;
use Vendor\Config as Settings;
use External\Client;
#[MyAttribute]
final readonly class Receiver {}
interface Listener {}
trait SharedLogic {}
enum Mode: string {}
class Unrelated {}
""")
        self.build("`Listener` `SharedLogic` `Mode` `Settings` `Client`", "Receiver")
        self.assertEqual(set(self.anchors), {"Receiver", "Listener", "SharedLogic", "Mode"})
        self.assertEqual(self.anchors["Receiver"]["line_start"], 6)
        self.assertEqual(self.anchors["Receiver"]["language"], "php")
        self.assertEqual(self.issues["Settings"]["packages"], ["Vendor"])
        self.assertEqual(self.issues["Client"]["category"], "external")
        self.assertEqual(explain_index_path(self.root, path)["indexed_as"], "code_anchor")
        self.assertEqual(self.anchors["Receiver"]["related_doc_ids"], [self.contract["id"]])

    def test_php_policy_comments_strings_and_ambiguity(self):
        for path in ("apps/mod_a/lib/private/No.php", "apps/mod_a/lib/ignored.php",
                     "apps/mod_a/lib/tests/No.php", "apps/other/lib/No.php", "apps/mod_a/lib/NoTest.php"):
            self.write(path, "<?php class Hidden {}")
        self.write("apps/mod_a/lib/Real.php", """<?php
# class Hidden {}
/*
class Hidden {}
*/
$x = 'a
class Hidden {}';
$x = <<<'TEXT'
class Hidden {}
TEXT;
class Duplicate {}
""")
        self.write("apps/mod_b/lib/Other.php", "<?php final class Duplicate {}")
        (self.root / "apps/mod_a/lib/Link.php").symlink_to(self.root / "apps/other/lib/No.php")
        self.build("`Hidden` `Duplicate`")
        self.assertFalse(self.anchors)
        self.assertEqual(self.issues["Duplicate"]["reason"], "ambiguous")
        self.assertEqual(self.issues["Hidden"]["reason"], "not_found")

    def test_go_method_receiver_and_bare_alias(self):
        self.write("pkg/service.go", """package api
func (s *Store[K, V]) Update() {}
func (Reader) Read() {}
func (h Handler) Start() {}
func (h Handler) private() {}
""")
        self.build("`Reader.Read` `Start` `cmd.Env`", "Store.Update")
        self.assertEqual(set(self.anchors), {"Store.Update", "Reader.Read", "Handler.Start"})
        self.assertEqual(len(self.contract["code_anchors"]), 3)
        self.assertEqual(self.issues, {})
        result, error = preflight_change(*self.args, symbol="Store.Update")
        self.assertIsNone(error)
        self.assertIn("API-001", result["card"]["review"])

    def test_go_ambiguity_and_interface(self):
        self.write("pkg/run.go", """package jobs
type Worker interface {
    Execute() error
}
func (a *Alpha) Execute() error { return nil }
func (b Beta) Execute() error { return nil }
// func (f Fake) Execute() {}
var txt = `
func (f Fake) Execute() {}
`
""")
        self.write("pkg/fake_test.go", "func (f Fake) Execute() {}")
        self.build("`Execute`", "Worker.Execute")
        self.assertEqual(len(self.issues["Execute"]["candidates"]), 3)
        self.assertEqual(self.contract["code_anchors"], [self.anchors["Worker.Execute"]["id"]])
        self.assertEqual(self.anchors["Worker.Execute"]["anchor_type"], "go_interface_method")
        self.assertEqual(self.anchors["Worker.Execute"]["line_start"], 3)
        self.assertEqual(self.anchors["Alpha.Execute"]["related_doc_ids"], [])
        self.assertEqual(len(self.anchors), 3)

    def test_ambiguous_methods_do_not_displace_explicit_types(self):
        self.config += "  code_anchor_cap_per_repo: 1\n"
        self.write("pkg/run.go", "func (a Alpha) Run() {}\nfunc (b Beta) Run() {}")
        self.write("apps/mod_a/lib/Worker.php", "<?php class Worker {}")
        self.build("`Run`", "Worker")
        self.assertEqual(set(self.anchors), {"Worker"})
        self.assertEqual(self.issues["Run"]["reason"], "ambiguous")
