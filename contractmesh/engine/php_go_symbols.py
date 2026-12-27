"""Declaration patterns for PHP types and exported Go methods in documented APIs."""
from __future__ import annotations

import re
from collections.abc import Callable, Iterator

_PHP_NON_CODE = re.compile(
    r"""//[^\n]*|\#(?!\[)[^\n]*|/\*.*?(?:\*/|\Z)|'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|"""
    r"""<<<[ \t]*['"]?(\w+)['"]?[^\n]*\n.*?^[ \t]*\1\b""",
    re.MULTILINE | re.DOTALL,
)
_PHP_TYPE = re.compile(
    r"^[ \t]*(?:(?:abstract|final|readonly)\s+)*(class|interface|trait|enum)\s+([A-Za-z_]\w*)\b",
    re.MULTILINE | re.IGNORECASE,
)
_PHP_NAMESPACE = re.compile(r"^[ \t]*namespace\s+([\w\\]+)\s*[;{]", re.MULTILINE)
_PHP_USE = re.compile(
    r"^[ \t]*use\s+\\?([\w\\]+)\\(\w+)(?:\s+as\s+(\w+))?\s*;", re.MULTILINE
)

_GO_RECEIVER = re.compile(
    r"^\s*func\s*\(\s*(?:\w+\s+)?\*?([A-Za-z_]\w*)"
    r"(?:\s*\[[^\]]+\])?\s*\)\s*([A-Z]\w*)\s*\(", re.MULTILINE
)
_GO_INTERFACE = re.compile(
    r"^[ \t]*type\s+(\w+)(?:\s*\[[^\]]+\])?\s+interface\s*\{([^{}]*)\}",
    re.MULTILINE,
)
_GO_SIGNATURE = re.compile(r"(?:^|;)\s*([A-Z]\w*)\s*\(", re.MULTILINE)


def declared_go_package(masked: str) -> str:
    """Read a single leading package clause after comments and literals were masked."""
    code = masked.removeprefix("\ufeff").lstrip()
    match = re.match(r"package[ \t]+([^\W\d]\w*)[ \t]*;?[ \t]*(?:\n|$)", code)
    if not match or match[1] == "_" or re.search(r"(?m)^[ \t]*package\b", code[match.end():]):
        return ""
    return match[1]


def mask_php(raw: str, *, mask: Callable[[re.Match], str] | None = None) -> str:
    masked = _PHP_NON_CODE.sub(mask or (lambda m: re.sub(r"[^\n]", " ", m[0])), raw)
    return masked.replace("<?php", "     ")


def php_declarations(text: str) -> Iterator[tuple[str, int, str]]:
    for match in _PHP_TYPE.finditer(text):
        kind, name = match.groups()
        yield name, text.count("\n", 0, match.start(2)) + 1, "php_" + kind.lower()


def php_packages(text: str) -> set[str]:
    return set(_PHP_NAMESPACE.findall(text))


def php_imports(text: str) -> Iterator[tuple[str, str, str | None, int]]:
    # Trait inclusions in class bodies are not namespace imports.
    for match in _PHP_USE.finditer(text):
        prefix = text[:match.start()]
        if prefix.count("{") != prefix.count("}"):
            continue
        package, name, alias = match.groups()
        yield package, name, alias, text.count("\n", 0, match.start(2)) + 1


def go_methods(text: str) -> Iterator[tuple[str, int, str]]:
    for match in _GO_RECEIVER.finditer(text):
        receiver, method = match.groups()
        yield f"{receiver}.{method}", text.count("\n", 0, match.start(2)) + 1, "go_method"
    for interface in _GO_INTERFACE.finditer(text):
        for method in _GO_SIGNATURE.finditer(interface[2]):
            offset = interface.start(2) + method.start(1)
            yield f"{interface[1]}.{method[1]}", text.count("\n", 0, offset) + 1, "go_interface_method"
