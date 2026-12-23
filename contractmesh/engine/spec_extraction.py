"""Line-addressable evidence from proposed Markdown. Never dereference a mention."""
from __future__ import annotations

import re


_FENCE = re.compile(r"^\s*(~{3,}|`{3,})")
_HEADING = re.compile(r"^(#{1,6})\s+(.+)")
_ITEM = re.compile(r"^(?:[-+*]|\d+[.)])\s+")
_IDENTIFIED = re.compile(r"^((?:FR|NFR|REQ|SC|AC)-\d+[a-z]?)\b\s*[:.-]?\s*(.*)", re.I)
_REQUIREMENT = re.compile(r"^(?:requirement|requisito)\s+(\d+)\b", re.I)
_ACCEPTANCE = re.compile(r"^(?:acceptance (?:criteria|scenarios)|crit[eé]rios de aceita[çc][ãa]o)\s*:?$", re.I)
_DELTA = re.compile(r"^(ADDED|MODIFIED|REMOVED|RENAMED) Requirements$", re.I)
_BUG = re.compile(r"^(\d+\.\d+)\b\s*(.+)")
_REF = re.compile(
    r"`(?P<code>[^`\n]+)`|\]\((?P<link>[^)\n]+)\)"
    r"|(?<![\w./:-])(?P<id>[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d+)(?![\w/-]|\.\w)"
    r"|(?<![\w./:-])(?P<path>(?:\./)?(?:[.\w-]+/)+[\w.-]+\.[a-zA-Z0-9]+)(?![\w/])"
    r"|(?<![\w./:-])(?P<member>[A-Z]\w*\.[a-zA-Z_]\w*)\b"
)
_FILE = re.compile(r"^(?:[\w.-]+/)*[\w.-]+\.(?:md|java|kt|py|go|rs|[cm]?[jt]sx?|vue|php|sql|json|ya?ml|toml|cs|rb)$", re.I)
_ID = re.compile(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d+")
_SYMBOL = re.compile(r"[a-zA-Z_]\w*(?:(?:\.|::)[a-zA-Z_]\w*)*")


def visible_lines(text: str):
    """Skip examples and metadata while keeping original, one-based source lines."""
    front = False
    fence = ""
    comment = False
    for number, raw in enumerate(text.splitlines(), 1):
        if number == 1 and raw.lstrip("\ufeff").strip() == "---":
            front = True
            continue
        if front:
            front = raw.strip() != "---"
            continue
        if fence:
            marker = raw.strip()
            if marker.startswith(fence) and not marker.strip(fence[0]):
                fence = ""
            continue
        if not comment and (opening := _FENCE.match(raw)):
            fence = opening[1]
            continue
        line = ""
        while raw:
            if comment:
                _, end, raw = raw.partition("-->")
                comment = not end
            else:
                before, start, raw = raw.partition("<!--")
                line += before
                comment = bool(start)
        if line.strip():
            yield number, line.strip()


def _references(line: str):
    seen = set()
    for match in _REF.finditer(line):
        value = match[0] if match.lastgroup not in ("link", "code") else match[match.lastgroup]
        value = value.strip()
        call = value.endswith("()")
        value = value.removesuffix("()")
        path = value.replace("\\", "/").split("#", 1)[0].removeprefix("./")
        path = re.sub(r":\d+(?::\d+)?$", "", path)
        if _FILE.fullmatch(path) and ".." not in path.split("/"):
            kind, value = "path", path
        elif match.lastgroup == "link":
            continue
        elif _ID.fullmatch(value):
            if value.startswith(("FR-", "NFR-", "REQ-", "SC-", "AC-")):
                kind = "requirement_id"
            elif value.startswith("ADR-"):
                kind = "adr_id"
            elif "-KG-" in value or "-GAP-" in value:
                kind = "gap_id"
            else:
                kind = "contract_id" if "-CONTRACT-" in value else "document_id"
        elif _SYMBOL.fullmatch(value):
            if call or "::" in value or (value[0].isupper() and ("." in value or re.search(r"[a-z][A-Z]", value))):
                kind = "symbol"
            elif value[0].isupper() and not value.isupper():
                # A standalone word may also name a UI label or a state.
                kind = "identifier"
            else:
                continue
        else:
            continue
        if (kind, value) not in seen:
            seen.add((kind, value))
            yield kind, value


def extract(info: dict, text: str) -> dict:
    """Preserve feature scope, stated requirements and criteria, without inferring compliance."""
    requirements, criteria, references = [], [], []
    artifact = info["artifact"]
    section = ""
    operation = ""
    rename = None
    requirement = None
    scenario = None
    acceptance = False
    for number, raw in visible_lines(text):
        heading = _HEADING.match(raw)
        body = heading[2] if heading else _ITEM.sub("", raw)
        body = body.replace("**", "").strip()
        entry = {"line": number, "text": body}
        defined = None
        if heading:
            acceptance = False
            scenario = None
            rename = None
            if len(heading[1]) <= 3:
                requirement = None
                section = body

        if artifact == "delta":
            if heading and len(heading[1]) == 2:
                delta = _DELTA.fullmatch(body)
                operation = delta[1].lower() if delta else ""
            elif operation and heading and body.lower().startswith("requirement:"):
                requirement = body.split(":", 1)[1].strip()
                requirements.append({**entry, "id": requirement, "operation": operation})
            elif operation and requirement and heading and body.lower().startswith("scenario:"):
                scenario = {**entry, "requirement": requirement, "steps": []}
                criteria.append(scenario)
            elif scenario and re.match(r"^(?:GIVEN|WHEN|THEN|AND|BUT)\b", body, re.I):
                scenario["steps"].append(entry)
            elif requirement and not heading and not scenario and re.search(r"\b(?:SHALL|MUST)\b", body):
                requirements[-1].setdefault("statements", []).append(entry)
            elif operation == "renamed" and body.upper().startswith("FROM:"):
                rename = {**entry, "operation": operation}
                requirements.append(rename)
            elif rename and body.upper().startswith("TO:"):
                rename["to"] = entry
                rename = None
        elif artifact in ("spec", "requirements", "bugfix"):
            if marker := _IDENTIFIED.match(body):
                defined = marker[1]
                target = criteria if defined.upper().startswith(("SC-", "AC-")) else requirements
                target.append({**entry, "id": defined, "text": marker[2]})
            elif artifact == "bugfix" and (bug := _BUG.match(body)):
                requirements.append({**entry, "id": bug[1], "text": bug[2], "section": section})
            elif _ACCEPTANCE.match(body):
                acceptance = True
            elif heading and (req := _REQUIREMENT.match(body)):
                requirement = req[1]
                requirements.append({**entry, "id": requirement})
            elif acceptance and _ITEM.match(raw):
                criteria.append({**entry, **({"requirement": requirement} if requirement else {"section": section})})

        for kind, value in _references(raw):
            if value != defined:
                references.append({"line": number, "kind": kind, "value": value})
    return {**info, "requirements": requirements, "acceptance_criteria": criteria, "references": references}


def proposed_statements(data: dict):
    """Keep scenario inputs as context. Only an intended outcome can make a claim."""
    active = {}
    for req in data["requirements"]:
        if data["artifact"] == "delta":
            if req.get("id"):
                active[req["id"]] = req.get("operation") in {"added", "modified"}
            if req.get("operation") in {"added", "modified"}:
                for statement in req.get("statements", []):
                    yield statement, req["id"], []
        elif data["artifact"] != "bugfix" or re.search(
            r"\b(expected|desired|correct|esperado|desejado)\b", req.get("section", ""), re.I
        ):
            yield req, req.get("id"), []
    for criterion in data["acceptance_criteria"]:
        if data["artifact"] == "delta":
            if active.get(criterion.get("requirement")):
                context = []
                for step in criterion.get("steps", []):
                    if re.match(r"^then\b", step["text"], re.I):
                        yield step, criterion["requirement"], list(context)
                    else:
                        context.append(step)
        else:
            yield criterion, criterion.get("requirement") or criterion.get("id"), []
