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
            "Subject", "Location", "Via", "Connection", "Date", "Server", "Pragma", "References"}
_DESIGN_CONTEXT = re.compile(
    r"\b(?:matches|mirrors|modeled after|modelled after|based on|visual reference:?|espelho de|inspirado em)\s+"
    r"(?:[\w.-]+\s+){0,3}$", re.I
)
_UI_TERMS = re.compile(r"\b(?:toolbar|layout|grid|buttons?|sidebar|styling|estilos?|css|visual|design|UI)\b", re.I)


# Match the introducer immediately before a name or a short list of names.
# Do not carry a label or a negation over arbitrary prose in the same sentence.
_LIST = r"(?:`[\w.]+`\s*(?:[,/]|and\b|or\b|e\b|ou\b)\s*)*"
_ABSENCE = re.compile(
    r"(?:\b(?:there is|has|have|and|with) no|\*\*no|(?:^|[(])no|"
    r"\bremoved|\bnever create|\bnão (?:existe|há|reintroduzir)|\bsem|"
    r"\bdo not (?:restore|reintroduce)(?:\s+(?:[\w-]+\s+){1,5}/)?)"
    r"(?:\*{2})?\s+" + _LIST + r"$", re.I
)
_ABSENT_AFTER = re.compile(
    r"^\s+(?:(?:does not exist|is absent|has been removed|(?:was|is|are|were) removed|"
    r"não existe|foi removid[ao]|apagad[ao])\b|\((?:removed|removid[ao])\))", re.I
)
# A request can lack a value even though the type is present in the repository.
# Require a fallback in this clause, with no intervening sentence or table cell.
_WITHOUT_VALUE = re.compile(r"\b(?:sem|with no)\s+$", re.I)
_FALLBACK = re.compile(
    r"^(?:\s+(?:d[eo] (?:utilizador|usuário|sessão|requisição)|"
    r"(?:in|on|for) (?:the |a )?(?:request|session|user)))?"
    r"(?:\s*,\s*(?:[`\w-]+\s+){0,5}|\s+)"
    r"(?:cai (?:no|na|em)|recorre (?:ao|à|a)|usa (?:o |a )?(?:valor )?padrão|"
    r"falls? back to|defaults? to|uses? (?:the |a )?default)\b", re.I
)
_REMOVED_CELL = re.compile(r"^\s*\|\s*(?:removid[ao]|removed)\s*(?:[|—–-]|$)", re.I)
# Only adjacent inline names can share a trailing predicate across a soft wrap.
_REMOVED_LIST = re.compile(
    r"(?:[ \t]*/[ \t]*(?:\r?\n[ \t]*)?`[\w.]+`){1,6}[ \t]+(?:are|were) removed\b", re.I
)
_LABEL = re.compile(
    r"\b(?:labels?|placeholders?|column chooser|display names?|rótulos?|texto do botão)\b"
    r"(?:\s+(?:is|are|é))?(?:\s+(?:generic|genérico))?\s*[:=(]?\s*" + _LIST + r"$", re.I
)
_LITERAL = re.compile(
    r"\b(?:literal value|default (?:value|name)|defaults)\s*[:=(]\s*$"
    r"|\b(?:kind|mode)\s*\|\s*$", re.I
)
_STATUS = re.compile(r"`(?:\w+\.)*status`(?: [A-Z]{2,4})?\s*(?P<op>==?|!=|≠|\|)\s*$")
_ENVIRONMENT = re.compile(r"\b(?:workstation|ambiente|environment)\s*\($", re.I)
_SENTINEL = re.compile(r"\b(?:sentinel|sentinela)\s+$", re.I)
_DISCARDED = re.compile(r"^[\s:(-]*(?:ignorada?|removid[ao]|ignored|removed)\b", re.I)
_CONFIG = re.compile(r"\b(?:config(?:uration)? (?:key|option)|setting|directive)\s*$", re.I)
_SYSTEMD = re.compile(r"systemd|\bunit\b|=|\.service\b", re.I)
_SENTENCE = re.compile(r"[.!?]\s+")
_PROTOCOL = re.compile(r"header|X-Forwarded|trusted_domains|system-mail|HTTP", re.I)
_ROUTING_LEFT = re.compile(r"`(?:Host|Origin|Referer)`\s*(?:/|→|->)\s*$")
_ROUTING_RIGHT = re.compile(r"^\s*(?:/|→|->)\s*`(?:Host|Origin|Referer)`")
_ROUTING_CONTEXT = re.compile(r"\b(?:proxy|spa|uri|hostname|host)\b", re.I)
_ORIGIN_ALLOWLIST = re.compile(r"`(?:[\w-]+[_-])?allowed[_-]origins`", re.I)
_HOST_ROUTE = re.compile(
    r"\b(?:GET|POST|PUT|PATCH|DELETE|HEAD)[ \t]+/[^\n]{0,100}\b(?:by|por)[ \t]+`Host`"
)

