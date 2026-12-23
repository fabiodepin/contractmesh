"""Go standard library selectors and Windows procedure evidence."""
from __future__ import annotations

import re
from collections import Counter

from .evidence_selection import Evidence
from .scoped_declarations import _direct, _end

_EXTRA = {"crypto/tls", "net/http", "golang.org/x/sys/windows"}
GO_RUNTIME_TOKENS = {f'"{path}"' for path in _EXTRA}
_SELECTOR = re.compile(r"(?<![\w.])http\.ProxyFromEnvironment\b")
_CONFIG = re.compile(r"(?<![\w.])tls\.Config\s*\{")
_FIELD = re.compile(r"\bInsecureSkipVerify\s*:")
_FUNCTION = re.compile(r"^func\s+(?:\([^()]*\)\s*)?\w+\s*\([^{}]*\)[^;{}\n]*\{", re.M)
_ATTR = re.compile(r"(?<![\w.])(\w+)\.SysProcAttr\s*=\s*&syscall\.SysProcAttr\s*\{")
_HIDE = re.compile(r"(?<![\w.])(\w+)\.SysProcAttr\.HideWindow\s*=(?!=)")
_DLL = r'windows\.NewLazySystemDLL\("([a-zA-Z0-9_-]+\.dll)"\)'
_LIBRARY = re.compile(r"^[ \t]*(?:var\s+)?(\w+)\s*=\s*" + _DLL + r"[ \t]*$", re.M)
_PROC = re.compile(r"^[ \t]*(?:var\s+)?(\w+)\s*=\s*(?:" + _DLL +
                   r'|(\w+))\.NewProc\("([A-Z]\w*)"\)[ \t]*$', re.M)
_BINDING = re.compile(r"(?<![\w.])(\w+)\s*:?=(?!=)")
_CALL = re.compile(r"(?<![\w.])(\w+)\.Call\s*\(")


def _shadowed(text: str, name: str) -> bool:
    return bool(re.search(rf"\b(?:var|type|const)\s+{name}\b|(?<![\w.]){name}(?:\s*,\s*\w+)*\s*:=|"
                          rf"[(,]\s*{name}\s+[*\w]", text))


def _procedures(raw: str, text: str, wanted: set[str]):
    # Require a single package-level declaration before the first function.
    # Read the literal arguments only after checking the unmasked identifier.
    first = _FUNCTION.search(text)
    if not first:
        return
    counts = Counter(m[1] for m in _BINDING.finditer(text))

    def declarations(pattern):
        for m in pattern.finditer(raw, 0, first.start()):
            if (text.startswith(m[1], m.start(1)) and counts[m[1]] == 1
                    and not _shadowed(text[first.start():], m[1])):
                yield m

    libraries = {m[1]: m[2] for m in declarations(_LIBRARY)}
    procs = {}
    for m in declarations(_PROC):
        variable, direct, handle, name = m.groups()
        dll = direct or libraries.get(handle)
        if dll and name in wanted:
            procs[variable] = name, dll, m.start(1)
    for call in _CALL.finditer(text, first.start()):
        if call[1] in procs:
            name, dll, binding = procs[call[1]]
            yield name, call.start(), dll, binding


def _hide_assignments(text: str):
    for function in _FUNCTION.finditer(text):
        end = _end(text, function.end())
        if end is None:
            continue
        for init in _ATTR.finditer(text, function.end(), end):
            for use in _HIDE.finditer(text, init.end(), end):
                if use[1] != init[1]:
                    continue
                between = text[init.end():use.start()]
                if re.search(rf"\b{init[1]}(?:\.SysProcAttr)?\s*:?=(?!=)|\bfunc\b", between):
                    break
                yield use.start(), init.start()
                break


def go_runtime(path: str, raw: str, text: str, packages: set[str], wanted: set[str]):
    def line(offset):
        return text.count("\n", 0, offset) + 1

    if "ProxyFromEnvironment" in wanted and "net/http" in packages and not _shadowed(text, "http"):
        if use := _SELECTOR.search(text):
            yield "ProxyFromEnvironment", Evidence(path, line(use.start()), "go_selector", "net/http",
                                                  usage="http.ProxyFromEnvironment")
    if "InsecureSkipVerify" in wanted and "crypto/tls" in packages and not _shadowed(text, "tls"):
        for config in _CONFIG.finditer(text):
            end = _end(text, config.end())
            if end is not None:
                for field in _FIELD.finditer(text, config.end(), end):
                    if _direct(text, config.end(), field.start()):
                        yield "InsecureSkipVerify", Evidence(path, line(field.start()), "go_field", "crypto/tls",
                                                            usage="tls.Config.InsecureSkipVerify")
    if ("HideWindow" in wanted and "HideWindow" in text
            and "syscall" in packages and not _shadowed(text, "syscall")):
        for use, binding in _hide_assignments(text):
            yield "HideWindow", Evidence(path, line(use), "go_field", "syscall",
                                         usage="syscall.SysProcAttr.HideWindow", binding_line=line(binding))
    if "golang.org/x/sys/windows" in packages and ".NewProc(" in text and not _shadowed(text, "windows"):
        for name, use, dll, binding in _procedures(raw, text, wanted):
            yield name, Evidence(path, line(use), "windows_proc", dll, usage=f"{name} via LazyProc.Call",
                                 binding_line=line(binding))
