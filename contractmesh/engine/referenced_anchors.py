"""Second-pass anchors for documented names missed by the curated collectors."""
from __future__ import annotations

import os
import re
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

from .build_code_anchors import (
    AnchorEntry, DeferredAnchors,
    excerpt_from_line, extract_java_classes, infer_java_anchor_type, normalize_cap_by_repo,
    resolve_cap_per_repo, resolve_repo_cap, write_anchor,
)
from .build_contract_crosslinks import build_anchor_registry
from .build_structural_graph import resolve_vue_import
from .display_evidence import LOCALE_DIRS
from .index_policy import IndexPolicy
from .scoped_declarations import ScopedDeclarations, consumer_heading
from .symbol_diagnostics import ImportEvidence
from .symbol_resolution import Candidate, explicit_sources
from .symbol_context import context_issue, context_only
from .php_go_symbols import go_methods, mask_php, php_declarations

# Mask comments and multiline literals without moving declaration lines.
_NON_CODE = re.compile(
    r'//[^\n]*|/\*.*?(?:\*/|\Z)|""".*?"""|`(?:\\.|[^`\\])*`|"(?:\\.|[^"\n\\])*"',
    re.DOTALL,
)

# Go raw strings end at the next backtick, even after a backslash.
_GO_NON_CODE = re.compile(
    r"""//[^\n]*|/\*.*?(?:\*/|\Z)|`[^`]*`|"(?:\\.|[^"\n\\])*"|'(?:\\.|[^'\n\\])*'""",
    re.DOTALL,
)
_TS_NON_CODE = re.compile(_NON_CODE.pattern + r"|'(?:\\.|[^'\\\n])*'", re.DOTALL)
# In Python // is floor division. Only # starts a comment outside strings.
_PY_NON_CODE = re.compile(
    r"""#[^\n]*|(?P<triple>"{3}|'{3})(?:\\.|(?!(?P=triple))[^\\])*(?:(?P=triple)|\Z)|"""
    r'''(?:'(?:\\.|[^'\n\\])*'|"(?:\\.|[^"\n\\])*")''',
    re.DOTALL,
)
_GO_METHODS = {"go_method", "go_interface_method"}

# Named React declarations, including local route guards and exported prop types.
_JSX = re.compile(
    r"^(?:export\s+(?:default\s+)?)?(?:async\s+)?"
    r"(function|class|const|interface|type)\s+([A-Z]\w*)\b", re.MULTILINE
)
_SKIP = {".git", ".contractmesh", "node_modules", "target", "build", "generated",
         "vendor", "dist", "test", "tests", "__tests__", "fixtures", "__mocks__"}


def mask_source(path: str, raw: str, mask: Callable[[re.Match], str] | None = None) -> str:
    """Mask comments and strings without moving source locations."""
    if path.endswith(".php"):
        return mask_php(raw, mask=mask)
    pattern = _GO_NON_CODE if path.endswith(".go") else _TS_NON_CODE
    if path.endswith(".py"):
        pattern = _PY_NON_CODE
    return pattern.sub(mask or (lambda m: re.sub(r"[^\n]", " ", m[0])), raw)


def masked_lines(path: str, raw: str) -> list[str]:
    """Use physical source lines. splitlines() also splits expressions at form feeds."""
    normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
    return mask_source(path, normalized).split("\n")


