"""Recover review-only citations for changed lines without a direct decision."""
from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

from .pr_diagnostics import CODE_SUFFIXES, is_test_path
from .pr_route_rules import authorization
from .referenced_anchors import masked_lines
from .spec_extraction import visible_lines

_SKIP_PATH = re.compile(r"(?:^|/)(?:locales|i18n|translations?|generated|vendor|node_modules)/")
_PATH = re.compile(r"(?<![\w-])((?:[\w@.-]+/)*[\w.-]+\.(?:java|vue|tsx?|go|jsx?|kt|php|py))\b")
_REFERENCE = re.compile(r"`((?:[a-zA-Z_]\w*\.){0,3})([a-zA-Z_]\w{2,})(?:\([^()`\n]*\))?`")
_COMPOUND = re.compile(r"[a-z][A-Z]|[A-Z][a-z]+[A-Z]|[a-zA-Z]_[a-zA-Z]")
_IGNORED = {"LocalDateTime", "ArrayList", "RequestMapping", "JsonProperty", "GetMapping",
            "PostMapping", "BigDecimal"}
_IDENTIFIER = re.compile(r"\b[a-zA-Z_]\w{2,}\b")
_OWNER = re.compile(r"(?<![\w.])((?:[a-zA-Z_]\w*\.){1,3})$")
_EXPORT = re.compile(r"\bexport\s+const\s+([a-zA-Z_]\w*)\s*(?::[\w.<>]+\s*)?=\s*$")
_TYPE = re.compile(r"\b(?:class|interface|record|enum)\s+([a-zA-Z_]\w*)[^{};]*$")
_MEMBER = re.compile(r"\s*(?:async\s+)?([a-zA-Z_]\w*)\s*(?:[(:=])")
_SORT_RULE = re.compile(r"^\|\s*`?(?:sortField|sortOrder|sortBy)`?\s*\||`sortBy`\s+(?:whitelist|allowlist)", re.I)
_ENDPOINT = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE)\b[\s`|]*(/[^\s`|]*)")
_HANDLER = re.compile(r"@(Get|Post|Put|Patch|Delete)Mapping\b")
_COMMON = set("service controller repository entity model data mapper dto impl request response "
              "list type field value name page public private static final const return string "
              "create update delete default class boolean long integer null true false".split())


def _words(text):
    parts = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    return set(re.findall("[a-z]{4,}", parts.lower())) - _COMMON


def _supported(path, source, n, match, document, content):
    """Veto incompatible roles on the winning match. Never promote a runner-up on failure."""
    code = masked_lines(path, source.decode("utf-8", errors="replace"))
    line = code[n - 1]
    term = match["term"]
    if _SORT_RULE.search(content) and not re.search(
            r"\b(?:sortBy|sortField|parse\w*Query|orderBy|Sort|RequestParam)\b", line):
        return False
    endpoints = _ENDPOINT.findall(content)
    if endpoints and path.endswith(".java"):
        # Look up only as far as the nearest handler, never across a sibling.
        for previous in reversed(code[max(0, n - 40):n]):
            if mapping := _HANDLER.search(previous):
                if not any(verb == mapping[1].upper() for verb, _ in endpoints):
                    return False
                break
            if previous.strip() == "}":
                break
    if match["scope"] not in {"dependency_only", "document_only"}:
        return True
    # Weak links need a second signal outside the identifier itself.
    if auth := authorization(line, line):
        return bool(auth.area == term and auth.action and re.search(rf"\b{auth.action}\b", content))
    if re.search(rf"\b(?:update|write|save){re.escape(term[0].upper() + term[1:])}\s*\(", line):
        return True
    # A type declaration may have no operation name. Check the rule's prose
    # independently of the code span, or a matching package and local use.
    if re.search(rf"\b{re.escape(term)}\s*(?:\??:|=(?!=))", line):
        if len(_words(term) & _words(_REFERENCE.sub("", content))) >= 2:
            return True
        if path.endswith(".java"):
            package = _words(" ".join(Path(path).parts[-3:-1]))
            uses = any(re.match(rf"\s*{re.escape(term)}\.\w+\(", row) for row in code[n:n + 2])
            if uses and package & _words(Path(document).stem):
                return True
    origins = [Path(path).stem, line]
    for via in match.get("via", ()):
        origins.extend((Path(via).parent.name, Path(via).stem))
    subjects = _words(" ".join(origins)) - _words(term)
    return bool(subjects & _words(Path(document).stem + " " + content))


def _members(lines):
    """Track direct members of declared types and exported objects, never a sibling export."""
    stack = []
    result = {}
    for n, code in enumerate(lines):
        start = 0
        for brace in re.finditer(r"[{}]|$", code):
            part = code[start:brace.start()]
            if stack and stack[-1] and (member := _MEMBER.match(part)):
                result[n, start + member.start(1)] = stack[-1] + "."
            if brace[0] == "{":
                owner = _EXPORT.search(part) or _TYPE.search(part)
                stack.append(owner[1] if owner else "")
            elif brace[0] == "}" and stack:
                stack.pop()
            start = brace.end()
    return result


