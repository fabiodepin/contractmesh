"""Local retrieval vocabulary from documented, resolved declarations."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .build_code_anchors import JAVA_CLASS_RE
from .markdown_search import body_terms, fold_text
from .source_mask import mask_source

_OPENAPI = "io.swagger.v3.oas.annotations."
_ANNOTATIONS = {_OPENAPI + "tags.Tag", _OPENAPI + "media.Schema"}
_IMPORT = re.compile(r"\bimport\s+([\w.]+(?:\.\*)?)\s*;")
_FIELD = re.compile(r"(?:^|,)\s*(name|title|description)\s*=([^,]*)")
_LITERAL = re.compile(r'\s*"((?:[^"\\\n]|\\.){1,512})"\s*')


def label_key(text: str) -> str:
    """Compare whole labels, including word order, without storing raw annotations."""
    normalized = " ".join(fold_text(text).split())
    return hashlib.sha256(normalized.encode()).hexdigest()


def _annotations(code: str, end: int):
    """Walk only the contiguous annotation list immediately before a type."""
    while end:
        while end and code[end - 1].isspace():
            end -= 1
        stop = end
        if end and code[end - 1] == ")":
            depth = 1
            end -= 1
            while end and depth:
                end -= 1
                depth += (code[end] == ")") - (code[end] == "(")
            if depth:
                return
        start = code.rfind("@", 0, end)
        if start < 0 or not re.fullmatch(r"@[\w.]+\s*", code[start:end]):
            return
        if stop > end:
            yield code[start + 1:end].strip(), end + 1, stop - 1
        end = start


def _fields(raw: str, code: str, end: int, names: set[str]):
    for name, start, stop in _annotations(code, end):
        if name not in names:
            continue
        # Delimit arguments in masked code (even commas inside strings are
        # masked). Do not interpret nested annotations, expressions or examples.
        args = code[start:stop]
        if "(" in args:
            continue
        for match in _FIELD.finditer(args):
            value = _LITERAL.fullmatch(raw[start + match.start(2):start + match.end(2)])
            if value:
                terms = body_terms(value[1])
                if len(terms) >= 2:
                    label = label_key(value[1]) if match[1] in {"name", "title"} else None
                    yield " ".join(sorted(terms)), label


def index_declaration_terms(workspace: Path, docs: list[dict], local_docs: list[dict]) -> None:
    """Index each linked Java file once, including anchors found via the reserve."""
    linked = {aid for d in docs if d["kind"] == "contract" for aid in d.get("code_anchors", [])}
    files = {}
    for doc in docs:
        if (doc["id"] in linked and doc.get("declaration_form") == "top_level"
                and doc["path"].endswith(".java")):
            files.setdefault(doc["path"], {})[doc["symbol"], doc["line_start"]] = doc["id"]
    local = {d["id"]: d for d in local_docs}
    for path, anchors in files.items():
        raw = (workspace / path).read_text(encoding="utf-8", errors="replace")
        if _OPENAPI not in raw:
            continue
        code = mask_source(path, raw)
        imports = set(_IMPORT.findall(code))
        names = _ANNOTATIONS | {a.rsplit(".", 1)[1] for a in _ANNOTATIONS
                                if a in imports or a.rsplit(".", 1)[0] + ".*" in imports}
        for decl in JAVA_CLASS_RE.finditer(code):
            aid = anchors.get((decl[2], code.count("\n", 0, decl.start(2)) + 1))
            if aid:
                fields = list(_fields(raw, code, decl.start(), names))
                if fields:
                    local[aid]["declaration_terms"] = sorted({terms for terms, _ in fields})
                    labels = {key for _, key in fields if key}
                    if labels:
                        local[aid]["declaration_label_keys"] = sorted(labels)
