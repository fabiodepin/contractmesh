"""Conservative, advisory classifications for unmatched document references."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path

from .php_go_symbols import php_imports, php_packages
from .symbol_evidence import SourceHints
from .symbol_resolution import LocalImports

_JAVA_IMPORT = re.compile(r"^\s*import\s+([\w.]+)\.(\w+)\s*;", re.MULTILINE)
_JAVA_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)
_NAMED_IMPORT = re.compile(
    r"""^\s*import\s+(?:type\s+)?\{([^{}]+)\}\s+from\s+['"]((?:@[\w-]+/)?[\w-]+(?:/[\w.-]+)*)['"]""",
    re.MULTILINE,
)
_OS_IMPORT = re.compile(r'^\s*(?:import\s+)?"os"\s*$', re.MULTILINE)
_OS_CALL = re.compile(r"\bos\.([A-Z]\w*)\(")


class ImportEvidence:
    """Keep import examples and policy-approved Go call sites."""

    def __init__(self, wanted: set[str]):
        self.wanted = wanted
        self.hints = SourceHints(wanted)
        self.local = LocalImports()
        self.os_calls: dict[str, set[str]] = defaultdict(set)
        self.packages: set[str] = set()
        self.examples: dict[str, dict[str, str]] = defaultdict(dict)

    def observe(self, path: str, text: str, masked: str) -> None:
        if path.endswith(".php"):
            self.packages.update(php_packages(masked))
            for package, name in php_imports(masked):
                if name in self.wanted:
                    self.examples[name].setdefault(package, path)
        elif path.endswith(".java"):
            packages = _JAVA_PACKAGE.findall(masked)
            self.packages.update(packages)
            if len(packages) == 1:
                self.local.java_packages[path] = packages[0]
            for package, name in _JAVA_IMPORT.findall(masked):
                if name in self.wanted:
                    self.examples[name].setdefault(package, path)
                    self.local.targets[path, name].add(package)
        elif path.endswith((".tsx", ".ts")):
            self.local.observe_typescript(path, text, masked, self.wanted)
            for match in _NAMED_IMPORT.finditer(text):
                if not masked[match.start():match.end()].lstrip().startswith("import"):
                    continue
                names, package = match.groups()
                for part in names.split(","):
                    name = part.strip().split(" as ")[-1].strip()
                    if name in self.wanted:
                        self.examples[name].setdefault(package, path)
        elif path.endswith(".go"):
            self.hints.go_fields(path, masked)
            if not _OS_IMPORT.search(text):
                return
            for name in _OS_CALL.findall(masked):
                if name in self.wanted:
                    self.os_calls[name].add(path)

    @staticmethod
    def _go_example(name: str, text: str, calls: set[str]) -> str:
        """An adjacent command or path can distinguish homonymous os calls."""
        if len(calls) == 1:
            return next(iter(calls))
        terms = set()
        for match in re.finditer(r"`" + re.escape(name) + r"`", text):
            # Split away from the mention so truncated markup at the far end
            # of the window cannot turn ordinary prose into a file hint.
            before = text[max(0, match.start() - 160):match.start()].rpartition("\n")[2]
            after = text[match.end():match.end() + 90].partition("\n")[0]
            for parts in (before.rsplit("`", 2), after.split("`", 2)):
                if len(parts) == 3:
                    terms.update(re.findall(r"[a-z][a-z0-9_]+", parts[1].lower()))
        local = [path for path in calls if Path(path).stem.lower() in terms]
        return local[0] if len(local) == 1 else f"{len(calls)} eligible files"

    def lookup(self, name: str, text: str = "") -> dict | None:
        matches = dict(self.examples.get(name, {}))
        if calls := self.os_calls.get(name):
            matches["os"] = self._go_example(name, text, calls)
        if not matches or self.packages.intersection(matches):
            return None
        sources = [f"{pkg} import in {matches[pkg]}" for pkg in sorted(matches)]
        return {"category": "external", "evidence": " | ".join(sources),
                "packages": sorted(matches)}


def classify(
    workspace: Path, docs: list[dict], imports: ImportEvidence, rules: list[dict],
) -> tuple[dict[str, int], dict[str, int], list[int]]:
    """One category per repo:symbol. Keep distinct document-level evidence."""
    grouped: dict[tuple[str, str], set[str]] = defaultdict(set)
    sources = Counter()
    by_key = {(r["document"], r["symbol"]): (i, r) for i, r in enumerate(rules)}
    unused = set(range(len(rules)))
    for doc in docs:
        issues = doc.get("symbol_diagnostics")
        if not issues:
            continue
        text = (workspace / doc["path"]).read_text(encoding="utf-8", errors="replace")
        for issue in issues:
            name = issue["symbol"]
            if issue["reason"] not in ("not_found", "context_only"):
                issue["category"] = issue["reason"]
                issue["classification_source"] = "structural"
            else:
                if issue["reason"] == "context_only":
                    category = issue["context"]
                    lines = sorted({m["line"] for m in doc["symbol_mentions"][name]})
                    location = ", ".join(map(str, lines))
                    unit = "line" if len(lines) == 1 else "lines"
                    inference = {"category": category, "evidence": f"{category} on document {unit} {location}"}
                    if category == "literal":
                        evidence = imports.hints.lookup(name, text)
                        if evidence and evidence["category"] == "literal":
                            inference = evidence
                else:
                    inference = (imports.lookup(name, text) or imports.hints.lookup(name, text)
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
            sources[issue["classification_source"]] += 1
            grouped[doc["repo"], name].add(issue["category"])
    categories = Counter(next(iter(c)) if len(c) == 1 else "mixed" for c in grouped.values())
    return dict(categories), dict(sources), sorted(unused)