def eligible_source(path):
    return path.endswith(CODE_SUFFIXES) and not is_test_path(path) and not _SKIP_PATH.search(path)


def _excerpt(text, position, width, indent=0):
    """Retain the first window whenever it already contains the whole identifier."""
    if len(text) <= 400:
        return {"text": text, **({"column": indent + 1} if indent else {})}
    start = 0
    if position + width > 400:
        start = max(0, min(len(text) - 400, position - (400 - width) // 2))
    return {"text": text[start:start + 400], "truncated": True, "column": indent + start + 1}


def _touched(path, before, after, changed):
    """Source coordinates are always relative to the merge base and PR head."""
    if max(len(before), len(after)) > 512_000 or b"\0" in before or b"\0" in after:
        return
    source = [raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
              for raw in (before, after)]
    old, new = [text.split("\n") for text in source]
    if max(len(old), len(new)) > 10001:
        return
    if path.endswith(".vue"):
        source = [re.sub(r"<!--.*?(?:-->|\Z)", lambda m: re.sub(r"[^\n]", " ", m[0]), text, flags=re.S)
                  for text in source]
    prev, current = [masked_lines(path, text) for text in source]
    owners = {"head": _members(current), "merge_base": _members(prev)}
    for op, i, j, a, b in SequenceMatcher(None, old, new).get_opcodes():
        if op == "equal":
            continue
        for side, lines, code, start, end in (("head", new, current, a, b), ("merge_base", old, prev, i, j)):
            for n in range(start, end):
                if not lines[n].strip():
                    continue
                changed.add((side, n))
                if re.match(r"\s*(?:import\b|package\b|export\s+\{)", code[n]):
                    continue
                for hit in _IDENTIFIER.finditer(code[n]):
                    name = hit[0]
                    pos = hit.start()
                    prefix = _OWNER.search(code[n], max(0, pos - 160), pos) if pos and code[n][pos - 1] == "." else None
                    owner = prefix[1] if prefix else owners[side].get((n, pos), "")
                    if owner:
                        yield owner + name, side, n + 1, lines[n], pos
                    yield name, side, n + 1, lines[n], pos
                    if re.match(r"^(get|set)[A-Z]", name):
                        yield name[3].lower() + name[4:], side, n + 1, lines[n], pos + 3


class ReviewEvidence:
    """Index destination references once. A nearby decision can support a match, never create one."""

    def __init__(self, workspace, authority, sources, edges, linked, policy):
        workspace = workspace.resolve()
        self.docs = authority
        self.policy = policy
        self.mentions = defaultdict(lambda: defaultdict(dict))
        self.paths = defaultdict(set)
        self.near = defaultdict(lambda: defaultdict(set))
        self.ambiguous = defaultdict(set)
        self.file_lines = defaultdict(set)
        names = defaultdict(list)
        for path in sources:
            names[Path(path).name].append(path)

        for key, doc in authority.items():
            if doc["kind"] not in {"contract", "adr"}:
                continue
            content = (workspace / doc["path"]).read_text(encoding="utf-8", errors="replace")
            original = content.splitlines()
            for number, line in visible_lines(content):
                indent = original[number - 1].find(line)
                if indent < 0 or line.startswith(("#", ">", "**Status")):
                    continue
                for token in _PATH.findall(line):
                    suffix = "/".join(x for x in token.split("/") if x not in (".", "..", "...", "@"))
                    paths = [p for p in names.get(Path(suffix).name, ()) if ("/" + p).endswith("/" + suffix)]
                    if len(paths) == 1:
                        self.paths[paths[0]].add(key)
                        self.file_lines[key, number].add(paths[0])
                    elif len(paths) > 1:
                        self.ambiguous[key].update(paths)
                for m in _REFERENCE.finditer(line):
                    owner, term = m.groups()
                    if not owner and (len(term) < 6 or not _COMPOUND.search(term)):
                        continue
                    if owner and (not _COMPOUND.search(owner + term) or _PATH.fullmatch(owner + term)):
                        continue
                    if term not in _IGNORED and len(owner + term) <= 128:
                        self.mentions[owner + term][key].setdefault(number, (line, m.start(2), indent))

        self._dependencies(workspace, sources, edges, linked, names)

    def _dependencies(self, workspace, sources, edges, linked, names):
        imports = {}
        for edge in edges:
            path = Path(edge.get("path", ""))
            if path.is_absolute() and path.is_relative_to(workspace):
                path = path.relative_to(workspace)
            source = path.as_posix()
            if source not in sources or not eligible_source(source):
                continue
            if source.endswith(".java") and edge["edge_type"] in {"imports", "uses_service", "uses_repository"}:
                candidates = names.get(edge["target"] + ".java", ())
                if len(candidates) != 1:
                    continue
                target = candidates[0]
                if not (linked.get(source) or linked.get(target)):
                    continue
                if "/src/main/java/" in "/" + target and Path(source).parent != Path(target).parent:
                    package = ("/" + target).split("/src/main/java/")[-1][:-5].replace("/", ".")
                    if source not in imports:
                        raw = (workspace / source).read_text(encoding="utf-8", errors="replace")
                        imports[source] = set(re.findall(r"(?m)^\s*import\s+([\w.]+)\s*;",
                                                         "\n".join(masked_lines(source, raw))))
                    if package not in imports[source]:
                        continue
            elif source.endswith(".vue") and edge["edge_type"] == "imports":
                target = edge.get("detail")
            else:
                continue
            if (target not in sources or target == source or not eligible_source(target)
                    or self.policy.resolve_repo(source)[0] != self.policy.resolve_repo(target)[0]):
                continue
            for key in linked.get(target, ()):
                self.near[source][key].add(target)
            for key in linked.get(source, ()):
                self.near[target][key].add(source)

    def pair(self, path, before, after):
        repo = self.policy.resolve_repo(path)[0]
        touched = {}
        changed = set()
        for term, side, n, text, pos in _touched(path, before, after, changed):
            if term in self.mentions and (term not in touched or side == "head" and touched[term][0] != "head"):
                touched[term] = side, n, text, pos

        candidates = defaultdict(dict)
        for term in touched:
            for key, lines in self.mentions[term].items():
                doc_repo = self.policy.resolve_repo(self.docs[key]["path"])[0]
                if doc_repo is not None and doc_repo != repo:
                    continue
                for number in lines:
                    named = self.file_lines.get((key, number))
                    if named and path not in named:
                        if any(Path(p).name == Path(path).name for p in named):
                            continue
                        if key not in self.near[path] and key not in self.paths[path]:
                            continue
                    candidates[key][term] = number
                    break

        ranked = []
        for key, terms in candidates.items():
            qualified = {t for t in terms if "." in t}
            concrete = qualified | {t for t in terms if t[0].islower() or "_" in t}
            specific = {t for t in concrete if len(t) >= 10 and len(self.mentions[t]) == 1}
            file_match = key in self.paths[path]
            graph = key in self.near[path]
            if path in self.ambiguous[key] and not (qualified or file_match):
                continue
            support = [kind for kind, found in (("qualified_member", qualified), ("path", file_match),
                                                ("dependency", graph), ("multiple_terms", len(concrete) >= 2))
                       if found]
            if not concrete or not support or not (qualified or file_match or graph or specific):
                continue
            score = (len(concrete) > 1, len(specific), bool(qualified), int(file_match) + int(graph), len(concrete))
            ranked.append((score, key, support, specific, concrete))
        ranked.sort(key=lambda row: row[0], reverse=True)
        if not ranked or len(ranked) > 1 and ranked[0][0] == ranked[1][0]:
            return None
        _, key, support, specific, concrete = ranked[0]

        def priority(term):
            return ("." in term, term in specific, -len(self.mentions[term]), len(term),
                    touched[term][0] == "head", -candidates[key][term])

        term = max(sorted(concrete), key=priority)
        side, n, text, pos = touched[term]
        line = candidates[key][term]
        content, offset, indent = self.mentions[term][key][line]
        doc = self.docs[key]
        owner, _, name = term.rpartition(".")
        match = {"term": name, "support": support, "advisory": True, "trust_level": "inferred",
                 "other_lines": len(changed) > 1, "verify_operation": not owner}
        if via := self.near[path].get(key):
            match["via"] = sorted(via)[:3]
        if owner:
            match.update(owner=owner, scope="qualified_member")
        elif "path" in support:
            match["scope"] = "file"
        elif any(abs(candidates[key][t] - line) <= 1 for t in concrete if t != term):
            match["scope"] = "adjacent_lines"
        else:
            match["scope"] = "dependency_only" if via else "document_only"
        if not _supported(path, after if side == "head" else before, n, match, doc["path"], content):
            return None
        change = {"path": path, "side": side, "line": n, "match": match, **_excerpt(text, pos, len(name))}
        quote = {"path": doc["path"], "line": line, "doc_id": key, "trust_level": doc["trust_level"],
                 **_excerpt(content, offset, len(name), indent)}
        return change, quote

    @staticmethod
    def priority(change):
        match = change["match"]
        return (match["verify_operation"], match["scope"] not in {"file", "adjacent_lines"},
                -len(match["term"]), change["path"])
