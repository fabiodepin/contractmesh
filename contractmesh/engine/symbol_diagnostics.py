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
_DIRECTIVES = frozenset("""
PrivateTmp BindReadOnlyPaths CapabilityBoundingSet ProtectSystem ProtectHome
NoNewPrivileges ReadWritePaths ReadOnlyPaths RestrictAddressFamilies
EnvironmentFile ExecStart ExecStop WorkingDirectory RuntimeDirectory
RestartSec WantedBy MemoryMax TasksMax KillMode TimeoutStartSec
""".split())
_HEADERS = {"Forwarded", "Host", "Origin", "Referer", "Cookie", "Accept", "From",
            "Subject", "Location", "Via", "Connection", "Date", "Server"}


class ImportEvidence:
    """Keep at most one policy-approved example per package and symbol."""

    def __init__(self, wanted: set[str]):
        self.wanted = wanted
        self.hints = SourceHints(wanted)
        self.local = LocalImports()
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
                    self.examples[name].setdefault("os", path)

    def lookup(self, name: str) -> dict | None:
        matches = self.examples.get(name, {})
        if not matches or self.packages.intersection(matches):
            return None
        sources = [f"{pkg} import in {matches[pkg]}" for pkg in sorted(matches)]
        return {"category": "external", "evidence": " | ".join(sources),
                "packages": sorted(matches)}


def _context(name: str, text: str) -> dict:
    for match in re.finditer(r"`" + re.escape(name) + r"`", text):
        prefix = text[max(0, match.start() - 90):match.start()]
        near = prefix + text[match.end():match.end() + 65]
        if re.search(r"(?:\*\*no\*\*|\bremoved|\bnever create)\s*$", prefix, re.I):
            return {"category": "absence", "evidence": "negative wording before the name"}
        if name in _DIRECTIVES and re.search(r"systemd|\bunit\b|=|\.service\b", near, re.I):
            return {"category": "configuration", "evidence": "systemd directive in configuration context"}
        if re.search(r"\b(?:config(?:uration)? (?:key|option)|setting|directive)\s*$", prefix, re.I):
            return {"category": "configuration", "evidence": "setting or directive named in context"}
        if name in _HEADERS and re.search(r"header|X-Forwarded|trusted_domains|system-mail|HTTP", near, re.I):
            return {"category": "header", "evidence": "header name in protocol context"}
        if re.search(r"\b(?:labels?|placeholder|column chooser|display names?)\b[^.\n]{0,65}$", prefix, re.I):
            return {"category": "label", "evidence": "UI wording before the name"}
    return {"category": "unclassified"}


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
            if issue["reason"] != "not_found":
                issue["category"] = issue["reason"]
                issue["classification_source"] = "structural"
            else:
                inference = imports.lookup(name) or _context(name, text)
                if inference["category"] == "unclassified":
                    inference = imports.hints.lookup(name, text) or inference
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
