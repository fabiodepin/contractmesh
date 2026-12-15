"""Second-pass anchors for documented names missed by the curated collectors."""
from __future__ import annotations

import os
import re
from collections import defaultdict
from pathlib import Path

from .build_code_anchors import (
    excerpt_from_line, extract_java_classes, infer_java_anchor_type, normalize_cap_by_repo,
    resolve_cap_per_repo, resolve_repo_cap, write_anchor,
)
from .build_contract_crosslinks import build_anchor_registry
from .index_policy import IndexPolicy
from .symbol_diagnostics import ImportEvidence
from .php_go_symbols import go_methods, mask_php, php_declarations

# Mask comments and multiline literals without moving declaration lines.
_NON_CODE = re.compile(
    r'//[^\n]*|/\*.*?(?:\*/|\Z)|""".*?"""|`(?:\\.|[^`\\])*`|"(?:\\.|[^"\n\\])*"',
    re.DOTALL,
)

_TS_NON_CODE = re.compile(_NON_CODE.pattern + r"|'(?:\\.|[^'\\\n])*'", re.DOTALL)

# Named React declarations, including local route guards and exported prop types.
_JSX = re.compile(
    r"^(?:export\s+(?:default\s+)?)?(?:async\s+)?"
    r"(function|class|const|interface|type)\s+([A-Z]\w*)\b", re.MULTILINE
)
_SKIP = {".git", ".contractmesh", "node_modules", "target", "build", "generated",
         "vendor", "dist", "test", "tests", "__tests__", "fixtures", "__mocks__"}


def _candidates(workspace: Path, policy: IndexPolicy, wanted: set[str]):
    """Scan eligible files once. Never fall back to filenames or test declarations."""
    found = defaultdict(list)
    imports = ImportEvidence(wanted)
    if not wanted:
        return found, imports
    for directory, dirs, files in os.walk(workspace):
        root = Path(directory)
        dirs[:] = sorted(d for d in dirs if d not in _SKIP and not (root / d).is_symlink())
        policy.prune_walk_dirs(root, dirs)
        for name in sorted(files):
            if not name.endswith((".java", ".tsx", ".ts", ".go", ".php")) or name.endswith(
                (".test.ts", ".spec.ts", ".d.ts", ".test.tsx", ".spec.tsx", ".stories.tsx", "_test.go", "Test.java", "Tests.java", "Test.php", "TestCase.php")
            ):
                continue
            path = root / name
            rel = path.relative_to(workspace).as_posix()
            repo, _ = policy.resolve_repo(rel)
            if not repo or not policy.allows(rel) or path.is_symlink() or not path.is_file():
                continue
            raw = path.read_text(encoding="utf-8", errors="replace")
            # Keep offsets stable for import evidence in the original source.
            def mask(token: re.Match) -> str:
                imports.hints.literal(rel, token)
                return re.sub(r"[^\n]", " ", token[0])

            if name.endswith(".php"):
                text = mask_php(raw, mask=mask)
            else:
                tokens = _TS_NON_CODE if name.endswith((".tsx", ".ts")) else _NON_CODE
                text = tokens.sub(mask, raw)
            imports.observe(rel, raw, text)
            if name.endswith(".ts"):
                continue
            if name.endswith(".go"):
                for qualified, line, atype in go_methods(text):
                    method = qualified.split(".")[1]
                    for sym in (qualified, method):
                        if sym in wanted:
                            found[sym].append((repo, rel, line, atype, qualified))
            elif name.endswith(".php"):
                for sym, line, atype in php_declarations(text):
                    if sym in wanted:
                        found[sym].append((repo, rel, line, atype, sym))
            elif name.endswith(".java"):
                for sym, line in extract_java_classes(text):
                    if sym in wanted:
                        found[sym].append((repo, rel, line, infer_java_anchor_type(rel, sym), sym))
            else:
                for match in _JSX.finditer(text):
                    kind, sym = match.groups()
                    if sym in wanted:
                        line = text.count("\n", 0, match.start()) + 1
                        atype = "ts_type" if kind in ("interface", "type") else "tsx_component"
                        found[sym].append((repo, rel, line, atype, sym))
    return found, imports


def supplement_anchors(workspace: Path, policy: IndexPolicy, docs: list[dict],
                       references: dict[str, dict[str, str]], entries: list,
                       counts: dict[str, int], flags: dict, chunks: Path,
                       roles: dict, weight: int) -> tuple[dict[tuple[str, str], dict], ImportEvidence]:
    """Fill spare capacity only. Never break a tie by index order or by remaining space."""
    registry, _ = build_anchor_registry([entry[0] for entry in entries])
    indexed = {symbol for _, symbol in registry}
    requests = {}
    for doc in docs:
        for symbol, origin in references.get(doc["id"], {}).items():
            if symbol in indexed or (symbol.endswith("Service") and symbol + "Impl" in indexed):
                continue
            key = (doc["repo"], symbol)
            requests[key] = requests.get(key, False) or origin == "explicit"

    candidates, imports = _candidates(workspace, policy, {sym for _, sym in requests})
    default = resolve_cap_per_repo(flags.get("code_anchor_cap_per_repo"))
    overrides = normalize_cap_by_repo(flags.get("code_anchor_cap_by_repo"))
    pending = {}
    added = {}
    extra_methods = []

    def materialize(candidate):
        repo, rel, line, atype, qualified = candidate
        key = (rel, qualified)
        if key in added:
            return added[key]
        if counts.get(repo, 0) >= resolve_repo_cap(repo, default_cap=default, cap_by_repo=overrides):
            return None
        text = (workspace / rel).read_text(encoding="utf-8", errors="replace")
        excerpt, end = excerpt_from_line(text, line)
        language = {".java": "java", ".tsx": "typescript", ".php": "php", ".go": "go"}[Path(rel).suffix]
        entry = write_anchor(workspace, chunks, repo, rel, qualified, f"{qualified} ({repo})",
                             excerpt, atype, language, line, end, roles, weight)
        entry[0]["discovery"] = "document_reference"
        entries.append(entry)
        counts[repo] = counts.get(repo, 0) + 1
        added[key] = entry[0]
        return entry[0]

    for key in sorted(requests, key=lambda k: (not requests[k], k)):
        source, sym = key
        matches = candidates.get(sym, [])
        if not matches:
            continue
        matches = [item for item in matches if item[0] == source] or matches
        if len(matches) > 1:
            paths = []
            for candidate in matches:
                _, rel, line, atype, qualified = candidate
                if atype.startswith("go_"):
                    extra_methods.append(candidate)
                    paths.append(f"{rel}:{line} ({qualified})")
                else:
                    paths.append(rel)
            pending[key] = {"reason": "ambiguous", "candidates": paths}
            continue
        anchor = materialize(matches[0])
        if anchor is None:
            pending[key] = {"reason": "capacity", "candidates": [matches[0][1]]}
        elif anchor["symbol"] != sym:
            anchor["symbol_aliases"] = [sym]

    # Keep qualified methods searchable without linking a bare ambiguous name.
    # Resolve unambiguous requests first so a common verb cannot fill the cap.
    for candidate in extra_methods:
        materialize(candidate)
    return pending, imports
