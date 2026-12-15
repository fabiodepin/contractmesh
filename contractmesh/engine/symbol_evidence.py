"""Source hints for unresolved names. These never create implementation anchors."""
from __future__ import annotations

import re

_GO_STRUCT = re.compile(r"^[ \t]*type\s+(\w+)\s+struct\s*\{([^{}]*)\}", re.M)
_GO_MEMBER = re.compile(r"(?:^|;)[ \t]*([A-Z]\w*)[ \t]+(?:[\w*\[])", re.M)
_GO_VAR = re.compile(r"\bvar\s+(\w+)\s+\*?((?:\w+\.)?[A-Z]\w*)\b")
_GO_ACCESS = re.compile(r"\b([a-z_]\w*)\.([A-Z]\w*)\b(?!\s*\()")
_TRANSLATE = re.compile(r"(?:\bgettext|\btranslate|\b__|\bt)\s*\(\s*$")
_CONSTANT = re.compile(r"\b([A-Z][A-Z0-9_]*)\s*=\s*$")
_VALUE_CONTEXT = re.compile(
    r"\b(?:defaults?|(?:default|allowed|literal) values?|seed data|kind|mode|option)\b[^\n.]{0,60}$", re.I
)
_DESIGN_CONTEXT = re.compile(
    r"\b(?:matches|mirrors|modeled after|modelled after|based on|visual reference:?)\s+"
    r"(?:[\w.-]+\s+){0,3}$", re.I
)
_UI_TERMS = re.compile(r"\b(?:toolbar|layout|grid|buttons?|sidebar|styling|visual|design|UI)\b", re.I)


class SourceHints:
    """Retain a location and a short explanation, never the surrounding source."""

    def __init__(self, wanted: set[str]):
        self.wanted = wanted
        self.hints: dict[str, dict[str, str]] = {}

    def _remember(self, name: str, category: str, path: str, line: int, detail: str) -> None:
        by_kind = self.hints.setdefault(name, {})
        by_kind.setdefault(category, f"{path}:{line} ({detail})")

    def literal(self, path: str, token: re.Match) -> None:
        raw = token[0]
        if raw[0] not in ("'", '"', "`") or raw[1:-1] not in self.wanted:
            return
        name = raw[1:-1]
        text, offset = token.string, token.start()
        prefix = text[max(0, offset - 100):offset]
        line = text.count("\n", 0, offset) + 1
        if _TRANSLATE.search(prefix):
            self._remember(name, "translation", path, line, "translation call")
        elif match := _CONSTANT.search(prefix):
            self._remember(name, "constant", path, line, f"constant {match[1]}")
        elif prefix.rstrip().endswith(("(", ",", "=", ":")):
            self._remember(name, "literal", path, line, "string value")

    def go_fields(self, path: str, masked: str) -> None:
        for struct in _GO_STRUCT.finditer(masked):
            for member in _GO_MEMBER.finditer(struct[2]):
                if member[1] in self.wanted:
                    offset = struct.start(2) + member.start(1)
                    line = masked.count("\n", 0, offset) + 1
                    self._remember(member[1], "field", path, line, f"{struct[1]}.{member[1]}")

        # For fields from dependencies require a typed variable in the same function.
        for block in re.finditer(r"^func\b.*?(?=^func\b|\Z)", masked, re.M | re.S):
            body = block[0]
            variables = {m[1]: (m[2], m.end()) for m in _GO_VAR.finditer(body)}
            if not variables:
                continue
            for match in _GO_ACCESS.finditer(body):
                var, name = match.groups()
                if name not in self.wanted or var not in variables:
                    continue
                kind, start = variables[var]
                if start > match.start():
                    continue
                line = masked.count("\n", 0, block.start() + match.start()) + 1
                self._remember(name, "field", path, line, f"{kind}.{name}")

    def lookup(self, name: str, document: str) -> dict | None:
        hints = self.hints.get(name, {})
        for category in ("field", "translation"):
            if category in hints:
                return {"category": category, "evidence": hints[category]}
        for match in re.finditer(r"`" + re.escape(name) + r"`", document):
            prefix = document[max(0, match.start() - 100):match.start()]
            near = prefix + document[match.end():match.end() + 90]
            if _DESIGN_CONTEXT.search(prefix) and _UI_TERMS.search(near):
                line = document.count("\n", 0, match.start()) + 1
                return {"category": "design_reference", "evidence": f"UI comparison on document line {line}"}
            if ("constant" in hints or "literal" in hints) and _VALUE_CONTEXT.search(prefix):
                return {"category": "literal", "evidence": hints.get("constant") or hints["literal"]}
        return None
