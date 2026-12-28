"""Trace simple integer expectations without importing or executing a test."""
from __future__ import annotations

import ast
from collections import Counter, defaultdict
from typing import NamedTuple

from .python_expressions import parse_module, python_binding


class CallEvidence(NamedTuple):
    kind: str
    symbol: str
    line: int
    module: str
    argument: int
    expected: int
    call_line: int


def _integer(node):
    return (isinstance(node, ast.Constant) and type(node.value) is int
            and 0 <= node.value <= 999_999_999)


def _expectation(stmt):
    if isinstance(stmt, ast.Assert):
        expr = stmt.test
        if isinstance(expr, ast.Compare) and len(expr.ops) == 1 and isinstance(expr.ops[0], ast.Eq):
            return expr.left, expr.comparators[0]
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        expr = stmt.value
        if (isinstance(expr.func, ast.Attribute) and expr.func.attr == "assertEqual"
                and isinstance(expr.func.value, ast.Name) and expr.func.value.id == "self"
                and len(expr.args) == 2 and not expr.keywords):
            return expr.args
    return None


def _calls(fn, imports):
    # Track only straight-line assignments. Never carry a receiver across a branch.
    if any(isinstance(n, ast.NamedExpr) for n in ast.walk(fn)):
        return
    instances, results = {}, {}
    for stmt in fn.body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            key, value = stmt.targets[0].id, stmt.value
            instances.pop(key, None)
            results.pop(key, None)
            imports.pop(key, None)
            if isinstance(value, ast.Call) and not value.keywords:
                if isinstance(value.func, ast.Name) and value.func.id in imports and not value.args:
                    instances[key] = imports[value.func.id]
                elif isinstance(value.func, ast.Attribute) and isinstance(value.func.value, ast.Name):
                    results[key] = (value, instances.get(value.func.value.id))
            continue
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            continue
        pair = _expectation(stmt)
        if not pair:
            break
        expr, expected = pair
        if _integer(expr):
            expr, expected = expected, expr
        if not _integer(expected):
            continue
        if isinstance(expr, ast.Name):
            expr, receiver = results.get(expr.id, (None, None))
        elif (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute)
              and isinstance(expr.func.value, ast.Name)):
            receiver = instances.get(expr.func.value.id)
        else:
            continue
        if receiver and not expr.keywords and len(expr.args) == 1 and _integer(expr.args[0]):
            module, owner = receiver
            yield CallEvidence("tested_call", f"{owner}.{expr.func.attr}", stmt.lineno,
                               module, expr.args[0].value, expected.value, expr.lineno)


def tested_calls(raw: str) -> dict[int, list[CallEvidence]]:
    tree = parse_module(raw)
    if not tree:
        return {}
    writes = Counter(python_binding(n) for n in ast.walk(tree))
    if writes["*"]:
        return {}
    imports = {a.asname or a.name: (node.module, a.name)
               for node in tree.body if isinstance(node, ast.ImportFrom) and not node.level and node.module
               for a in node.names if writes[a.asname or a.name] == 1}
    by_test = defaultdict(list)
    for node in tree.body:
        for fn in node.body if isinstance(node, ast.ClassDef) else [node]:
            if isinstance(fn, ast.FunctionDef) and fn.name.startswith("test_"):
                by_test[fn.lineno].extend(_calls(fn, imports.copy()))
    return by_test
