"""Advisory, same-file limit renames. Never establish a contract binding."""
from __future__ import annotations

import ast
import re

from .referenced_anchors import masked_lines

_MAX_CHARS = 512_000
_MAX_LINES = 10_000
_MAX_USES = 32


def python_binding(node: ast.AST) -> str | None:
    """Include binding sites that are not simple assignment targets."""
    if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
        return node.id
    if isinstance(node, ast.alias):
        return node.asname or node.name.split(".")[0]
    if isinstance(node, ast.arg):
        return node.arg
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler,
                         ast.MatchAs, ast.MatchStar)):
        return node.name
    if isinstance(node, ast.MatchMapping):
        return node.rest
    return None


def _fold_local(tree: ast.Module, name: str) -> int | None:
    """Inline a single read in the comparison tree and return its assignment line."""
    # The caller already established that the replacement has exactly one read.
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.FunctionDef):
            continue
        body = fn.body[1:] if ast.get_docstring(fn, clean=False) is not None else fn.body
        if len(body) != 2 or not isinstance(body[0], ast.Assign) or not isinstance(body[1], ast.Return):
            continue
        assignment, result = body
        if (len(assignment.targets) != 1 or not isinstance(assignment.targets[0], ast.Name)
                or not isinstance(assignment.value, ast.Name) or assignment.value.id != name):
            continue
        local = assignment.targets[0].id
        params = {arg.arg for arg in ast.walk(fn.args) if isinstance(arg, ast.arg)}
        if local in params or local in ("min", "max"):
            return None
        imported = {python_binding(node) for node in ast.walk(tree) if isinstance(node, ast.alias)}
        if imported.intersection({"*", local, name}):
            return None
        read = result.value
        if isinstance(read, ast.Call):
            if (not isinstance(read.func, ast.Name) or read.func.id not in ("min", "max")
                    or read.keywords or len(read.args) != 2
                    or not all(isinstance(arg, ast.Name) for arg in read.args)):
                return None
            # Only move the read across a parameter lookup and an unshadowed builtin.
            if any(python_binding(node) == read.func.id for node in ast.walk(tree)):
                return None
            first, second = read.args
            if first.id in params:
                read = second
            elif second.id in params:
                read = first
            else:
                return None
        if not isinstance(read, ast.Name) or read.id != local:
            return None
        read.id = name
        fn.body.remove(assignment)
        return assignment.lineno
    return None


def _python_shape(source: str | ast.Module, name: str, line: int):
    """Normalize one module-level assignment and its unqualified reads only."""
    tree = ast.parse(source) if isinstance(source, str) else source
    declaration = next((s for s in tree.body if isinstance(s, (ast.Assign, ast.AnnAssign))
                        and s.lineno == line), None)
    if declaration is None:
        return None
    targets = declaration.targets if isinstance(declaration, ast.Assign) else [declaration.target]
    if len(targets) != 1 or not isinstance(targets[0], ast.Name) or targets[0].id != name:
        return None
    declaration.value = ast.Constant(0)
    uses = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Name) or node.id != name:
            continue
        if node is not targets[0]:
            if not isinstance(node.ctx, ast.Load) or node.lineno <= line or len(uses) >= _MAX_USES:
                return None
            uses.append(node.lineno)
        node.id = "<limit>"
    return ast.dump(tree), sorted(uses)


def java_field_shape(text: str, name: str, line: int):
    """Restrict Java to a static final field and simple reads in otherwise identical source."""
    lines = masked_lines("source.java", text)
    raw = text.split("\n")
    field = re.fullmatch(
        rf"(\s*(?:(?:public|private|protected)\s+)?static\s+final\s+(?:int|long)\s+)"
        rf"{name}\s*=\s*[^;]+;\s*", lines[line - 1])
    if not field:
        return None
    token = re.compile(rf"(?<![\w$]){name}(?![\w$])")
    uses = []
    depth = 0
    for number, code in enumerate(lines, 1):
        if number == line:
            if depth != 1:
                return None
            raw[number - 1] = field[1] + "<limit>;"
        elif name in code:
            matches = list(token.finditer(code))
            if len(uses) + len(matches) > _MAX_USES:
                return None
            for match in reversed(matches):
                # Reject qualified accesses, new bindings, writes and ambiguous contexts.
                left, right = code[:match.start()].rstrip(), code[match.end():].lstrip()
                if (number < line or depth < 2 or not re.search(r"(?:\breturn|[,(<>+]|[<>!=]=)$", left)
                        or not re.match(r"[,);+]", right) or right.startswith("++")):
                    return None
                uses.append(number)
                source = raw[number - 1]
                raw[number - 1] = source[:match.start()] + "<limit>" + source[match.end():]
        depth += code.count("{") - code.count("}")
    if depth:
        return None
    return "\n".join(raw), uses


def infer_rename(path: str, before: str, after: str, old: dict, new: dict,
                 old_skipped: dict, new_skipped: dict) -> dict | None:
    """Require a unique replacement, unchanged structure and corresponding read sites."""
    if not path.endswith((".py", ".java")) or max(len(before), len(after)) > _MAX_CHARS:
        return None
    previous = old.keys() | old_skipped.keys()
    current = new.keys() | new_skipped.keys()
    removed, added = previous - current, current - previous
    if len(removed) != 1 or len(added) != 1:
        return None
    name, replacement = removed.pop(), added.pop()
    if name not in old or replacement not in new or max(len(name), len(replacement)) > 80:
        return None
    before = before.replace("\r\n", "\n").replace("\r", "\n")
    after = after.replace("\r\n", "\n").replace("\r", "\n")
    if (max(before.count("\n"), after.count("\n")) >= _MAX_LINES
            or "\ufffd" in before or "\ufffd" in after
            or re.search(rf"\b{replacement}\b", before) or re.search(rf"\b{name}\b", after)):
        return None
    shape = _python_shape if path.endswith(".py") else java_field_shape
    previous_value, previous_line = old[name]
    value, line = new[replacement]
    alias_line = None
    try:
        left = shape(before, name, previous_line)
        right = shape(after, replacement, line)
        if (path.endswith(".py") and left and right and left[0] != right[0]
                and len(left[1]) == len(right[1]) == 1):
            tree = ast.parse(after)
            alias_line = _fold_local(tree, replacement)
            if alias_line is None:
                return None
            right = _python_shape(tree, replacement, line)
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return None
    if not left or not right or left[0] != right[0] or not left[1] or len(left[1]) != len(right[1]):
        return None
    uses = [{"baseline_line": a, "line": b} for a, b in zip(left[1], right[1], strict=True)]
    if alias_line is not None:
        uses[0]["alias_line"] = alias_line
    return {
        "path": path, "name": name, "new_name": replacement, "trust_level": "inferred",
        "baseline_line": previous_line, "line": line, "previous": previous_value, "value": value,
        "uses": uses,
    }
