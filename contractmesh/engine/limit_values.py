"""Source-local evidence for constant dependencies and effective PR limits."""
from __future__ import annotations

import ast
import re
from collections import Counter, defaultdict
from collections.abc import Iterator

from .integer_literals import Assignment, assignments, integer_expression
from .limit_renames import java_field_shape, python_binding
from .referenced_anchors import masked_lines

_MAX_CHARS = 512_000
_MAX_LINES = 10_000


def _module(text: str) -> ast.Module | None:
    if len(text) > _MAX_CHARS or text.count("\n") >= _MAX_LINES or "\ufffd" in text:
        return None
    try:
        return ast.parse(text)
    except (SyntaxError, ValueError, OverflowError, RecursionError):
        return None


def resolved_assignments(path: str, lines: list[str], *, source: str | None = None) -> Iterator[Assignment]:
    """Share cited constant chains across bootstrap, independent verification and PRs."""
    if not path.endswith(".py"):
        yield from assignments(path, lines)
        return
    entries = list(assignments(path, lines))
    if not any(e.value is None and re.search(r"\b[A-Z][A-Z0-9_]{2,}\b", e.expression) for e in entries):
        yield from entries
        return
    tree = _module(source if source is not None else "\n".join(lines))
    if tree:
        _resolve_dependencies(tree, entries)
    yield from entries


def _resolve_dependencies(tree: ast.Module, entries: list[Assignment]) -> None:
    """Read the module preamble in source order. Never chase forward or imported references."""
    writes = Counter(python_binding(node) for node in ast.walk(tree))
    if writes["*"]:
        return
    positions = {e.lines[0]: i for i, e in enumerate(entries)}
    known: dict[str, Assignment] = {}
    for index, stmt in enumerate(tree.body):
        if index == 0 and isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            continue
        if not known and isinstance(stmt, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            target = stmt.targets[0]
        elif (isinstance(stmt, ast.AnnAssign) and isinstance(stmt.annotation, ast.Name)
              and stmt.annotation.id == "int"):
            target = stmt.target
        else:
            break
        pos = positions.get(stmt.lineno)
        if pos is None or stmt.value is None or not isinstance(target, ast.Name) or target.id != entries[pos].name:
            break
        entry = entries[pos]
        if writes[entry.name] != 1 or not entry.constant:
            break
        if entry.value is None:
            refs = {n.id for n in ast.walk(stmt.value) if isinstance(n, ast.Name)}
            if not refs or not refs.issubset(known):
                break
            deps = set()
            for ref in refs:
                deps.update(known[ref].dependencies)
                deps.update((ref, line) for line in known[ref].lines)
            # A draft rule can cite at most ten lines, including the target.
            if len(entry.lines) + len(deps) > 10:
                break
            bindings = {ref: known[ref].value for ref in refs}
            value = integer_expression("limit.py", entry.expression.removesuffix(";").strip(), bindings=bindings)
            if value is None:
                break
            entry = entry._replace(value=value, dependencies=tuple(sorted(deps, key=lambda d: d[1])))
            entries[pos] = entry
        known[entry.name] = entry


def _literal_call(node: ast.expr, expression: str) -> int | None:
    """Only built-in min/max of positional integer literals, never a project callable."""
    if (not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name)
            or node.func.id not in ("min", "max") or node.keywords or not 2 <= len(node.args) <= 8
            or len(expression) > 256 or any(not isinstance(arg, ast.Constant) or type(arg.value) is not int
                                           for arg in node.args)):
        return None
    match = re.fullmatch(r"(?:min|max)\s*\(([^()]*)\)", expression)
    if not match:
        return None
    values = [integer_expression("limit.py", token.strip()) for token in match[1].split(",")]
    if None in values or values != [arg.value for arg in node.args]:
        return None
    return min(values) if node.func.id == "min" else max(values)


def python_module_limits(text: str, groups: dict[str, list[Assignment]]) -> dict[str, tuple[int, int]]:
    """Resolve calls in a literal module preamble and consecutive writes before first use."""
    candidates = {k for k, entries in groups.items()
                  if len(entries) > 1 or re.match(r"(?:min|max)\s*\(", entries[0].expression)}
    if not candidates or not (tree := _module(text)):
        return {}

    # Match every write to an unconditional, single-target module statement.
    positions = {}
    preamble = True
    for i, stmt in enumerate(tree.body):
        if i == 0 and isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            continue
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            target = stmt.targets[0]
            positions[target] = (i, stmt.value, preamble)
            if target.id.isupper() and isinstance(stmt.value, ast.Constant) and type(stmt.value.value) is int:
                continue
        preamble = False

    writes = defaultdict(list)
    reads = defaultdict(list)
    shadowed = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in candidates:
            if isinstance(node.ctx, ast.Load):
                reads[node.id].append(node.lineno)
            elif node in positions:
                writes[node.id].append(node)
            else:
                shadowed.add(node.id)
        elif binding := python_binding(node):
            if binding == "*":
                return {}
            shadowed.add(binding)

    resolved = {}
    for name in candidates - shadowed:
        entries = groups[name]
        targets = sorted(writes[name], key=lambda t: t.lineno)
        if [t.lineno for t in targets] != [e.lines[0] for e in entries]:
            continue
        last = entries[-1]
        index, rhs, preamble = positions[targets[-1]]
        if len(entries) == 1:
            if preamble and (value := _literal_call(rhs, last.expression.removesuffix(";").strip())) is not None:
                resolved[name] = (value, last.lines[0])
        elif (index - positions[targets[0]][0] == len(entries) - 1
              and all(e.value is not None for e in entries)
              and reads[name] and min(reads[name]) > rhs.end_lineno):
            resolved[name] = (last.value, last.lines[0])
    return resolved


_RETURN = re.compile(r"\s*return\s+Math\.(min|max)\(\s*(\w+)\s*,\s*([\w]+)\s*\)\s*;\s*")


def inlined_java_limit(path: str, before: str, after: str, old: dict) -> dict | None:
    """A sole read of a static final field becomes a literal in the same return statement."""
    if not path.endswith(".java") or not old or max(len(before), len(after)) > _MAX_CHARS:
        return None
    left, right = before.split("\n"), after.split("\n")
    if len(left) != len(right) or len(left) > _MAX_LINES:
        return None
    changes = [i for i, (a, b) in enumerate(zip(left, right)) if a != b]
    if len(changes) != 1:
        return None
    i = changes[0]
    prior, current = _RETURN.fullmatch(left[i]), _RETURN.fullmatch(right[i])
    if not prior or not current or prior.groups()[:2] != current.groups()[:2]:
        return None
    function, operand, name = prior.groups()
    value = integer_expression(path, current[3])
    if name not in old or value is None or value == old[name][0]:
        return None
    lines = masked_lines(path, before)
    if (not _RETURN.fullmatch(lines[i]) or any(re.search(r"\bMath\b(?!\.)", line) for line in lines)
            or not re.search(rf"\b(?:int|long)\s+\w+\(\s*(?:int|long)\s+{operand}\s*\)\s*\{{\s*$", lines[i-1])):
        return None
    declaration = old[name][1]
    shape = java_field_shape(before, name, declaration)
    if not shape or shape[1] != [i + 1]:
        return None
    return {"name": name, "value": value, "line": i + 1, "declaration_line": declaration,
            "clamp": "Math." + function, "rule": "upper_bound" if function == "min" else "lower_bound"}
