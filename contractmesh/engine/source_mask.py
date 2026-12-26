"""Hide comments and literals while preserving declaration offsets."""
from __future__ import annotations

import re
from collections.abc import Callable

from .php_go_symbols import mask_php

# Mask comments and multiline literals without moving declaration lines.
_NON_CODE = re.compile(
    r'//[^\n]*|/\*.*?(?:\*/|\Z)|""".*?"""|`(?:\\.|[^`\\])*`|"(?:\\.|[^"\n\\])*"',
    re.DOTALL,
)

# Go raw strings end at the next backtick, even after a backslash.
_GO_NON_CODE = re.compile(
    r"""//[^\n]*|/\*.*?(?:\*/|\Z)|`[^`]*`|"(?:\\.|[^"\n\\])*"|'(?:\\.|[^'\n\\])*'""",
    re.DOTALL,
)
TS_NON_CODE = re.compile(_NON_CODE.pattern + r"|'(?:\\.|[^'\\\n])*'", re.DOTALL)
# In Python // is floor division. Only # starts a comment outside strings.
_PY_NON_CODE = re.compile(
    r"""#[^\n]*|(?P<triple>"{3}|'{3})(?:\\.|(?!(?P=triple))[^\\])*(?:(?P=triple)|\Z)|"""
    r'''(?:'(?:\\.|[^'\n\\])*'|"(?:\\.|[^"\n\\])*")''',
    re.DOTALL,
)


def mask_source(path: str, raw: str, mask: Callable[[re.Match], str] | None = None) -> str:
    """Mask comments and strings without moving source locations."""
    if path.endswith(".php"):
        return mask_php(raw, mask=mask)
    pattern = _GO_NON_CODE if path.endswith(".go") else TS_NON_CODE
    if path.endswith(".py"):
        pattern = _PY_NON_CODE
    return pattern.sub(mask or (lambda m: re.sub(r"[^\n]", " ", m[0])), raw)