# Match the list, not every occurrence of an option's name in the document.
_OPTION = re.compile(r"`([\w-]+)`")
_OPTIONS = re.compile(
    r"\b(?:drop[ -]?down(?:[ \t]+options?)?(?:\*\*)?:?|"
    r"(?:column filter|filtro da coluna(?:[ \t]+[\w-]+)?)(?:\*\*)?:)(?:\*\*)?[ \t]+"
    rf"(?P<choices>{_OPTION.pattern}(?:[ \t]*/[ \t]*{_OPTION.pattern})+)", re.I
)
_SYMPTOM_TABLE = re.compile(
    r"^[ \t]*\|[ \t]*(?:symptom|sintoma)[ \t]*\|[^\n]*\n"
    r"[ \t]*\|[ \t]*:?-{3,}:?[ \t]*\|[^\n]*\n", re.M | re.I
)
_TABLE_ROW = re.compile(r"[ \t]*\|[^\n]*(?:\n|\Z)")
_SOCKET_VALUE = re.compile(
    r"[ \t]*\|[ \t]*(?:WS|WebSocket)[ \t]+(?P<value>`[A-Z][a-z]+`)"
    r"[ \t]+(?:em|at|on)[ \t]+`/[^\s`|]*`[ \t]*\|"
)


def display_mentions(text: str) -> dict[int, str]:
    """Map opening backticks to display cues without changing source coordinates."""
    found = {}
    for match in _OPTIONS.finditer(text):
        options = list(_OPTION.finditer(text, *match.span("choices")))
        # A list of PascalCase implementations is still eligible for linking.
        if all(o[1].isalpha() and o[1].istitle() for o in options):
            found.update((o.start(), "label") for o in options)
    # A socket name in an implementation table can be a real handler.
    for header in _SYMPTOM_TABLE.finditer(text):
        start = header.end()
        while row := _TABLE_ROW.match(text, start):
            if match := _SOCKET_VALUE.match(text, start, row.end()):
                found[match.start("value")] = "literal"
            start = row.end()
    return found


def has_host_route(text: str) -> bool:
    """Require a documented HTTP route before interpreting shorthand like 'by Host'."""
    return "`Host`" in text and bool(_HOST_ROUTE.search(text))


def _header(name: str, left: str, right: str, before: str, host_route: bool) -> bool:
    nearby = left + " " + right
    if name in {"Pragma", "References"}:
        if re.search(r"\bheaders?\b", nearby, re.I):
            return True
        return name == "References" and bool(re.search(r"`In-Reply-To`\s*/\s*$", left, re.I))
    if _PROTOCOL.search(nearby):
        return True
    if name == "From":
        return bool(re.match(r"\s*/\s*`De`\s+com e-?mail\b", right, re.I))
    if name not in {"Origin", "Host", "Referer"}:
        return False
    # Require the current occurrence to belong to the pair. A component
    # elsewhere in the same sentence can share a header's name.
    if _ROUTING_LEFT.search(left) or _ROUTING_RIGHT.match(right):
        if _ROUTING_CONTEXT.search(re.sub(r"`[^`]*`", "", nearby)):
            return True
    if name == "Host":
        if host_route and re.search(r"\b(?:runtime|branding|resolve|routing)\s+(?:by|por)\s+$", left, re.I):
            return True
        return bool(re.search(r"\bhostname\b", nearby, re.I)
                    and re.match(r"\s*(?:required\b|must (?:equal|match)\b)", right, re.I))
    if name == "Origin":
        # A table cell may repeat the missing-header case after a full stop.
        return bool(_ORIGIN_ALLOWLIST.search(nearby) or
                    (re.search(r"\bmissing\s+$", left, re.I) and _ORIGIN_ALLOWLIST.search(before)))
    return False


def mention_category(name: str, before: str, after: str, *, host_route: bool = False) -> str:
    # Keep the emphasis signal in **no** before normalizing Markdown for other cues.
    emphasized_absence = "**" in before and _ABSENCE.search(before)
    before = before.replace("**", "")
    after = after.replace("**", "")
    if _REMOVED_LIST.match(after):
        return "absence"
    after = after.partition("\n")[0][:90]
    if _SENTINEL.search(before) and _DISCARDED.match(after):
        return "literal"
    if re.search(r"\bnão (?:entra|inclui)\s+$", before, re.I) and re.match(
            r"\s*\(campo inexistente na UI\b", after, re.I):
        return "absence"
    if _ABSENT_AFTER.search(after) or (before.lstrip().startswith("|") and _REMOVED_CELL.match(after)):
        return "absence"
    if emphasized_absence or _ABSENCE.search(before):
        if _WITHOUT_VALUE.search(before) and _FALLBACK.match(after):
            return "reference"
        return "absence"
    if _LABEL.search(before):
        return "label"
    if _LITERAL.search(before):
        return "literal"
    if name.isalpha() and name.istitle() and (status := _STATUS.search(before)):
        if status["op"] != "|" or re.match(r"\s*\(case-insensitive\)", after, re.I):
            return "literal"
    if _ENVIRONMENT.search(before) and re.search(r"`[^`]*/" + re.escape(name) + r"/", after):
        return "literal"
    left = _SENTENCE.split(before)[-1]
    right = _SENTENCE.split(after, maxsplit=1)[0]
    nearby = left + " " + right
    if _CONFIG.search(before) or (name in _DIRECTIVES and _SYSTEMD.search(nearby)):
        return "configuration"
    if name in _HEADERS or name == "HttpOnly":
        # Header and cookie cues belong to their own cell.
        left, right = left.rpartition("|")[2], right.partition("|")[0]
        if name == "HttpOnly":
            if re.search(r"\bcookie\b", left + " " + right, re.I):
                return "configuration"
        elif _header(name, left, right, before.rpartition("|")[2], host_route):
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
