"""Runtime providers require local, verifiable use without implementation links."""
import tempfile
import unittest
from pathlib import Path

from contractmesh.cli.symbols import symbol_report
from contractmesh.engine.sync import sync_index
from contractmesh.engine.workspace_search import load_index

CONFIG = """name: demo
repos:
  - name: app
    path: app
  - name: other
    path: other
docs:
  contracts:
    - docs/contracts
index:
  mode: allowlist
  include:
    - app/**
    - other/**
  exclude:
    - app/private/**
  drift: true
"""


class RuntimeEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "other").mkdir()
        self.write("contractmesh.yml", CONFIG)

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def build(self, body):
        path = "app/docs/contracts/page.md"
        self.write(path, body)
        self.assertTrue(sync_index(self.root, quiet=True))
        self.issues = {i["symbol"]: i for i in symbol_report(self.root)["issues"] if i["document"] == path}
        doc = next(d for d in load_index(self.root)[0]["documents"] if d["path"] == path)
        self.assertFalse(doc["code_anchors"])

    def external(self, name, package, line=None):
        issue = self.issues[name]
        self.assertEqual(issue["category"], "external", issue)
        self.assertEqual(issue["classification_source"], "inferred")
        self.assertEqual(issue["review_status"], "explained")
        self.assertEqual(issue["packages"], [package])
        top = issue["evidence_selection"]["top"][0]
        self.assertEqual(top["repo"], "app")
        self.assertTrue(top["usage"])
        if line:
            self.assertEqual(top["line"], line)
        return top

    def pending(self, *names):
        for name in names:
            self.assertEqual(self.issues[name]["review_status"], "pending", self.issues[name])

    def test_types_require_the_documented_field_or_query_parameter(self):
        self.write("app/Options.java", """class Options {
    private Integer retries;
    private Boolean enabled;
    static void parse(Integer page, Integer size) {}
}""")
        self.build("`Options.enabled` is `Boolean`.\n`retries` must fit in `Integer`.")
        self.external("Boolean", "java.lang", 3)
        self.external("Integer", "java.lang", 2)
        self.build("Query parameter `page=999999999999` exceeds `Integer`.")
        self.external("Integer", "java.lang", 4)
        self.build("The browser checks the `Integer` range.\n`Other.enabled` uses `Boolean`.")
        self.pending("Integer", "Boolean")

    def test_exceptions_and_servlet_receiver(self):
        self.write("app/Input.java", """import jakarta.servlet.http.HttpServletRequest;
class Input {
    String ip(HttpServletRequest req) {
        try { return req.getRemoteAddr(); }
        catch (NumberFormatException ex) { throw new IllegalArgumentException(ex); }
    }
    String host() {
        HttpServletRequest local = current();
        return local.getServerName();
    }
}""")
        self.build("Handle `IllegalArgumentException` and `NumberFormatException`.\n"
                   "HTTP client IP via `RemoteAddr` and host via `ServerName`.")
        for name in ("IllegalArgumentException", "NumberFormatException"):
            self.external(name, "java.lang", 5)
        for name, line in (("RemoteAddr", 4), ("ServerName", 9)):
            self.external(name, "jakarta.servlet.http.HttpServletRequest", line)

    def test_getters_do_not_borrow_types_from_other_scopes(self):
        self.write("app/Other.java", """import javax.servlet.http.HttpServletRequest;
class Other {
    void init(HttpServletRequest req) {}
    String ip(Custom req) { return req.getRemoteAddr(); }
    String host() {
        if (ready) { HttpServletRequest req = current(); }
        return req.getServerName();
    }
    // throw new IllegalArgumentException();
    String sample = "catch (NumberFormatException e)";
}""")
        self.build("HTTP `RemoteAddr` and `ServerName`.\n`IllegalArgumentException` or `NumberFormatException`.")
        self.pending("RemoteAddr", "ServerName", "IllegalArgumentException", "NumberFormatException")

    def test_direct_exception_code_and_named_methods_beat_unrelated_examples(self):
        for file, code, methods in (("Entry", "INPUT_ERROR", "void validate() {} void normalize() {}"),
                                    ("Format", "OTHER_ERROR", "")):
            self.write(f"app/{file}.java", """import javax.servlet.http.HttpServletRequest;
class %s {
    %s
    String host(HttpServletRequest req) { return req.getServerName(); }
    void check() {
        try { parse(); } catch (NumberFormatException e) { throw new Failure("%s"); }
    }
}""" % (file, methods, code))
        self.build("Map `NumberFormatException` to `INPUT_ERROR`. See `Format.check`.\n"
                   "HTTP `ServerName` is relevant to `validate` and `normalize`.")
        row = self.external("NumberFormatException", "java.lang", 6)
        self.assertEqual(row["path"], "app/Entry.java")
        self.assertIn("INPUT_ERROR", row["matched_terms"])
        host = self.external("ServerName", "javax.servlet.http.HttpServletRequest", 4)
        self.assertEqual(host["path"], "app/Entry.java")
        self.assertEqual(host["matched_terms"], ["normalize", "validate"])
        for row in self.issues.values():
            self.assertEqual(row["evidence_selection"]["candidate_count"], 2)
            self.assertEqual(row["evidence_selection"]["status"], "selected")
            self.assertNotIn("OTHER_ERROR", str(row))

    def test_equal_sources_remain_tied_and_explicit_requests_stay_pending(self):
        for name in ("Sheet", "Notice"):
            self.write(f"app/{name}.vue", "<template><Teleport to='body'/></template>")
        self.write("app/controllers.ts", "const request = new AbortController()")
        self.build("---\nrelated_anchors:\n  - AbortController\n---\nVue `Teleport`.\n`AbortController`.")
        self.external("Teleport", "vue")
        group = self.issues["Teleport"]["evidence_selection"]
        self.assertEqual((group["status"], group["top_count"]), ("tied", 2))
        self.assertEqual(self.issues["AbortController"]["category"], "unclassified")

    def test_live_browser_usage_cannot_replace_display_context_or_mock_implementations(self):
        self.write("app/helpers.ts", "const ctrl = new AbortController()")
        self.write("app/examples.js", """const example = /new BroadcastChannel()/
window.AudioContext = polyfill
const audio = window.AudioContext""")
        self.write("app/sound.stories.ts", "const audio = new AudioContext()")
        self.build("Label: `AbortController`.\n`BroadcastChannel` or `AudioContext`.")
        self.assertEqual(self.issues["AbortController"]["category"], "label")
        self.pending("BroadcastChannel", "AudioContext")

    def test_vue_builtin_and_browser_use_sites(self):
        self.write("app/Overlay.vue", """<template>
  <Teleport to="body" />
</template>
<script setup>
const events = new BroadcastChannel('updates')
</script>""")
        self.write("app/sound.js", "// window.AudioContext\nconst Audio = window.AudioContext || fallback")
        self.write("app/request.ts", "const controller = new AbortController()")
        self.build("Vue DOM via `Teleport`.\nUse `BroadcastChannel`, `AudioContext` and `AbortController`.")
        self.external("Teleport", "vue", 2)
        self.external("BroadcastChannel", "Web API", 5)
        self.external("AudioContext", "Web API", 2)
        self.external("AbortController", "Web API", 1)

    def test_requires_live_unshadowed_usage(self):
        self.write("app/Example.vue", """<template><!-- <Teleport/> --></template>""")
        self.write("app/Local.vue", """<template><Teleport/></template>
<script setup>import Teleport from './custom'</script>""")
        self.write("app/demo.js", """function run(AbortController) { return new AbortController() }
const window = fake
const audio = window.AudioContext
const example = 'new BroadcastChannel()'
/* new BroadcastChannel() */
""")
        self.write("app/alias.ts", "import BroadcastChannel from './local'\nnew BroadcastChannel()")
        self.build("Vue DOM `Teleport`.\n`AudioContext`, `AbortController`, `BroadcastChannel`.")
        self.pending("Teleport", "AudioContext", "AbortController", "BroadcastChannel")

    def test_policy_scope_and_explicit_obligation(self):
        self.write("app/Overlay.vue", "<template><Teleport to='body'/></template>")
        self.write("other/Audio.js", "new AudioContext()")
        for path in ("app/private/test.js", "app/tests/test.js", "app/App.spec.js", "app/App.min.js"):
            self.write(path, "new AbortController()")
        (self.root / "app/link.js").symlink_to(self.root / "other/Audio.js")
        self.build("---\nrelated_anchors:\n  - Teleport\n---\nVue `Teleport`.\n`AudioContext` and `AbortController`.")
        self.pending("Teleport", "AudioContext", "AbortController")

    def test_go_fields_and_function_value(self):
        self.write("app/net.go", '''package demo
import (
    "crypto/tls"
    "net/http"
    "syscall"
)
func setup(cmd *Command) {
    cfg := tls.Config{InsecureSkipVerify: false}
    proxy := http.ProxyFromEnvironment
    cmd.SysProcAttr = &syscall.SysProcAttr{}
    cmd.SysProcAttr.HideWindow = true
}''')
        self.build("`InsecureSkipVerify`, `ProxyFromEnvironment`, `HideWindow`.")
        self.external("InsecureSkipVerify", "crypto/tls", 8)
        self.external("ProxyFromEnvironment", "net/http", 9)
        self.external("HideWindow", "syscall", 11)

    def test_go_requires_import_and_matching_receiver(self):
        self.write("app/net.go", '''package demo
import (
    "net/http"
    secure "crypto/tls"
    "syscall"
)
func setup() {
    http := fake()
    proxy := http.ProxyFromEnvironment
    cfg := tls.Config{InsecureSkipVerify: false}
    cmd.SysProcAttr = &syscall.SysProcAttr{}
    another.SysProcAttr.HideWindow = true
}
func other() { cmd.SysProcAttr.HideWindow = true }''')
        self.build("`InsecureSkipVerify`, `ProxyFromEnvironment`, `HideWindow`.")
        self.pending("InsecureSkipVerify", "ProxyFromEnvironment", "HideWindow")

    def test_go_field_cannot_escape_nested_literal_or_reassigned_parent(self):
        self.write("app/nested.go", '''package demo
import (
    "crypto/tls"
    "syscall"
)
func setup() {
    cfg := tls.Config{Other: Custom{InsecureSkipVerify: true}}
    cmd.SysProcAttr = &syscall.SysProcAttr{}
    cmd = replacement()
    cmd.SysProcAttr.HideWindow = true
}''')
        self.build("`InsecureSkipVerify` and `HideWindow`.")
        self.pending("InsecureSkipVerify", "HideWindow")

    def test_different_dll_providers_do_not_identify_one_external_api(self):
        for name in ("first", "second"):
            self.write(f"app/{name}.go", f'''package demo
import "golang.org/x/sys/windows"
var {name} = windows.NewLazySystemDLL("{name}.dll").NewProc("ShowWindow")
func call_{name}() {{ {name}.Call() }}''')
        self.build("Win32 `ShowWindow`.")
        self.pending("ShowWindow")

    def test_dll_procedure_requires_load_binding_and_call(self):
        self.write("app/dialog.go", '''package demo
import "golang.org/x/sys/windows"
var (
    lib = windows.NewLazySystemDLL("user32.dll")
    show = lib.NewProc("ShowWindow")
    idle = lib.NewProc("GetActiveWindow")
)
var closeDialog = windows.NewLazySystemDLL("user32.dll").NewProc("EndDialog")
func run() {
    show.Call()
    closeDialog.Call()
    // idle.Call()
}''')
        self.build("Win32 `ShowWindow`, `EndDialog`, `GetActiveWindow`.")
        self.assertEqual(self.external("ShowWindow", "user32.dll", 10)["binding_line"], 5)
        self.assertEqual(self.external("EndDialog", "user32.dll", 11)["binding_line"], 8)
        self.pending("GetActiveWindow")

    def test_dll_reassignment_and_unrelated_strings(self):
        self.write("app/dialog.go", '''package demo
import "golang.org/x/sys/windows"
var show = windows.NewLazySystemDLL("user32.dll").NewProc("ShowWindow")
// var closeDialog = windows.NewLazySystemDLL("user32.dll").NewProc("EndDialog")
func run() {
    show := other()
    show.Call()
    closeDialog.Call()
}''')
        self.build("Win32 `ShowWindow` and `EndDialog`.")
        self.pending("ShowWindow", "EndDialog")
