"""Document-local cues for inferred mentions, evaluated before any cross-link."""
from __future__ import annotations

import re
from pathlib import PurePosixPath

from .symbol_resolution import Candidate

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
_SEPARATOR = r"\s*(?:[,/]|and\b|or\b|e\b|ou\b)\s*"
_LIST = rf"(?:`[\w.]+`{_SEPARATOR})*"
_ABSENCE = re.compile(
    r"(?:\b(?:there is|has|have|and|with) no|\*\*no|(?:^|[(])no|"
    r"\bnever create|\bnão (?:existe|há|reintroduzir)|\bsem|"
    r"\bdo not (?:restore|reintroduce)(?:\s+(?:[\w-]+\s+){1,5}/)?)"
    r"(?:\*{2})?\s+" + _LIST + r"$", re.I
)
_REMOVAL_MARKER = re.compile(
    r"^\s+(?:(?:(?:are|were) removed|apagad[ao])\b|\((?:removed|removid[ao])\))", re.I
)

# A negative statement must be about the declaration itself. Use both sides
# of the mention, bounded by the current clause, to distinguish e.g. deleting
# a class from deleting a registry entry for it.
MENTION_PREFIX_LIMIT = 120
MENTION_SUFFIX_LIMIT = 256
_CLAUSE = re.compile(r"[|;,]|[.!:](?=\s|$)")
_CODE_EN = r"(?:repository|repo|codebase|project|source tree|source code|code|package|module)"
_CODE_PT = r"(?:repositório|projeto|código(?:-fonte)?|base de código|sistema|pacote|módulo)"
_DECL_EN = r"(?:definition|declaration|implementation) (?:of|for)"
_DECL_PT = r"(?:definição|declaração|implementação) (?:de|da|do)"
_KIND_EN = r"(?:class|interface|type|function|struct)"
_KIND_PT = r"(?:classe|interface|tipo|função|struct)"
_SUBJECT_KIND = re.compile(rf"\b({_KIND_EN}|{_KIND_PT})(?: called| named)?$", re.I)
_KIND_NAMES = {"classe": "class", "tipo": "type", "função": "function"}
_LOCAL_SCOPE = re.compile(r"\b(?:package|module|pacote|módulo)\b", re.I)
_MISSING_BEFORE = re.compile(
    rf"(?:(?:there is |there's )?no (?:{_DECL_EN}|{_KIND_EN}(?: called| named)?)|"
    rf"não (?:há|existe)(?: mais)? (?:uma? |[ao] )?(?:{_DECL_PT}|{_KIND_PT})|"
    rf"(?:(?:the|this|our) )?{_CODE_EN} (?:(?:does not|doesn't) (?:declare|define|implement)|"
    r"no longer (?:declares|defines|implements))|"
    rf"(?:(?:o|este|esse|nosso) )?{_CODE_PT} (?:não (?:declara|define|implementa)(?: mais)?|"
    rf"(?:já não contém|não contém mais) [ao] {_KIND_PT}))", re.I
)
_DECL_SUBJECT = re.compile(
    rf"(?:(?:the )?(?:{_KIND_EN}|service|component|{_DECL_EN})|"
    rf"(?:[ao] )?(?:{_KIND_PT}|serviço|componente|{_DECL_PT}))", re.I
)
_STILL_ABSENT = (
    r"(?:is (?:still|now) (?:missing|absent)|remains (?:missing|absent))(?: today)?|is missing today|"
    r"(?:ainda não existe|(?:continua|permanece|segue|ainda está) ausente)(?: hoje)?"
)
_MISSING_AFTER = re.compile(
    r"(?:no longer exists|does not exist(?: anymore)?|is absent|(?:has (?:already )?been|was|is) (?:deleted|removed)|"
    rf"{_STILL_ABSENT}|(?P<scoped>is missing|is no longer defined|está ausente|não está mais definid[ao])|"
    r"não existe(?: mais)?|(?:já )?deixou de existir|(?:já )?foi (?:removid|excluíd|apagad)[ao])\b", re.I
)
_REMOVAL_BEFORE = re.compile(r"\b(?:removed|deleted)\s+(?P<others>" + _LIST + r")$", re.I)
_LIST_TAIL = re.compile(rf"(?:{_SEPARATOR}`[\w.]+`)+", re.I)
_NON_ASSERTION = re.compile(r"\b(?:if|whether|unless|when|se|caso|quando)\b", re.I)
_NEGATION = re.compile(r"\b(?:not|never)\b|n['’]t\b", re.I)
_VERSION = re.compile(r"(?:in|since|em|desde) (?:version |versão |v)?\d+(?:\.\d+)*\b", re.I)
_SOURCE_SCOPE = re.compile(
    rf"(?:(?:in|from) (?:(?:the|this|our) )?{_CODE_EN}|"
    rf"(?:n[oa]|d[oa]|nest[ae]|dest[ae]|ness[ae]|dess[ae]) {_CODE_PT})", re.I
)

