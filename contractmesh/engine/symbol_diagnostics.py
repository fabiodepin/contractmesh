"""Conservative, advisory classifications for unmatched document references."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path

from .display_evidence import DisplayEvidence
from .evidence_selection import Evidence, EvidenceContext
from .go_limits import GoLimits
from .go_usage import GoUsages
from .java_shorthand import JavaShorthand
from .php_go_symbols import mask_php, php_imports, php_packages
from .runtime_evidence import RuntimeEvidence
from .runtime_go import GO_RUNTIME_TOKENS, go_runtime
from .symbol_evidence import SourceHints
from .symbol_resolution import LocalImports
from .vue_evidence import VueImports

_JAVA_IMPORT = re.compile(r"^\s*import\s+([\w.]+)\.(\w+)\s*;", re.MULTILINE)
_JAVA_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)
_NAMED_IMPORT = re.compile(
    r"""^\s*import\s+(?:type\s+)?\{([^{}]+)\}\s+from\s+['"]((?:@[\w-]+/)?[\w-]+(?:/[\w.-]+)*)['"]""",
    re.MULTILINE,
)
_GO_IMPORT_PREFIX = re.compile(r"^[ \t]*import[ \t]*(?:\((?:[^)]*\n)?[ \t]*)?\Z", re.M)
_GO_FUNCTION = re.compile(r"^func\s+(?:\([^)]*\)\s*)?(\w+)", re.M)
_OS_CALL = re.compile(r"\bos\.([A-Z]\w*)\(")
_PHP_GET = re.compile(r"\$\w+\s*->get\(\s*\\([\w\\]+)\\(\w+)::class\s*\)")


class ImportEvidence:
    """Collect locations during the existing policy-approved scan."""

    def __init__(self, wanted: set[str]):
        self.wanted = wanted
        self.hints = SourceHints(wanted)
        self.local = LocalImports()
        self.repo_by_path: dict[str, str] = {}
        self.packages: set[str] = set()
        self.php_types: set[tuple[str, str]] = set()
        self.go_strings: dict[str, list[tuple[str, int]]] = defaultdict(list)
        self.usages = GoUsages(wanted)
        self.limits = GoLimits() if "LimitReader" in wanted else None
        self.os_calls: dict[str, list[Evidence]] = defaultdict(list)
        self.examples: dict[str, dict[tuple[str, str], Evidence]] = defaultdict(dict)
        self.embedded: dict[str, dict[tuple[str, str], Evidence]] = defaultdict(dict)
        self.display = DisplayEvidence(wanted)
        self.runtime = RuntimeEvidence(wanted)
        self.java = JavaShorthand(wanted)
        self.vue = VueImports(wanted, self.display, self.runtime)

    def literal(self, path: str, token: re.Match) -> None:
        self.hints.literal(path, token)
        if not path.endswith(".go"):
            return
        if token[0] in GO_RUNTIME_TOKENS or re.fullmatch(r'"[a-z]\w*"', token[0]):
            self.go_strings[path].append((token[0][1:-1], token.start()))
        # Never treat arbitrary strings as imports. A qualified container lookup
        # can corroborate a real PHP import, without executing or saving the text.
        if not token[0].startswith("`") or "->get(" not in token[0]:
            return
        for match in _PHP_GET.finditer(mask_php(token[0][1:-1])):
            package, name = match.groups()
            if name in self.wanted:
                line = token.string.count("\n", 0, token.start() + 1 + match.start(2)) + 1
                self.embedded[name].setdefault((package, path), Evidence(path, line, "embedded_php", package))

    def observe(self, path: str, text: str, masked: str, repo: str = "") -> None:
        self.repo_by_path[path] = repo
        self.display.observe(repo, path, text, masked)

        def record(package: str, name: str, line: int) -> None:
            if name in self.wanted:
                self.examples[name].setdefault((package, path), Evidence(path, line, "import", package))

        if path.endswith(".php"):
            self.packages.update(php_packages(masked))
            for package, name, alias, line in php_imports(masked):
                if name in self.wanted:
                    self.php_types.add((package, name))
                record(package, alias or name, line)
        elif path.endswith(".java"):
            self.runtime.java(repo, path, text, masked)
            self.java.observe(repo, path, masked)
            packages = _JAVA_PACKAGE.findall(masked)
            self.packages.update(packages)
            if len(packages) == 1:
                self.local.java_packages[path] = packages[0]
            for match in _JAVA_IMPORT.finditer(masked):
                package, name = match.groups()
                if name in self.wanted:
                    record(package, name, text.count("\n", 0, match.start(2)) + 1)
                    self.local.targets[path, name].add(package)
        elif path.endswith((".tsx", ".ts")):
            if "stories" not in Path(path).parts and not path.endswith((".stories.ts", ".story.ts", ".story.tsx")):
                self.runtime.javascript(repo, path, masked)
            self.local.observe_typescript(path, text, masked, self.wanted)
            for match in _NAMED_IMPORT.finditer(text):
                if not masked[match.start():match.start(1)].lstrip().startswith("import"):
                    continue
                names = masked[match.start(1):match.end(1)]
                for item in re.finditer(r"[^,]+", names):
                    name = item[0].strip().removeprefix("type ").split(" as ")[-1].strip()
                    if name in self.wanted:
                        offset = match.start(1) + item.start() + item[0].rindex(name)
                        record(match[2], name, text.count("\n", 0, offset) + 1)
        elif path.endswith(".go"):
            self.hints.go_fields(path, masked)
            # Check real string tokens against the masked import prefix. A raw
            # payload or comment containing import "os" cannot qualify a call.
            functions = iter(_GO_FUNCTION.finditer(masked))
            current, following = "", next(functions, None)
            import_end = following.start() if following else len(masked)
            go_imports = {name for name, offset in self.go_strings.pop(path, ())
                          if offset < import_end and _GO_IMPORT_PREFIX.search(masked, 0, offset)}
            self.usages.observe(path, masked, {p for p in go_imports if "/" not in p})
            if self.limits:
                self.limits.observe(repo, path, masked, go_imports)
            for name, example in go_runtime(path, text, masked, go_imports, self.wanted):
                self.runtime.add(repo, name, example)
            if "os" not in go_imports:
                return
            for match in _OS_CALL.finditer(masked):
                if match[1] in self.wanted:
                    while following and following.start() < match.start():
                        current, following = following[1], next(functions, None)
                    line = text.count("\n", 0, match.start(1)) + 1
                    self.os_calls[match[1]].append(Evidence(path, line, "os_call", "os", current))

    def lookup(self, name: str, context: EvidenceContext) -> dict | None:
        candidates = list(self.examples.get(name, {}).values())
        candidates.extend(self.os_calls.get(name, ()))
        if not candidates:
            return None
        candidates.extend(item for item in self.embedded.get(name, {}).values()
                          if (item.package, name) in self.php_types)
        result = context.select(name, candidates)
        if not result or self.packages.intersection(result["packages"]):
            return None
        return {"category": "external", **result}


