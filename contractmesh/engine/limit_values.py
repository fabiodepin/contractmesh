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
_SIGNATURE = re.compile(
    r"\s*(?:(?:public|private|protected|static|final)\s+)*(int|long)\s+(\w+)\s*\(([^()]*)\)\s*\{\s*"
)


def _java_clamp_owner(lines: list[str], index: int, operand: str) -> tuple[str, str] | None:
    """Require one numeric input. Unused boolean flags do not affect a direct return."""
    if index < 1 or not (signature := _SIGNATURE.fullmatch(lines[index - 1])):
        return None
    kind, method, parameters = signature.groups()
    numeric = []
    names = set()
    for param in parameters.split(","):
        arg = re.fullmatch(r"\s*(?:final\s+)?(int|long|boolean)\s+(\w+)\s*", param)
        if not arg or arg[2] in names:
            return None
        names.add(arg[2])
        if arg[1] != "boolean":
            numeric.append((arg[1], arg[2]))
    if numeric != [(kind, operand)]:
        return None
    if sum(row.count("{") - row.count("}") for row in lines[:index - 1]) != 1:
        return None
    code = "\n".join(lines)
    owners = re.findall(r"\bclass\s+(\w+)\b", code)
    if (len(owners) != 1 or len(re.findall(rf"\b{method}\s*\(", code)) != 1
            or re.search(r"\bMath\b(?!\.)|\bimport\s+[^;]+\.\*\s*;", code)):
        return None
    return owners[0], method


def inlined_java_limit(path: str, before: str, after: str, old: dict) -> dict | None:
    """Align the sole changed read, allowing deletion of its static final field."""
    if not path.endswith(".java") or not old or max(len(before), len(after)) > _MAX_CHARS:
        return None
    left, right = before.split("\n"), after.split("\n")
    removed = len(left) - len(right)
    if removed not in (0, 1) or len(left) > _MAX_LINES:
        return None
    # A field must precede its only use. The first difference must be the
    # declaration itself if the two revisions differ by one physical line.
    first = next((i for i, (a, b) in enumerate(zip(left, right)) if a != b), None)
    if first is None:
        return None
    aligned = left[:first] + left[first + removed:] if removed else left
    changes = [i for i, (a, b) in enumerate(zip(aligned, right, strict=True)) if a != b]
    if len(changes) != 1:
        return None
    j = changes[0]
    i = j + removed
    prior, current = _RETURN.fullmatch(left[i]), _RETURN.fullmatch(right[j])
    if not prior or not current or prior.groups()[:2] != current.groups()[:2]:
        return None
    function, operand, name = prior.groups()
    value = integer_expression(path, current[3])
    if name not in old or value is None or (not removed and value == old[name][0]):
        return None
    declaration = old[name][1]
    if removed and declaration != first + 1:
        return None
    lines = masked_lines(path, before)
    if not _RETURN.fullmatch(lines[i]) or not _RETURN.fullmatch(masked_lines(path, after)[j]):
        return None
    owner = _java_clamp_owner(lines, i, operand)
    shape = java_field_shape(before, name, declaration)
    if not owner or not shape or shape[1] != [i + 1]:
        return None
    return {"name": name, "value": value, "line": j + 1, "baseline_line": i + 1,
            "declaration_line": declaration, "declaration_removed": bool(removed),
            "owner": owner[0], "method": owner[1], "clamp": "Math." + function,
            "rule": "upper_bound" if function == "min" else "lower_bound"}