_DECLARATION = re.compile(rf"(?:{_DECL_EN}|{_DECL_PT})$", re.I)
_QUALIFIED = re.compile(
    r",\s*(?:if|when|unless|except|excepting|depending|se|quando|caso|exceto|salvo|dependendo|a menos que)\b", re.I
)
_NAMED_PACKAGE = re.compile(
    r"(?:(?:in|from) (?:the )?package|(?:no|do) pacote) (?P<quote>`?)(?P<name>[^\W\d]\w*)(?P=quote)", re.I
)

# Accept literal relative paths only. Never expand globs, traverse ".." or
# consult the filesystem for a location supplied by a document.
_PATH_SCOPE = re.compile(
    r"(?:(?:exists|existe) )?(?P<prep>in|from|under|em|sob|no|na|do|da) "
    r"(?:(?:the )?(?P<label>file|directory|arquivo|diretório|pasta) )?"
    r"(?P<quote>`?)(?P<path>(?:\./)?[\w@-][\w@.-]*(?:/[\w@-][\w@.-]*)*/?)(?P=quote)", re.I
)
_CONTRAST = re.compile(r",\s*(?:but|however|mas|porém)\b", re.I)
_SOURCE_SUFFIXES = {".go", ".java", ".php", ".py", ".ts", ".tsx", ".vue"}


def _source_file(path: str) -> bool:
    return not path.endswith("/") and PurePosixPath(path).suffix.lower() in _SOURCE_SUFFIXES


def _source_path(scope: str) -> str | None:
    match = _PATH_SCOPE.fullmatch(scope)
    if not match:
        return None
    path = match["path"]
    # A noun such as "session" or "registry" by itself is not a path.
    label = (match["label"] or "").lower()
    file = _source_file(path)
    if label and (label in {"file", "arquivo"}) != file:
        return None
    if file or "/" in path or label or match["prep"].lower() in {"under", "sob"}:
        return path
    return None


# A request can lack a value even though the type is present in the repository.
_RUNTIME_OWNER = re.compile(r"\b(?:request|session|registry) (?:has|with) no\s+$", re.I)
_RUNTIME_SCOPE = re.compile(
    r"^\s+(?:(?:is (?:attached|bound|assigned) to|on|in|for) "
    r"(?:(?:the|this|a) )?(?:optional )?(?:request|session|registry)|"
    r"(?:na|da|nesta|desta|nessa|dessa) (?:requisição|sessão))\b", re.I
)
# Without an explicit runtime scope, require a fallback in the same clause.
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


def _left_clause(before: str) -> str:
    return " ".join(_CLAUSE.split(before)[-1].lstrip(" \t#>*-").split())


def _subject_kind(subject: str) -> str | None:
    if match := _SUBJECT_KIND.search(subject):
        word = match[1].lower()
        return _KIND_NAMES.get(word, word)
    return None