def classify(
    workspace: Path, docs: list[dict], imports: ImportEvidence, rules: list[dict],
) -> tuple[dict[str, int], dict[str, int], list[int], list[dict]]:
    """One category per repo:symbol. Keep distinct document-level evidence."""
    grouped: dict[tuple[str, str], set[str]] = defaultdict(set)
    sources = Counter()
    by_id = {d["id"]: d for d in docs}
    anchors = {(d["repo"], d["path"], d["symbol"], d["line_start"]): d
               for d in docs if d.get("anchor_type") == "go_func" and d["kind"] == "code_anchor"}
    suggestions = []
    by_key = {(r["document"], r["symbol"]): (i, r) for i, r in enumerate(rules)}
    unused = set(range(len(rules)))
    for doc in docs:
        issues = doc.get("symbol_diagnostics")
        if not issues:
            continue
        text = (workspace / doc["path"]).read_text(encoding="utf-8", errors="replace")
        context = EvidenceContext.for_document(doc, text, by_id, imports.repo_by_path)
        for issue in issues:
            name = issue["symbol"]
            if issue["reason"] not in ("not_found", "context_only"):
                issue["category"] = issue["reason"]
                issue["classification_source"] = "structural"
            else:
                if issue["reason"] == "context_only":
                    category = issue["context"]
                    lines = issue.pop("claim_lines", None) or sorted(
                        {m["line"] for m in doc["symbol_mentions"][name]}
                    )
                    location = ", ".join(map(str, lines))
                    unit = "line" if len(lines) == 1 else "lines"
                    inference = {"category": category, "evidence": f"{category} on document {unit} {location}"}
                    if category == "literal":
                        evidence = imports.hints.lookup(name, context)
                        if evidence and evidence["category"] == "literal":
                            inference = evidence
                else:
                    inferred = issue["origin"] == "inferred"
                    display = imports.display.lookup(name, context, doc) if inferred else None
                    inference = (display or imports.lookup(name, context) or imports.hints.lookup(name, context)
                                 or imports.vue.lookup(name, context, doc["repo"])
                                 or (imports.runtime.lookup(name, context, doc) if inferred else None)
                                 or (imports.java.lookup(name, context, doc) if inferred else None)
                                 or (imports.limits.lookup(context, doc)
                                     if inferred and name == "LimitReader" and imports.limits else None)
                                 or {"category": "unclassified"})
                rule = by_key.get((doc["path"], name))
                if rule is None:
                    issue.update(inference)
                    issue["classification_source"] = (
                        "unknown" if issue["category"] == "unclassified" else "inferred"
                    )
                else:
                    index, decision = rule
                    unused.discard(index)
                    issue["inference"] = inference
                    issue["rule_index"] = index
                    issue["classification_source"] = "reviewed" if "reviewed_by" in decision else "configured"
                    for field in ("category", "provider", "evidence", "reviewed_by", "reviewed_on"):
                        if field in decision:
                            issue[field] = decision[field]
            if usage := imports.usages.suggest(doc, issue, context, anchors):
                suggestions.append(usage)
            sources[issue["classification_source"]] += 1
            grouped[doc["repo"], name].add(issue["category"])
    categories = Counter(next(iter(c)) if len(c) == 1 else "mixed" for c in grouped.values())
    return dict(categories), dict(sources), sorted(unused), suggestions
