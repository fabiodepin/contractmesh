"""Local lexical evidence for Markdown search. Never creates a rule binding."""
from __future__ import annotations

import re
import unicodedata
from collections import deque

from .spec_extraction import visible_lines


def _fold(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in folded if not unicodedata.combining(c))


def body_terms(text: str) -> set[str]:
    return {t for t in re.findall(r"[^\W_]+", _fold(text)) if 3 <= len(t) <= 64 and not t.isdigit()}


def _lines(text: str):
    for _, line in visible_lines(text):
        if line.startswith("#"):
            continue
        # A table's first cell often names the concept defined by that row.
        label, sep, _ = line.lstrip("|").partition("|")
        yield line, body_terms(line), body_terms(label) if sep else set()


_DOC_LINK = re.compile(r"\]\(\s*<?[^)\s]+\.md(?:[?#][^)\s]*)?>?\s*\)", re.I)
_DIRECTORIES = {"readme.md", "index.md", "summary.md"}


def index_body(text: str, *, basename: str = "") -> dict[str, str]:
    """Keep unique words in the local index, not in exported metadata."""
    words, labels = set(), set()
    directory = basename.casefold() in _DIRECTORIES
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


_WORD_OR_BREAK = re.compile(r"(?P<boundary>\||[.!?;](?=\s))|(?:[^\W_]|[\u0300-\u036f])+")


def _proximity(line: str, matches: set[str], query_size: int) -> tuple[int, str]:
    """Best group of distinct terms in four words, in either order. Never sum repeats."""
    recent = deque(maxlen=3)
    best, excerpt = 0, line
    for token in _WORD_OR_BREAK.finditer(line):
        if token.lastgroup == "boundary":
            recent.clear()
            continue
        word = _fold(token[0])
        if word in matches:
            seen = {word}
            for distance, (other, start) in enumerate(reversed(recent), 1):
                if other not in matches or other in seen:
                    continue
                seen.add(other)
                gaps = distance + 1 - len(seen)
                # A complete match scores 2–6. Scale partial groups by coverage.
                strength = (3 - gaps) * 2 if len(seen) == query_size else max(
                    1, (3 - gaps) * len(seen) // query_size
                )
                if strength > best:
                    best = strength
                    # Keep the evidence visible in a 200-character snippet.
                    excerpt = line if token.end() <= 197 else line[max(0, start - 48):]
        recent.append((word, token.start()))
    return best, excerpt


def best_line(
    text: str, terms: set[str], *, basename: str = "", query_size: int = 0
) -> tuple[int, int, str]:
    """Resolve ties on proximity with word coverage and table definitions."""
    best = (0, 0)
    excerpt = ""
    directory = basename.casefold() in _DIRECTORIES
    for line, words, labels in _lines(text):
        matches = terms & words
        if matches:
            navigation = directory and _DOC_LINK.search(line)
            nearby = 0
            if len(matches) >= 2 and not navigation:
                nearby, line = _proximity(line, matches, query_size or len(terms))
            score = (nearby, len(matches) + (0 if navigation else 3 * len(terms & labels)))
            if score > best:
                best, excerpt = score, line
    return best[0], best[1], excerpt
