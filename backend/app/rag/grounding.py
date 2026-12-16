"""Conservative relevance checks before cited answer generation."""

from __future__ import annotations

import re

from app.rag.retrieval import RetrievedChunk

COMMON_TERMS = frozenset({
    "a", "about", "an", "and", "are", "can", "code", "created", "does", "do", "file",
    "files", "for", "from", "how", "in", "included", "is", "it", "of", "on",
    "repository", "source", "the", "this", "to", "under", "use", "used", "what",
    "where", "which", "with", "describe", "explain", "overview", "purpose", "package", "project",
})


def has_direct_evidence(question: str, context: list[RetrievedChunk]) -> bool:
    """Require specific question terms in indexed paths or text, not merely any hit."""
    if not context:
        return False
    anchors = list(dict.fromkeys(
        term.lower() for term in re.findall(r"[A-Za-z][A-Za-z0-9_]*", question)
        if len(term) >= 3 and term.lower() not in COMMON_TERMS
    ))
    if not anchors:
        return False
    source_terms = set(re.findall(
        r"[a-z][a-z0-9_]*", " ".join(f"{chunk.path} {chunk.text}" for chunk in context).lower(),
    ))
    matches = sum(term in source_terms for term in anchors)
    return matches >= min(2, len(anchors))


TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
SYMBOL = r"[A-Za-z_][A-Za-z0-9_]*"
GENERIC_NAMES = COMMON_TERMS | {"function", "method", "class", "works", "return", "handle"}


def requested_symbols(question: str) -> tuple[str, ...]:
    # Ignore filenames and paths when recognizing explicitly named code symbols.
    text = re.sub(r"[\w./-]+/\S+|\b\w+\.(?:py|js|ts|go|java|rs|rb|cpp|md|toml)\b", "", question)
    terms = [
        word for word in TOKEN.findall(text)
        if "_" in word or (len(word) > 2 and not word.isupper() and any(c.isupper() for c in word[1:]))
    ]
    terms.extend(re.findall(rf"(?:\b{SYMBOL}\.)+({SYMBOL})\b", text))
    named = re.findall(
        rf"\b(?:function|method|class)\s+({SYMBOL})\b|\b({SYMBOL})\s+(?:function|method|class)\b",
        text, re.IGNORECASE,
    )
    terms.extend(left or right for left, right in named)
    if match := re.search(rf"\bcompare\s+({SYMBOL})\s+(?:and|with|to)\s+({SYMBOL})", text, re.IGNORECASE):
        terms.extend(match.groups())
    tokens = (
        term for term in terms if term and term.casefold() not in GENERIC_NAMES
    )
    return tuple(dict.fromkeys(tokens))[:8]


def is_comparison(question: str) -> bool:
    """Apply the extra answer check to explicit comparisons of named code entities."""
    return len(requested_symbols(question)) > 1 and bool(
        re.search(r"\b(?:compare|difference|differ|versus|vs)\b", question, re.IGNORECASE)
    )