def _candidates(workspace: Path, policy: IndexPolicy, wanted: set[str]):
    """Scan eligible files once. Never fall back to filenames or test declarations."""
    found = defaultdict(list)
    imports = ImportEvidence(wanted)
    scoped = ScopedDeclarations(wanted)
    if not wanted:
        return found, imports, scoped
    for directory, dirs, files in os.walk(workspace):
        root = Path(directory)
        dirs[:] = sorted(d for d in dirs if d not in _SKIP and not (root / d).is_symlink())
        policy.prune_walk_dirs(root, dirs)
        for name in sorted(files):
            if not name.endswith((".java", ".tsx", ".ts", ".go", ".php", ".vue", ".json", ".js")) or name.endswith(
                (".test.vue", ".spec.vue", ".story.vue", ".stories.vue",
                 ".test.js", ".spec.js", ".story.js", ".stories.js", ".min.js",
                 ".test.json", ".spec.json", ".stories.json",
                 ".test.ts", ".spec.ts", ".d.ts", ".test.tsx", ".spec.tsx", ".stories.tsx",
                 "_test.go", "Test.java", "Tests.java", "Test.php", "TestCase.php")
            ):
                continue
            path = root / name
            relative = path.relative_to(workspace)
            if name.endswith(".json") and LOCALE_DIRS.isdisjoint(relative.parts[:-1]):
                continue
            if name.endswith(".js") and not imports.runtime.browser:
                continue
            if name.endswith((".vue", ".json", ".js")) and "stories" in relative.parts:
                continue
            rel = relative.as_posix()
            repo, _ = policy.resolve_repo(rel)
            if not repo or not policy.allows(rel) or path.is_symlink() or not path.is_file():
                continue
            raw = path.read_text(encoding="utf-8", errors="replace")
            if name.endswith(".js"):
                # Plain JavaScript supplies browser evidence only.
                if any(symbol in raw for symbol in imports.runtime.browser):
                    masked = mask_source(name, raw)
                    imports.runtime.javascript(repo, rel, masked)
                continue
            if name.endswith(".json"):
                imports.display.catalog(repo, rel, raw)
                continue
            if name.endswith(".vue"):
                imports.vue.observe(rel, raw, repo, _TS_NON_CODE)
                continue

            # Keep offsets stable for import evidence in the original source.
            def mask(token: re.Match) -> str:
                imports.literal(rel, token)
                return re.sub(r"[^\n]", " ", token[0])

            text = mask_source(name, raw, mask)
            imports.observe(rel, raw, text, repo)
            scoped.observe(repo, rel, text)
            if name.endswith(".ts"):
                continue
            if name.endswith(".go"):
                for qualified, line, atype in go_methods(text):
                    method = qualified.split(".")[1]
                    for sym in (qualified, method):
                        if sym in wanted:
                            found[sym].append(Candidate(repo, rel, line, atype, qualified))
            elif name.endswith(".php"):
                for sym, line, atype in php_declarations(text):
                    if sym in wanted:
                        found[sym].append(Candidate(repo, rel, line, atype, sym))
            elif name.endswith(".java"):
                for sym, line in extract_java_classes(text):
                    if sym in wanted:
                        found[sym].append(Candidate(repo, rel, line, infer_java_anchor_type(rel, sym), sym))
            else:
                for match in _JSX.finditer(text):
                    kind, sym = match.groups()
                    if sym in wanted:
                        if re.match(r"export(?!\s+default\b)\s+", match[0]):
                            imports.local.tsx_exports.add((rel, sym))
                        line = text.count("\n", 0, match.start()) + 1
                        atype = "ts_type" if kind in ("interface", "type") else "tsx_component"
                        found[sym].append(Candidate(repo, rel, line, atype, sym))
    for name, repo, use in imports.vue.local:
        target = resolve_vue_import(workspace, policy.repo_paths[repo], use.path, use.package)
        if target and imports.vue.components.get(target) == repo:
            scoped.component(repo, target, name, f"{use.path}:{use.line}, template line {use.template_line}")
    return found, imports, scoped


def _curated_candidates(deferred: DeferredAnchors, requests: dict,
                        indexed_tests: set[str]) -> dict[Candidate, AnchorEntry]:
    """Only a positive local reference may bring a truncated name back into scope."""
    eligible = {(doc["repo"], sym) for (_, sym), (doc, origin, binding) in requests.items()
                if not binding and sym not in indexed_tests and not context_only(doc, sym, origin)}
    curated = {}
    for key, entries in deferred.items():
        if key not in eligible:
            continue
        for entry in entries:
            a = entry[0]
            # Leave Java and TSX code to the masked declaration scan. Adding
            # those rows twice would create a tie with the same declaration.
            if a["kind"] == "code_anchor" and a["path"].endswith((".java", ".tsx")):
                continue
            candidate = Candidate(a["repo"], a["path"], a.get("line_start", 1),
                                  a["anchor_type"], a["symbol"])
            curated[candidate] = entry
    return curated


