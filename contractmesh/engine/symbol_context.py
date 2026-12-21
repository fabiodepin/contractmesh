"""Document-local cues for inferred mentions, evaluated before any cross-link."""
from __future__ import annotations

import re

_DIRECTIVES = frozenset("""
PrivateTmp BindReadOnlyPaths CapabilityBoundingSet ProtectSystem ProtectHome
NoNewPrivileges ReadWritePaths ReadOnlyPaths RestrictAddressFamilies
EnvironmentFile ExecStart ExecStop WorkingDirectory RuntimeDirectory
RestartSec WantedBy MemoryMax TasksMax KillMode TimeoutStartSec
""".split())
_HEADERS = {"Forwarded", "Host", "Origin", "Referer", "Cookie", "Accept", "From",
            "Subject", "Location", "Via", "Connection", "Date", "Server"}
_DESIGN_CONTEXT = re.compile(
    r"\b(?:matches|mirrors|modeled after|modelled after|based on|visual reference:?)\s+"
    r"(?:[\w.-]+\s+){0,3}$", re.I
)
_UI_TERMS = re.compile(r"\b(?:toolbar|layout|grid|buttons?|sidebar|styling|visual|design|UI)\b", re.I)


# Match the introducer immediately before a name or a short list of names.
# Do not carry a label or a negation over arbitrary prose in the same sentence.
_LIST = r"(?:`[\w.]+`\s*(?:[,/]|and\b|or\b|e\b|ou\b)\s*)*"
_ABSENCE = re.compile(
    r"(?:\b(?:there is|has|have|and|with) no|\*\*no|(?:^|[(])no|"
    r"\bremoved|\bnever create|\bnão existe|\bnão há|\bsem)"
    r"(?:\*{2})?\s+" + _LIST + r"$", re.I
)
_ABSENT_AFTER = re.compile(
    r"^\s+(?:does not exist|is absent|has been removed|was removed|não existe|foi removid[ao])\b", re.I
)
_LABEL = re.compile(
    r"\b(?:labels?|placeholders?|column chooser|display names?|rótulos?|texto do botão)\b"
    r"(?:\s+(?:is|are|é))?(?:\s+(?:generic|genérico))?\s*[:=(]?\s*" + _LIST + r"$", re.I
)
_LITERAL = re.compile(
    r"\b(?:literal value|default (?:value|name)|defaults)\s*[:=(]\s*$"
    r"|\b(?:kind|mode)\s*\|\s*$", re.I
)
_CONFIG = re.compile(r"\b(?:config(?:uration)? (?:key|option)|setting|directive)\s*$", re.I)
_SYSTEMD = re.compile(r"systemd|\bunit\b|=|\.service\b", re.I)
_SENTENCE = re.compile(r"[.!?]\s+")
_PROTOCOL = re.compile(r"header|X-Forwarded|trusted_domains|system-mail|HTTP", re.I)


def mention_category(name: str, before: str, after: str) -> str:
    if _ABSENCE.search(before) or _ABSENT_AFTER.search(after):
        return "absence"
    if _LABEL.search(before):
        return "label"
    if _LITERAL.search(before):
        return "literal"
    nearby = _SENTENCE.split(before)[-1] + " " + _SENTENCE.split(after, maxsplit=1)[0]
    if _CONFIG.search(before) or (name in _DIRECTIVES and _SYSTEMD.search(nearby)):
        return "configuration"
    if name in _HEADERS and _PROTOCOL.search(nearby):
        return "header"
    if _DESIGN_CONTEXT.search(before) and _UI_TERMS.search(nearby):
        return "design_reference"
    return "reference"


def context_only(doc: dict, name: str, origin: str) -> str | None:
    """A single ordinary mention or explicit anchor keeps normal resolution eligible."""
    if origin != "inferred":
        return None
    mentions = doc.get("symbol_mentions", {}).get(name, [])
    categories = {m["category"] for m in mentions}
    if not categories or "reference" in categories:
        return None
    return next(iter(categories)) if len(categories) == 1 else "mixed"


def context_issue(category: str, paths: list[str]) -> dict:
    issue = {"reason": "context_only", "context": category}
    if paths:
        issue["candidates"] = sorted(set(paths))
        if category == "absence":
            issue["possible_contradiction"] = True
    return issue