def _declaration_absence(before: str, after: str, details: dict | None) -> bool:
    """Bind a completed removal or a missing definition to this particular mention."""
    # Keep the verb's negation across the commas of an inline list.
    removal = _REMOVAL_BEFORE.search(before)
    if removal:
        before = before[:removal.start()]
        if tail := _LIST_TAIL.match(after):
            after = after[tail.end():]
    left = _left_clause(before)
    right = " ".join(_CLAUSE.split(after, maxsplit=1)[0].split())
    scoped = False
    if removal:
        if _NEGATION.search(left) or _NON_ASSERTION.search(left):
            return False
    elif predicate := _MISSING_AFTER.match(right):
        if left and not (_DECL_SUBJECT.fullmatch(left) or _VERSION.fullmatch(left)):
            return False
        scoped = bool(predicate["scoped"])
        right = right[predicate.end():].strip()
    elif not _MISSING_BEFORE.fullmatch(left):
        return False
    # A session, registry or request can lose an instance while the type survives.
    path = _source_path(right) if right else None
    package = _NAMED_PACKAGE.fullmatch(right)
    source = _SOURCE_SCOPE.fullmatch(right)
    # "Missing" alone may describe a runtime value. Require the declaration
    # as the grammatical subject and an explicit code location.
    if scoped or package:
        if not (path or package or source) or not (_subject_kind(left) or _DECLARATION.search(left)):
            return False
        # The subject may follow a conditional introduction separated by a comma.
        prior = re.split(r"[|;]|[.!:](?=\s|$)", before)[-1]
        if _NON_ASSERTION.search(prior) or _QUALIFIED.search(after):
            return False
    if right and not (path or package or source or _VERSION.fullmatch(right)):
        return False
    local = (not path and _LOCAL_SCOPE.search(right)) or (not removal and _LOCAL_SCOPE.search(left))
    # A qualification after a comma may reverse a scoped removal claim.
    if (local or path) and _CONTRAST.search(after):
        return False
    if details is not None:
        if not removal and (kind := _subject_kind(left)):
            details["declaration_kind"] = kind
        if local:
            details["local_scope"] = True
        if package:
            details["go_package"] = package["name"]
        if path:
            details["source_path"] = path
    return True


# Only a completed event or an explicit statement of the current state can
# supersede a removal. A date by itself never establishes present absence.
_MONTH = re.compile(
    r" (?:in|em) (?:January|February|March|April|May|June|July|August|September|October|November|December|"
    r"janeiro|fevereiro|março|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro)"
    r"(?: (?:de )?\d{4})?$", re.I
)
_PRESENT = re.compile(
    r"(?:(?:was (?:later )?|has (?:since )?been |(?:then|later) )(?:restored|reintroduced|reinstated)|"
    r"foi (?:restaurad|reintroduzid|repost)[ao])"
    rf"(?: {_VERSION.pattern}| na versão \d+(?:\.\d+)*)?|"
    r"(?:is (?:still |now )?(?:present|defined)|(?:still |now )?exists)(?: today| again)?|"
    r"(?:ainda |já )?(?:existe|está (?:presente|definid[ao]))(?: hoje| novamente)?|voltou a existir", re.I
)
_CLAIM = re.compile(r"(?:the )?(?:claim|statement|assertion) that|(?:a )?(?:afirmação|alegação) de que", re.I)
_RETRACTED = re.compile(
    r"(?:survived|(?:still )?exists|is still defined|was (?:removed|deleted)) "
    r"(?:was|is) (?:incorrect|wrong|false)|"
    r"(?:sobreviveu|(?:ainda )?existe|foi (?:removid|excluíd)[ao]) "
    r"(?:era|estava|é) (?:incorreta|errada|falsa)", re.I
)
_TRANSITION = re.compile(r"(?P<stop>[.;])\s+|,?\s+(?:but|and|yet|mas|porém|e)\s+|,\s+(?=then )", re.I)
_RESUMPTION = re.compile(rf"(?:(?P<kind>the {_KIND_EN}|[ao] {_KIND_PT})|it|ele|ela) ", re.I)
_END_OF_FACT = re.compile(r"[.!](?=\s|$)|\n")