def supplement_anchors(workspace: Path, policy: IndexPolicy, docs: list[dict],
                       references: dict[str, dict[str, str]], entries: list,
                       counts: dict[str, int], flags: dict, chunks: Path,
                       roles: dict, weight: int, bindings: list[dict],
                       *, reference_lines: dict[tuple[str, str], list[str]],
                       deferred: DeferredAnchors | None = None,
                       ) -> tuple[dict[tuple[str, str], dict], ImportEvidence, list[int]]:
    """Resolve before allocating space. Each distinct anchor consumes at most one slot."""
    registry, by_id = build_anchor_registry([entry[0] for entry in entries])
    indexed = {symbol for _, symbol in registry}
    configured = {(b["document"], b["symbol"]): (i, b) for i, b in enumerate(bindings)}
    unused = set(range(len(bindings)))
    requests = {}
    for doc in docs:
        for symbol, origin in references.get(doc["id"], {}).items():
            binding = configured.get((doc["path"], symbol))
            if not binding and (symbol in indexed or
                                (symbol.endswith("Service") and symbol + "Impl" in indexed)):
                continue
            requests[doc["id"], symbol] = (doc, origin, binding)

    candidates, imports, scoped = _candidates(workspace, policy, {sym for _, sym in requests})
    repo_names = set(policy.repo_paths)
    indexed_tests = {a["symbol"] for a in by_id.values() if a["kind"] == "test_anchor"}
    curated = {}
    if deferred:
        curated = _curated_candidates(deferred, requests, indexed_tests)
        for candidate in curated:
            candidates[candidate.qualified].append(candidate)
    default = resolve_cap_per_repo(flags.get("code_anchor_cap_per_repo"))
    overrides = normalize_cap_by_repo(flags.get("code_anchor_cap_by_repo"))
    reserve = flags.get("documented_anchor_reserve_per_repo", 0)
    pending = {}
    added = {(a["path"], a["symbol"]): a for a in by_id.values()}
    extra_methods = set()
    contracts = {(d["repo"], Path(d["path"]).stem) for d in docs if d["kind"] == "contract"}
    consumers: dict[str, str | None] = {}
    interfaces = {item.qualified for item in scoped.interfaces}

    def consumer_for(doc: dict, symbol: str, origin: str) -> str | None:
        if (symbol not in interfaces or origin != "inferred" or doc["kind"] != "contract"
                or symbol in doc.get("symbol_mentions", {})):
            return None
        path = doc["path"]
        if path not in consumers:
            name = consumer_heading((workspace / path).read_text(encoding="utf-8", errors="replace"))
            # A heading alone cannot authorize a cross-repository match.
            consumers[path] = name if name != doc["repo"] and (name, Path(path).stem) in contracts else None
        return consumers[path]

    def materialize(candidate: Candidate, *, scoped: bool = False,
                    documented: bool = True) -> dict | None:
        repo, rel, line, atype, qualified = candidate
        if atype == "java_type" and "." in qualified:
            # Both spellings may be requested in this pass, in either order.
            short = qualified.rsplit(".", 1)[1]
            existing = added.get((rel, short))
            if existing and existing.get("line_start") == line:
                return existing
            same_file = [c for c in candidates.get(short, ()) if c.path == rel]
            if not existing and len(same_file) == 1 and same_file[0].line == line:
                qualified, atype = short, same_file[0].kind
        key = (rel, qualified)
        if key in added:
            if not scoped:
                added[key].pop("resolution_only", None)
            return added[key]
        cap = resolve_repo_cap(repo, default_cap=default, cap_by_repo=overrides)
        used = counts.get(repo, 0)
        if used >= cap + (reserve if documented else 0):
            return None
        entry = curated.get(candidate)
        if entry is None:
            text = (workspace / rel).read_text(encoding="utf-8", errors="replace")
            excerpt, end = excerpt_from_line(text, line)
            language = {".java": "java", ".tsx": "typescript", ".ts": "typescript",
                        ".vue": "vue", ".php": "php", ".go": "go"}[Path(rel).suffix]
            entry = write_anchor(workspace, chunks, repo, rel, qualified, f"{qualified} ({repo})",
                                 excerpt, atype, language, line, end, roles, weight)
            entry[0]["discovery"] = "document_reference"
        if used >= cap:
            entry[0]["uses_reserve"] = True
        if scoped:
            entry[0]["resolution_only"] = True
        entries.append(entry)
        counts[repo] = used + 1
        added[key] = entry[0]
        return entry[0]

    def priority(key):
        doc, origin, _ = requests[key]
        return origin != "explicit", doc["repo"], key[1], key[0]

    for key in sorted(requests, key=priority):
        doc_id, sym = key
        doc, origin, binding = requests[key]
        matches = candidates.get(sym, [])
        decision = None
        if binding:
            # Bindings target the supported declaration scan, never a test.
            matches = [c for c in matches if c not in curated] + scoped.names.get(sym, [])
        elif matches:
            matches = [c for c in matches if c.repo == doc["repo"]] or matches
        elif sym not in indexed_tests and (sym in scoped.names or sym in scoped.exports):
            matches, decision = scoped.select(
                sym, doc["repo"], reference_lines.get(key, []), repo_names,
                consumer=consumer_for(doc, sym, origin), module=Path(doc["path"]).stem,
            )
        paths = [f"{rel}:{line} ({name})" if kind in _GO_METHODS else rel
                 for _, rel, line, kind, name in matches]
        # Never materialize a supplemental declaration solely on the strength
        # of a label or negation. Bindings are explicit, including stale ones.
        if not binding and (category := context_only(doc, sym, origin)):
            exact = [path for path, match in zip(paths, matches)
                     if match.qualified == sym and match.kind != "test"]
            pending[key] = context_issue(category, exact)
            continue
        if len(matches) > 1:
            extra_methods.update(c for c in matches if c.kind in _GO_METHODS)

        if binding:
            index, rule = binding
            unused.discard(index)
            qualified = rule.get("qualified", sym)
            selected = [c for c in matches if c.path == rule["target"] and c.qualified == qualified]
            if len(selected) != 1:
                pending[key] = {"reason": "invalid_binding", "binding_index": index,
                                "ambiguous": len(matches) > 1,
                                "target": rule["target"], "qualified": qualified, "candidates": paths}
                continue
            candidate = selected[0]
            decision = {"source": "configured", "binding_index": index, "evidence": rule["evidence"]}
        elif len(matches) > 1:
            sources = explicit_sources(doc, references[doc_id], registry, by_id)
            result = imports.local.resolve(sym, matches, sources, policy.repo_paths)
            if not result:
                pending[key] = {"reason": "ambiguous", "candidates": paths}
                continue
            candidate, decision = result
        elif matches:
            candidate = matches[0]
        else:
            continue

        anchor = materialize(candidate, scoped=bool(decision))
        if anchor is None:
            pending[key] = {"reason": "capacity", "candidates": [candidate.path]}
        elif decision:
            doc.setdefault("symbol_resolutions", {})[sym] = {
                "origin": origin, "anchor_id": anchor["id"], "target": anchor["path"],
                "qualified": anchor["symbol"], "candidate_count": len(matches), **decision,
            }
        elif anchor["symbol"] != sym:
            anchor["symbol_aliases"] = [sym]

    # Keep qualified methods searchable without linking a bare ambiguous name.
    # Resolve unambiguous requests first so a common verb cannot fill the cap.
    for candidate in sorted(extra_methods):
        materialize(candidate, documented=False)
    return pending, imports, sorted(unused)
