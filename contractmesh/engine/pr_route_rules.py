"""Reading hints for literal route annotations, never an authorization evaluator."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

_ANNOTATION = re.compile(r"^\s*@\w*Authorize\s*\(")
_AUTHORITY = re.compile(
    r"""^\s*@PreAuthorize\(\s*"hasAuthority\(\s*'(?:PERMISSION_)?([A-Z][A-Z0-9_]*):([A-Z]+)'\s*\)"\s*\)\s*$"""
)
_AREA = re.compile(r"\b(?:area|resource)\s*=\s*\w+\.([A-Z][A-Z0-9_]*)\b")
_ACTION = re.compile(r"\baction\s*=\s*\w+\.([A-Z]+)\b")
_ENDPOINT = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE)\b[\s`|]*(/[^\s`|]+)")
_PERMISSION = re.compile(r"\b(?:PERMISSION_)?([A-Z][A-Z0-9_]*):([A-Z]+)\b")
_POLICY = re.compile(r"\b(?:rbac|permission[s]?|requires?|needs?|must|allow(?:ed)?|den(?:y|ied))\b", re.I)
_INHERITS = re.compile(r"\bsame (?:auth(?:orization)?|permissions?|access) as (?:the )?(?:list|listing)\b", re.I)
_EXPORT = re.compile(r"^(?:[-*]\s+)?export\s+(?:query|request|endpoint)\s*:", re.I)
# A broader term can locate a rule for review, never establish equivalence.
_BROADER = {"EDIT": "WRITE", "UPDATE": "WRITE", "CREATE": "WRITE", "VIEW": "READ", "LIST": "READ"}


@dataclass(frozen=True)
class Authorization:
    area: str = ""
    action: str = ""


def authorization(code, raw):
    if not _ANNOTATION.match(code):
        return None
    if m := _AUTHORITY.fullmatch(raw):
        return Authorization(*m.groups())
    areas, actions = _AREA.findall(code), _ACTION.findall(code)
    if len(areas) == len(actions) == 1:
        return Authorization(areas[0], actions[0])
    return Authorization()


def _permission_strength(auth, previous, text):
    if not _POLICY.search(text):
        return 0
    best = 0
    for area, action in _PERMISSION.findall(text):
        if action not in (auth.action, _BROADER.get(auth.action)):
            continue
        if area != auth.area:
            # A suffix alone is ambiguous. Require the old literal on this exact handler.
            if not (previous == Authorization(area, action) and auth.area.endswith("_" + area)):
                continue
        best = max(best, 8 + int(area == auth.area) + int(action == auth.action))
    return best


def authorization_matches(lines, operations, rows, windows, width):
    """Require a documented endpoint before considering a more specific passage."""
    handlers = defaultdict(list)
    for i, op in operations.items():
        if op.route and op.auth and op.auth.action:
            handlers[op.route].append(i)
    if not handlers:
        return
    sections = defaultdict(set)
    routes = {}
    documented = set()
    for line in lines:
        endpoints = set(_ENDPOINT.findall(line.text))
        routes[line.number] = endpoints
        documented.update(endpoints)
        for route in endpoints:
            if route[1].endswith("/export"):
                sections[line.section].add(route)
    for route, indices in handlers.items():
        if route not in documented:
            continue
        for i in indices:
            auth = operations[i].auth
            previous = None
            if rows[i]["side"] == "head" and "_replacement" in rows[i] and len(indices) == 2:
                other = next(j for j in indices if j != i)
                if (rows[other]["side"] == "merge_base"
                        and rows[i]["_replacement"] == rows[other].get("_replacement")):
                    previous = operations[other].auth
            for line in lines:
                endpoints = routes[line.number]
                if endpoints and endpoints != {route}:
                    continue
                # A separate export paragraph must have a unique referent in its section.
                explicit = endpoints == {route}
                export = (auth.action == "EXPORT" and not endpoints and _EXPORT.match(line.text)
                          and sections[line.section] == {route})
                if not (explicit or export or _PERMISSION.search(line.text)):
                    continue
                for span in windows(line):
                    strength = _permission_strength(auth, previous, span.text)
                    if strength:
                        yield i, span, "route_permission", (strength, int(explicit), 0)
                    if (explicit or export) and _INHERITS.search(span.text):
                        # Keep the introductory subject with the condition when both fit.
                        if span.column - line.column + len(span.text) <= width:
                            span = line
                        yield i, span, "route_authorization", (8, int(explicit), 0)
