"""Static checks for small, source-local Python expressions."""
from __future__ import annotations

import ast
from collections import Counter, defaultdict
from typing import Literal, NamedTuple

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


class LimitReturn(NamedTuple):
    line: int
    argument: str
    name: str
    kind: Literal["clamp", "direct", "unsupported"] = "clamp"
    rounding: tuple[str, int] | None = None


def _limit_return(fn: ast.FunctionDef, original: LimitReturn | None) -> LimitReturn | None:
    """A direct return is meaningful only for the original capped argument."""
    args = fn.args
    if (fn.decorator_list or len(args.args) != 2 or args.posonlyargs or args.kwonlyargs
            or args.vararg or args.kwarg or args.defaults or args.args[0].arg != "self"):
        return None
    arg = args.args[1]
    if arg.arg == "self" or (original and arg.arg != original.argument):
        return None
    if arg.annotation and not (isinstance(arg.annotation, ast.Name) and arg.annotation.id == "int"):
        return None
    body = fn.body[1:] if ast.get_docstring(fn, clean=False) is not None else fn.body
    if len(body) != 1 or not isinstance(body[0], ast.Return):
        return None
    line, expr = body[0].lineno, body[0].value
    if original and isinstance(expr, ast.Name) and expr.id == arg.arg:
        return LimitReturn(line, arg.arg, original.name, kind="direct")

    outer = _rounded(expr)
    call = outer[0] if outer else expr
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "min"
            and not call.keywords and len(call.args) == 2):
        return None
    value, bound = call.args
    if isinstance(bound, ast.Name) and bound.id == arg.arg:
        value, bound = bound, value
    if not isinstance(bound, ast.Name):
        return None
    inner = _rounded(value)
    value = inner[0] if inner else value
    if not isinstance(value, ast.Name) or value.id != arg.arg or (inner and outer):
        return None
    rounding = ("input", inner[1]) if inner else ("result", outer[1]) if outer else None
    return LimitReturn(line, arg.arg, bound.id, rounding=rounding)


def limit_returns(
    text: str, limits: dict, originals: dict[tuple[str, str], LimitReturn] | None = None,
) -> dict[tuple[str, str], LimitReturn]:
    """Index single-use module clamps, or match their replacements by class and method."""
    tree = parse_module(text)
    if not tree:
        return {}
    writes = Counter(python_binding(n) for n in ast.walk(tree))
    if writes["*"] or writes["min"] or writes["__builtins__"]:
        return {}
    reads = Counter(n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load))
    declarations = defaultdict(list)
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        elif isinstance(node, ast.AnnAssign):
            target = node.target
        else:
            continue
        if isinstance(target, ast.Name) and node.value is not None:
            declarations[target.id].append(node.lineno)
    # The literal reader already resolves consecutive module assignments.
    # Require that effective line and exclude any additional, non-module binding.
    bound = {name: lines[-1] for name, lines in declarations.items()
             if name in limits and limits[name][1] == lines[-1] and writes[name] == len(lines)}
    sites = {}
    for cls in tree.body:
        if not isinstance(cls, ast.ClassDef) or writes[cls.name] != 1 or cls.decorator_list:
            continue
        members = Counter(python_binding(n) for n in ast.walk(cls))
        for fn in cls.body:
            if not isinstance(fn, ast.FunctionDef) or members[fn.name] != 1:
                continue
            key = cls.name, fn.name
            original = originals.get(key) if originals is not None else None
            if originals is not None and not original:
                continue
            site = _limit_return(fn, original)
            if site and site.name in bound and bound[site.name] < cls.lineno:
                # Another method may now read the constant without changing this clamp.
                preserved = original and site.kind == "clamp" and not site.rounding
                expected_reads = 0 if site.kind == "direct" else 1
                if ((not original or site.name == original.name)
                        and (preserved or reads[site.name] == expected_reads)):
                    sites[key] = site
                    continue
            if original:
                # Keep a citation even when we cannot model the new expression.
                line = next((s.lineno for s in fn.body if isinstance(s, ast.Return)), fn.lineno)
                sites[key] = original._replace(line=line, kind="unsupported")
    return sites
