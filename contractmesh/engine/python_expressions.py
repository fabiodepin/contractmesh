"""Static checks for small, source-local Python expressions."""
from __future__ import annotations

import ast
from collections import Counter

_MAX_CHARS = 512_000
_MAX_LINES = 10_000


def parse_module(text: str) -> ast.Module | None:
    if len(text) > _MAX_CHARS or text.count("\n") >= _MAX_LINES or "\ufffd" in text:
        return None
    try:
        return ast.parse(text)
    except (SyntaxError, ValueError, OverflowError, RecursionError):
        return None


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


def _rounded(node):
    """Recognize ((x + step - 1) // step) * step with a folded offset."""
    if not (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult)
            and isinstance(node.right, ast.Constant) and type(node.right.value) is int):
        return None
    step = node.right.value
    quotient = node.left
    if not (1 <= step <= 999_999_999 and isinstance(quotient, ast.BinOp)
            and isinstance(quotient.op, ast.FloorDiv) and isinstance(quotient.right, ast.Constant)
            and type(quotient.right.value) is int and quotient.right.value == step):
        return None
    total = quotient.left
    if (isinstance(total, ast.BinOp) and isinstance(total.op, ast.Add)
            and isinstance(total.right, ast.Constant) and type(total.right.value) is int
            and total.right.value == step - 1):
        return total.left, step
    return None


def rounding_sites(text: str, limits: dict) -> dict:
    """Bind a single numeric argument and one module limit to a pure return."""
    tree = parse_module(text)
    if not tree:
        return {}
    writes = Counter(python_binding(n) for n in ast.walk(tree))
    if writes["*"] or writes["min"]:
        return {}
    reads = Counter(n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load))
    declarations = {node.lineno for node in tree.body if isinstance(node, (ast.Assign, ast.AnnAssign))}
    sites = {}
    for cls in tree.body:
        if not isinstance(cls, ast.ClassDef) or writes[cls.name] != 1 or cls.decorator_list:
            continue
        for fn in cls.body:
            if (not isinstance(fn, ast.FunctionDef) or fn.decorator_list or writes[fn.name] != 1
                    or len(fn.body) != 1 or not isinstance(fn.body[0], ast.Return)):
                continue
            args = fn.args
            if (len(args.args) != 2 or args.posonlyargs or args.kwonlyargs or args.vararg
                    or args.kwarg or args.defaults or args.args[0].arg != "self"):
                continue
            arg = args.args[1]
            if arg.annotation and not (isinstance(arg.annotation, ast.Name) and arg.annotation.id == "int"):
                continue
            expr = fn.body[0].value
            outer = _rounded(expr)
            call = outer[0] if outer else expr
            if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "min"
                    and not call.keywords and len(call.args) == 2 and isinstance(call.args[1], ast.Name)):
                continue
            name = call.args[1].id
            if (name not in limits or limits[name][1] not in declarations or limits[name][1] >= cls.lineno
                    or writes[name] != 1 or reads[name] != 1):
                continue
            inner = _rounded(call.args[0])
            value = inner[0] if inner else call.args[0]
            if not isinstance(value, ast.Name) or value.id != arg.arg or (inner and outer):
                continue
            rounding = ("input", inner[1]) if inner else ("result", outer[1]) if outer else None
            sites[cls.name, fn.name, arg.arg, name] = fn.body[0].lineno, rounding
    return sites