def _declaration_update(name: str, before: str, after: str, details: dict | None) -> str | None:
    """Resolve a single adjacent update about the same named declaration."""
    transition = _TRANSITION.search(after)
    if not transition:
        return None
    first = " ".join(after[:transition.start()].split())
    wrapped = after[:transition.end()].count("\n")
    # Do not borrow an update across a paragraph or an intervening clause.
    if wrapped > 1 or _CLAUSE.search(first):
        return None
    prior = {}
    if _CLAIM.fullmatch(_left_clause(before)):
        # A retraction alone does not assert the opposite. Require a conclusion.
        if not transition["stop"] or not _RETRACTED.fullmatch(first):
            return None
    else:
        active = _REMOVAL_BEFORE.search(before)
        if not _MISSING_AFTER.match(first) and not (active and not active["others"]):
            return None
        if not _declaration_absence(before, _MONTH.sub("", first), prior):
            return None

    follow = after[transition.end():]
    end = _END_OF_FACT.search(follow)
    if not end and len(after) >= MENTION_SUFFIX_LIMIT:
        return None
    fact = " ".join((follow[:end.start()] if end else follow).split())
    if _CLAUSE.search(fact):
        return None
    # Do not infer a final state from a chain of multiple reversals.
    if end:
        rest = follow[end.end():].lstrip(" \t")
        if more := _RESUMPTION.match(rest):
            if _MISSING_AFTER.match(rest[more.end():]) or _PRESENT.match(rest[more.end():]):
                return None

    subject = ""
    if resume := _RESUMPTION.match(fact):
        subject = resume["kind"] or ""
        fact = fact[resume.end():]
    # A repeated identifier must match exactly, including case.
    named = fact.startswith((f"`{name}` ", f"{name} "))
    if named:
        fact = fact.partition(" ")[2]
    if transition["stop"] and not (resume or named):
        return None
    if kind := _subject_kind(subject):
        if prior.get("declaration_kind", kind) != kind:
            return None
    if _PRESENT.fullmatch(_MONTH.sub("", fact)):
        if details is not None:
            for key in ("source_path", "go_package"):
                if key in prior:
                    details[key] = prior[key]
        return "reference"

    current = {}
    if not _declaration_absence(subject, fact, current):
        return None
    if details is not None:
        details.update(prior)
        details.update(current)
        if wrapped:
            details["continued"] = True
    return "absence"


# Compound claims must account for both sides of the mention. Keep commas,
# qualifiers and intervening subjects that a simple clause split would lose.
_EXCEPT_FILE = re.compile(
    r"(?:outside|except for|exceto|fora de) (?P<quote>`?)(?P<file>[\w-][\w.-]*\.go)(?P=quote), "
    r"(?:no file in this package (?:declares|defines)|nenhum arquivo neste pacote (?:declara|define))", re.I
)
_OTHER_NAME = r"(?-i:`[A-Z]\w*`|[A-Z]\w*)"
_JOINT_DENIAL = (
    ("neither", "nor", r"(?:is|are) (?:defined|declared)"),
    ("nem", "nem", r"(?:está|estão) (?:definid|declarad)[ao]s?"),
)
_DENIAL = re.compile(rf"(?:it is false that|é falso que)(?: (?P<subject>{_DECL_SUBJECT.pattern}))?", re.I)
_EXISTENCE = re.compile(
    rf"(?:(?:still )?exists|is (?:still )?(?:defined|declared)|(?:ainda )?exist[ae]) {_SOURCE_SCOPE.pattern}", re.I
)
_REPORT = re.compile(
    r"(?:(?:the )?(?:issue|ticket|report) (?:said|stated|reported)|"
    r'(?:o )?(?:chamado|relatório) (?:disse|afirmou)) (?P<open>[«“"])', re.I
)
_CLOSE_QUOTE = {"«": "»", "“": "”", '"': '"'}
_VERDICT = re.compile(
    r'(?P<claim>.+?)(?P<close>[»”"])\. (?:verification: correct, it |verificação: corret[ao], (?:ele|ela) )'
    rf"(?:is absent|está ausente|{_STILL_ABSENT})", re.I
)
_RETURNED = re.compile(r"(?:was (?:restored|reintroduced)|returned|voltou|foi (?:restaurad|reintroduzid)[ao])", re.I)
_REMOVED = re.compile(
    r"(?:was (?:removed|deleted)(?: again)?|foi (?:removid|excluíd)[ao](?: de novo| novamente)?)", re.I
)


def _joint_denial(left: str, right: str) -> bool:
    # Either side can be the indexed name. The other must be a single
    # identifier, never a member expression or another assertion.
    for first, join, predicate in _JOINT_DENIAL:
        if not left.lower().startswith(first):
            continue
        if left.lower() == first:
            predicate = rf"{join} {_OTHER_NAME} {predicate}"
        elif not re.fullmatch(rf"{first} {_OTHER_NAME} {join}", left, re.I):
            continue
        if re.fullmatch(rf"{predicate} {_SOURCE_SCOPE.pattern}", right, re.I):
            return True
    return False


