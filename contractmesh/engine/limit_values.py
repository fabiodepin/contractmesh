"""Narrow, source-local evidence for effective PR limits."""
from __future__ import annotations

import ast
import re
from collections import defaultdict

from .integer_literals import Assignment, integer_expression
from .limit_renames import java_field_shape
from .referenced_anchors import masked_lines

_MAX_CHARS = 512_000
_MAX_LINES = 10_000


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
    if not candidates or len(text) > _MAX_CHARS or text.count("\n") >= _MAX_LINES or "\ufffd" in text:
        return {}
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, OverflowError, RecursionError):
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
        elif isinstance(node, ast.alias):
            if node.name == "*":
                return {}
            shadowed.add(node.asname or node.name.split(".")[0])
        elif isinstance(node, ast.arg):
            shadowed.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler,
                               ast.MatchAs, ast.MatchStar)):
            shadowed.add(node.name)
        elif isinstance(node, ast.MatchMapping):
            shadowed.add(node.rest)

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
