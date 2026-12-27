"""Advisory, same-file limit renames. Never establish a contract binding."""
from __future__ import annotations

import ast
import re

from .limit_enforcement import typescript_limit_shape
from .referenced_anchors import masked_lines

_MAX_CHARS = 512_000
_MAX_LINES = 10_000
_MAX_USES = 32
_MAX_ALIASES = 4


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


def _fold_locals(tree: ast.Module, name: str) -> list[int] | None:
    """Inline a short, single-use chain only in the tree used for comparison."""
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.FunctionDef):
            continue
        offset = 1 if ast.get_docstring(fn, clean=False) is not None else 0
        body = fn.body[offset:]
        if not 2 <= len(body) <= _MAX_ALIASES + 1 or not isinstance(body[-1], ast.Return):
            continue
        # Each fresh local must copy the preceding name, starting at the replacement.
        local = name
        seen = {name}
        for assignment in body[:-1]:
            if (not isinstance(assignment, ast.Assign) or len(assignment.targets) != 1
                    or not isinstance(assignment.targets[0], ast.Name)
                    or not isinstance(assignment.value, ast.Name) or assignment.value.id != local):
                break
            local = assignment.targets[0].id
            if local in seen or local in ("min", "max"):
                break
            seen.add(local)
        if len(seen) != len(body):
            continue
        params = {arg.arg for arg in ast.walk(fn.args) if isinstance(arg, ast.arg)}
        imported = {python_binding(node) for node in ast.walk(tree) if isinstance(node, ast.alias)}
        if seen & (params | imported) or "*" in imported:
            return None
        read = body[-1].value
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
        del fn.body[offset:-1]
        return [stmt.lineno for stmt in body[:-1]]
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
    if not path.endswith((".py", ".java", ".ts")) or max(len(before), len(after)) > _MAX_CHARS:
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
    if path.endswith(".ts"):
        shape = typescript_limit_shape
    else:
        shape = _python_shape if path.endswith(".py") else java_field_shape
    previous_value, previous_line = old[name]
    value, line = new[replacement]
    alias_lines = None
    try:
        left = shape(before, name, previous_line)
        right = shape(after, replacement, line)
        if (path.endswith(".py") and left and right and left[0] != right[0]
                and len(left[1]) == len(right[1]) == 1):
            tree = ast.parse(after)
            alias_lines = _fold_locals(tree, replacement)
            if alias_lines is None:
                return None
            right = _python_shape(tree, replacement, line)
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return None
    if not left or not right or left[0] != right[0] or not left[1] or len(left[1]) != len(right[1]):
        return None
    uses = [{"baseline_line": a, "line": b} for a, b in zip(left[1], right[1], strict=True)]
    if alias_lines:
        if len(alias_lines) == 1:
            uses[0]["alias_line"] = alias_lines[0]
        else:
            uses[0]["alias_lines"] = alias_lines
    return {
        "path": path, "name": name, "new_name": replacement, "trust_level": "inferred",
        "baseline_line": previous_line, "line": line, "previous": previous_value, "value": value,
        "uses": uses,
        **({"owner": left[2], "method": left[3]} if path.endswith(".ts") else {}),
    }