def _timeline(right: str) -> str | None:
    events = re.split(r",? (?:but|mas|porém|and|e) ", right, flags=re.I)
    if len(events) != 3:
        return None
    first, second, current = events
    first, second = _MONTH.sub("", first), _MONTH.sub("", second)
    if _RETURNED.fullmatch(first) and _REMOVED.fullmatch(second) and re.fullmatch(_STILL_ABSENT, current, re.I):
        return "absence"
    if _REMOVED.fullmatch(first) and _RETURNED.fullmatch(second) and re.fullmatch(
            r"remains present|is still present|(?:continua|permanece|segue) presente", current, re.I):
        return "reference"
    return None


# Only a short, neutral comparison may introduce an ordinal. The other
# subject occupies its position even if it is plain prose with no code link.
_REVIEW = re.compile(
    r"(?:(?P<pt>revisei|revisamos|analisei|analisamos|comparei|comparamos|examinei|examinamos)|"
    r"(?:i|we) (?:reviewed|examined|compared|checked)) ", re.I
)
_ORDINAL_PT = re.compile(
    rf"(?P<article>[ao]) (?P<rank>primeir|segund)(?P=article) "
    rf"(?:não existe(?: mais)?|está ausente|continua ausente) (?:no|neste|nesse) {_CODE_PT}", re.I
)
_ORDINAL_EN = re.compile(
    rf"the (?P<rank>first|second|former|latter) "
    rf"(?:does not exist in|is (?:missing|absent) (?:from|in)) (?:the|this|our) {_CODE_EN}", re.I
)
_ORDINAL_START = re.compile(r"(?:[ao] (?:primeir[ao]|segund[ao])|the (?:first|second|former|latter))\b", re.I)
_PEER_NOUN = r"(?-i:[a-zà-öø-ÿ]+(?: [a-zà-öø-ÿ]+)?)"
_PEER_PT = re.compile(rf"[ao] (?:{_KIND_PT} {_OTHER_NAME}|{_PEER_NOUN})", re.I)
_PEER_EN = re.compile(rf"the (?:{_KIND_EN} {_OTHER_NAME}|{_PEER_NOUN})", re.I)


def _ordinal_subject(review: re.Match, right: str) -> str | None:
    """Bind a scoped denial to this mention only when its position is explicit."""
    tail, stop, fact = right.partition(". ")
    pt = bool(review["pt"])
    ordinal = (_ORDINAL_PT if pt else _ORDINAL_EN).fullmatch(fact)
    if not stop or not ordinal:
        return None
    # The current name is between 'left' and 'tail'. For the second
    # subject, the period must immediately follow that name.
    left = review.string[review.end():]
    join = "e " if pt else "and "
    if ordinal["rank"].lower() in {"primeir", "first", "former"}:
        if not tail.lower().startswith(join):
            return None
        subject, peer = left, tail[len(join):]
    else:
        peer, sep, subject = left.rpartition(" " + join)
        if tail or not sep:
            return None
    if not (_PEER_PT if pt else _PEER_EN).fullmatch(peer):
        return None
    if pt:
        if not re.fullmatch(r"a (?:classe|interface|função|struct)|o tipo", subject, re.I):
            return None
        if subject[0].lower() != ordinal["article"].lower():
            return None
    elif not re.fullmatch(rf"the {_KIND_EN}", subject, re.I):
        return None
    return subject


_EXPORT_DENIAL = re.compile(r"this module (?:does not|doesn't) export", re.I)
_LEVEL_DENIAL = re.compile(r"(?:there is )?no (top-level|nested) class (?:named|called)", re.I)
_EXCLUSIVE = re.compile(rf"dos dois itens, [ao] ({_KIND_PT})", re.I)
_ONLY_PRESENT = re.compile(
    r"e [ao] ([^\W\d_]+)(?: global| local)?, (?:apenas|somente) [ao] \1 existe neste módulo", re.I
)


