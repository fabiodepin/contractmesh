"""Local lexical evidence for Markdown search. Never creates a rule binding."""
from __future__ import annotations

import re
import unicodedata

from .spec_extraction import visible_lines


def body_terms(text: str) -> set[str]:
    folded = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in folded if not unicodedata.combining(c))
    return {t for t in re.findall(r"[^\W_]+", plain) if 3 <= len(t) <= 64 and not t.isdigit()}


def _lines(text: str):
    for _, line in visible_lines(text):
        if line.startswith("#"):
            continue
        # A table's first cell often names the concept defined by that row.
        label, sep, _ = line.lstrip("|").partition("|")
        yield line, body_terms(line), body_terms(label) if sep else set()


_DOC_LINK = re.compile(r"\]\(\s*<?[^)\s]+\.md(?:[?#][^)\s]*)?>?\s*\)", re.I)


def index_body(text: str, *, basename: str = "") -> dict[str, str]:
    """Keep unique words in the local index, not in exported metadata."""
    words, labels = set(), set()
    directory = basename.casefold() in {"readme.md", "index.md", "summary.md"}
    for line, terms, first_cell in _lines(text):
        words.update(terms)
        # A directory row points to a definition elsewhere. Preserve ordinary
        # prose matches and real definitions even in a mixed-purpose README.
        if directory and first_cell and _DOC_LINK.search(line):
            continue
        labels.update(first_cell)
    return {"body_terms": " ".join(sorted(words)), "table_labels": " ".join(sorted(labels))}


def body_match(local: dict, query: set[str]) -> tuple[set[str], set[str]]:
    if not query or not local.get("body_terms"):
        return set(), set()
    matched = query.intersection(local["body_terms"].split())
    labels = matched.intersection(local.get("table_labels", "").split()) if matched else set()
    return matched, labels


def best_line(text: str, terms: set[str]) -> tuple[int, str]:
    """Prefer a row defining the term over a passing reference elsewhere."""
    best = 0
    excerpt = ""
    for line, words, labels in _lines(text):
        matches = terms & words
        if matches:
            score = len(matches) + 3 * len(terms & labels)
            if score > best:
                best, excerpt = score, line
    return best, excerpt
