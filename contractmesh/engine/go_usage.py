"""Conservative Go use sites. A suggestion never declares or resolves a symbol."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import PurePosixPath

from .evidence_selection import EvidenceContext, _words, adjacent_code

# Work on the policy-approved, comment/string-masked source. Anchor excerpts
# overlap, so never use their line_end to decide which function owns a call.
_FUNCTION = re.compile(r"^func\s+(\w+)\s*\(([^(){}]*)\)[^;{}\n]*\{", re.M)
_CALL = re.compile(r"(?<![\w.])os\.([A-Z]\w*)\(")
_TYPED = re.compile(r"\bvar\s+([a-z_]\w*)\s+\*?(\w+)\.([A-Z]\w*)\b")
_CONSUMER = re.compile(r"(?<![\w.])([A-Z]\w*)\s*\(")
_SELECTOR = re.compile(r"([a-z_]\w*)\.([A-Z]\w*)")
_SHADOW = re.compile(r"\b(?:var|const|type)\s+(\w+)|\b(\w+(?:[ \t]*,[ \t]*\w+)*)\s*:?=(?!=)")


def _bindings(text: str) -> set[str]:
    return {value.strip() for m in _SHADOW.finditer(text) for value in (m[1] or m[2]).split(",")}


@dataclass(frozen=True)
class _Site:
    kind: str
    line: int
    function: str
    function_line: int
    qualified: str
    target: str
    target_line: int
    siblings: tuple[str, ...] = ()


def _close(text: str, start: int, pair: str) -> int | None:
    depth = 1
    for i in range(start, len(text)):
        if text[i] == pair[0]:
            depth += 1
        elif text[i] == pair[1]:
            depth -= 1
            if not depth:
                return i
    return None


def _fields(body: str, functions: dict, packages: set[str], wanted: set[str], shadowed: set[str]):
    """One direct argument to a same-file function with a matching parameter."""
    for decl in _TYPED.finditer(body):
        variable, package, typename = decl.groups()
        # Restrict the typed variable to the outer function block.
        prefix = body[:decl.start()]
        if package not in packages or prefix.count("{") != prefix.count("}"):
            continue
        for call in _CONSUMER.finditer(body, decl.end()):
            name = call[1]
            if name in shadowed or len(functions.get(name, ())) != 1 or body[:call.start()].rstrip().endswith("."):
                continue
            prefix = body[decl.end():call.start()]
            if variable in _bindings(prefix):
                continue
            end = _close(body, call.end(), "()")
            if end is None:
                continue
            target = functions[name][0]
            params = [p.strip().split()[0] for p in target[2].split(",") if p.strip()]
            # Only accept simple arguments. A nested conversion can occupy a
            # slot, but cannot make an indirect field count as a direct read.
            args = body[call.end():end].rstrip().rstrip(",")
            parts = list(re.finditer(r"[^,]+", args))
            if (len(parts) != len(params)
                    or any(p[0].count("(") != p[0].count(")") for p in parts)):
                continue
            fields = {}
            for i, part in enumerate(parts):
                match = _SELECTOR.fullmatch(part[0].strip())
                if match and match[1] == variable:
                    fields[i] = match[2]
            for i, field in fields.items():
                if field in wanted and params[i].lower() == field.lower():
                    offset = call.end() + parts[i].start() + parts[i][0].index(field)
                    siblings = tuple(sorted(set(fields.values()) - {field}))
                    yield field, offset, f"{package}.{typename}.{field}", target, siblings


def _reason(site: _Site, path: str, nearby: list[str], prose: set[str]) -> str | None:
    words = _words(site.target)
    if site.kind == "os_call":
        # An arbitrary os call or merely a matching filename is insufficient.
        stem = PurePosixPath(path).stem.lower()
        for token in nearby:
            for component in re.split(r"[/\\]", token):
                terms = _words(component)
                if stem in terms and len(terms) >= 2 and terms <= words:
                    return f"Adjacent operation matches file and function ({', '.join(sorted(terms))})."
    else:
        # The document names another field passed in the same call AND
        # describes the local consumer. A single global field hit cannot vote.
        identifiers = set(re.findall(r"\w+", " ".join(nearby)))
        fields = sorted(set(site.siblings) & identifiers)
        shared = sorted((words - {"from", "with", "into", "value", "data"}) & prose)
        if fields and shared:
            return (f"Typed field passed directly to {site.target} with {fields[0]}. "
                    f"The document also names {fields[0]} and mentions {shared[0]}.")
    return None


class GoUsages:
    def __init__(self, wanted: set[str]):
        self.wanted = wanted
        self.sites: dict[tuple[str, str], list[_Site]] = defaultdict(list)

    def observe(self, path: str, masked: str, packages: set[str]) -> None:
        if not packages or ("os." not in masked and not _TYPED.search(masked)):
            return
        functions = defaultdict(list)
        for match in _FUNCTION.finditer(masked):
            functions[match[1]].append(match)
        for matches in functions.values():
            if len(matches) != 1:
                continue
            func = matches[0]
            end = _close(masked, func.end(), "{}")
            if end is None:
                continue
            body = masked[func.end():end]
            if re.search(r"\bfunc\s*\(", body):
                continue
            # Include named return values as well as parameters.
            shadowed = _bindings(body) | set(re.findall(r"\w+", masked[func.start(2):func.end()]))
            imports = packages - shadowed
            first = masked.count("\n", 0, func.start()) + 1
            if "os" in imports and func[1][0].isupper():
                for call in _CALL.finditer(body):
                    if call[1] in self.wanted and not body[:call.start()].rstrip().endswith("."):
                        line = masked.count("\n", 0, func.end() + call.start(1)) + 1
                        self.sites[path, call[1]].append(
                            _Site("os_call", line, func[1], first, "os." + call[1], func[1], first)
                        )
            reads = _fields(body, functions, imports, self.wanted, shadowed)
            for field, offset, qualified, target, siblings in reads:
                line = masked.count("\n", 0, func.end() + offset) + 1
                target_line = masked.count("\n", 0, target.start()) + 1
                self.sites[path, field].append(
                    _Site("field", line, func[1], first, qualified, target[1], target_line, siblings)
                )

    def suggest(self, doc: dict, issue: dict, context: EvidenceContext, anchors: dict) -> dict | None:
        selection = issue.get("evidence_selection", {})
        if (issue["classification_source"] != "inferred" or issue["reason"] != "not_found"
                or selection.get("status") != "selected"):
            return None
        top = selection["top"][0]
        if top["kind"] not in ("os_call", "field"):
            return None
        name, path = issue["symbol"], top["path"]
        sites = self.sites.get((path, name), ())
        if not sites:
            return None
        matches = {}
        for start, end in context.mentions.get(name, ()):
            before = context.text[max(0, start - 160):start].rpartition("\n")[2]
            after = context.text[end:end + 90].partition("\n")[0]
            nearby = adjacent_code(before, after)
            prose = _words(before[-120:] + " " + after) - _words(" ".join(nearby))
            for site in sites:
                if site.kind != top["kind"]:
                    continue
                reason = _reason(site, path, nearby, prose)
                if reason:
                    matches.setdefault(site, (context.text.count("\n", 0, start) + 1, reason))
        if len(matches) != 1:
            return None
        site, (document_line, reason) = next(iter(matches.items()))
        anchor = anchors.get((top["repo"], path, site.target, site.target_line))
        if not anchor or site.line != top["line"]:
            return None
        return {
            "source_type": "local_usage", "trust_level": "inferred",
            "document": doc["path"], "document_id": doc["id"], "document_line": document_line,
            "external_id": doc.get("external_id"), "symbol": name, "qualified_symbol": site.qualified,
            "kind": "call" if top["kind"] == "os_call" else "field_argument",
            "repo": top["repo"], "path": path, "line": site.line,
            "function": site.function, "function_line": site.function_line,
            "local_symbol": site.target, "anchor_id": anchor["id"], "anchor_line": site.target_line,
            "reason": reason,
        }