def _compound_claim(prefix: str, after: str, details: dict | None) -> str | None:
    """Require a complete proposition and one local declaration for each subject."""
    prior, _, before = prefix.rpartition("\n")
    sentences = _SENTENCE.split(before)
    if len(sentences) == 1:
        previous = _SENTENCE.split(prior.rpartition("\n")[2])[-1].rstrip()
        if len(before) >= MENTION_PREFIX_LIMIT or previous.endswith(","):
            return None
        if not previous.endswith((".", "!", "?")) and _NON_ASSERTION.search(previous):
            return None
    left = " ".join(sentences[-1].lstrip(" \t#*-").split())
    line, _, rest = after.partition("\n")
    report = _REPORT.fullmatch(left)
    review = _REVIEW.match(left)
    continued = bool(
        (report and re.match(r"[ \t]*(?:verification|verificação):", rest, re.I))
        or (review and line.rstrip().endswith(".") and _ORDINAL_START.match(rest.lstrip(" \t")))
    )
    if continued:
        extra, _, rest = rest.partition("\n")
        line += "\n" + extra
    # A soft wrap can hide a qualification or a later correction.
    follow = rest.partition("\n")[0].strip()
    if len(line) >= MENTION_SUFFIX_LIMIT or (follow and not line.rstrip().endswith(".")):
        return None
    if _RESUMPTION.match(follow) or re.match(r"(?:but|however|mas|porém|unless|exceto|except)\b", follow, re.I):
        return None
    right = " ".join(line.split()).removesuffix(".")
    subject = ""
    claim = {}
    if _EXPORT_DENIAL.fullmatch(left):
        form = {"by name": "named", "as its default": "default"}.get(right.lower())
        if not form or follow:
            return None
        claim["declaration_form"] = form
    elif level := _LEVEL_DENIAL.fullmatch(left):
        if right.lower() != "in this file" or follow:
            return None
        claim["declaration_form"] = level[1].lower().replace("-", "_")
        subject = "class"
    elif pair := _EXCLUSIVE.fullmatch(left):
        selected = _ONLY_PRESENT.fullmatch(right)
        if not selected or follow or selected[1].lower() == pair[1].lower():
            return None
        subject = pair[1]
        claim["ordinal"] = True
    elif not right and (exception := _EXCEPT_FILE.fullmatch(left)):
        claim["excluded_file"] = exception["file"]
    elif review:
        # Require a paragraph-final conclusion. A heading cannot introduce
        # a pair across lines, and further prose could retract the denial.
        if follow or before.lstrip().startswith("#"):
            return None
        subject = _ordinal_subject(review, right)
        if not subject:
            return None
        claim["ordinal"] = True
    elif report:
        verdict = _VERDICT.fullmatch(right)
        if not verdict or verdict["close"] != _CLOSE_QUOTE[report["open"]]:
            return None
        if not _REMOVED.fullmatch(verdict["claim"]):
            return None
    elif denial := _DENIAL.fullmatch(left):
        subject = denial["subject"] or ""
        if not _EXISTENCE.fullmatch(right):
            return None
    elif not left or _DECL_SUBJECT.fullmatch(left):
        state = _timeline(right)
        if state != "absence":
            return state
        subject = left
    elif not _joint_denial(left, right):
        return None

    if details is not None:
        details.update(claim, local_scope=True)
        if continued:
            details["continued"] = True
        if kind := _subject_kind(subject):
            details["declaration_kind"] = kind
    return "absence"


def mention_category(name: str, before: str, after: str, *, host_route: bool = False,
                     details: dict | None = None) -> str:
    prefix = before
    before = before.rpartition("\n")[2]
    # Keep the emphasis signal in **no** before normalizing Markdown for other cues.
    emphasized_absence = "**" in before and _ABSENCE.search(before)
    before = before.replace("**", "")
    after = after.replace("**", "")
    if _REMOVED_LIST.match(after):
        return "absence"
    continuation = after
    line = after.partition("\n")[0]
    after = line[:90]
    if _SENTINEL.search(before) and _DISCARDED.match(after):
        return "literal"
    if re.search(r"\bnão (?:entra|inclui)\s+$", before, re.I) and re.match(
            r"\s*\(campo inexistente na UI\b", after, re.I):
        return "absence"
    if compound := _compound_claim(prefix.replace("**", ""), continuation, details):
        return compound
    if update := _declaration_update(name, before, continuation, details):
        return update
    # Avoid accepting the first part of a longer path at the suffix window boundary.
    complete = len(line) < MENTION_SUFFIX_LIMIT or _CLAUSE.search(line) is not None
    if complete and _declaration_absence(before, line, details):
        return "absence"
    if _REMOVAL_MARKER.match(after) or (before.lstrip().startswith("|") and _REMOVED_CELL.match(after)):
        return "absence"
    if emphasized_absence or _ABSENCE.search(before):
        right = " ".join(_CLAUSE.split(line, 1)[0].split())
        if _NON_ASSERTION.search(_CLAUSE.split(before)[-1]) or right.endswith("?"):
            return "reference"
        if _RUNTIME_OWNER.search(before) or _RUNTIME_SCOPE.match(after):
            return "reference"
        if _WITHOUT_VALUE.search(before) and _FALLBACK.match(after):
            return "reference"
        # Short forms ("There is no X in ...") also need the path restriction.
        if path := _source_path(right):
            if not complete or _CONTRAST.search(line):
                return "reference"
            if details is not None:
                details["source_path"] = path
        elif re.match(r"(?:in|from|under|em|sob|no|na|do|da) .*[/\\]", right, re.I):
            # Never turn an invalid path into an unqualified absence.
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


_TYPE_KINDS = {"class", "struct", "interface", "type", "enum", "record", "trait"}


def _in_scope(candidates: list[Candidate], scope: str, repo: str, root: str) -> list[Candidate]:
    """Compare full components relative to the repository owning the document."""
    target = PurePosixPath(scope)
    is_file = _source_file(scope)
    basename = is_file and "/" not in scope
    result = []
    for candidate in candidates:
        if candidate.repo != repo:
            continue
        path = PurePosixPath(candidate.path)
        if not path.is_relative_to(root):
            continue
        relative = path.relative_to(root)
        if basename:
            match = relative.name == target.name
        elif is_file:
            match = relative == target
        else:
            match = target in relative.parents
        if match:
            result.append(candidate)
    # Short filenames cannot select between homonyms, even by declaration kind.
    if basename and len({c.path for c in result}) > 1:
        return []
    return result


def context_issue(doc: dict, name: str, category: str, matches: list[Candidate],
                  *, repo_root: str = ".") -> dict | None:
    """Check the actual declaration, never a test, alias or ServiceImpl fallback."""
    issue = {"reason": "context_only", "context": category}
    exact = [c for c in matches if c.qualified == name and c.kind != "test"]
    if category != "absence":
        if exact:
            issue["candidates"] = sorted({c.display_path for c in exact})
        return issue

    paths = set()
    lines = set()
    unverified = set()
    for mention in doc["symbol_mentions"][name]:
        # "This module" cannot choose between homonyms or borrow another repository.
        local = mention.get("local_scope")
        if local and (len(exact) != 1 or exact[0].repo != doc["repo"]):
            continue
        scope = mention.get("source_path")
        candidates = _in_scope(exact, scope, doc["repo"], repo_root) if scope else exact
        expected = mention.get("declaration_kind")
        for candidate in candidates:
            if mention.get("go_package") and candidate.go_package != mention["go_package"]:
                continue
            if excluded := mention.get("excluded_file"):
                if not candidate.go_package or PurePosixPath(candidate.path).name == excluded:
                    continue
            if form := mention.get("declaration_form"):
                forms = {"named", "default"} if form in {"named", "default"} else {"nested", "top_level"}
                if candidate.declaration_form not in forms:
                    unverified.add(mention["line"])
                    continue
                if form != candidate.declaration_form:
                    continue
            actual = candidate.declaration_kind
            if (expected or local or scope) and not actual:
                continue
            if not expected or actual == expected or (expected == "type" and actual in _TYPE_KINDS):
                paths.add(candidate.display_path)
                lines.add(mention["line"])
                if mention.get("continued"):
                    lines.add(mention["line"] + 1)
    if paths:
        issue.update(candidates=sorted(paths), possible_contradiction=True, claim_lines=sorted(lines))
    elif unverified:
        return {"reason": "unverified_claim", "claim_lines": sorted(unverified),
                "candidates": [exact[0].display_path]}
    elif all(m.get("ordinal") or m.get("declaration_form") for m in doc["symbol_mentions"][name]):
        # An indirect denial without corroborating evidence must not hide
        # ordinary links, ambiguous declarations or an unresolved name.
        return None
    elif len(exact) == 1 and exact[0].declaration_kind and exact[0].repo == doc["repo"]:
        # A declaration of another kind or in another location is compatible.
        return None
    return issue
