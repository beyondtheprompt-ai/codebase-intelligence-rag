"""Roadmap 3.2 - BM25 sparse vectors, tokenized for code rather than prose.

Dense retrieval is good at "how does login work" and bad at
`authenticate_user`. Embeddings blur exact identifiers, which is precisely what a
developer searches for most often. This module supplies the other half.

**Why not an off-the-shelf BM25 encoder.** The obvious candidates tokenize
English: they apply stopword lists and Porter/Snowball stemming, which turns
`parses` into `pars` and treats `authenticate_user` as an unknown blob. Code
needs the opposite treatment - identifiers must survive whole *and* be split, so
that searching `authenticate_user`, `authenticate` or `user` all hit the
definition. That is a dozen lines of tokenizer, and writing it avoids adding an
ONNX runtime to a project whose dependencies must all ship prebuilt wheels.

**Where IDF lives.** Not here. Document vectors carry only the term-frequency
half of BM25; Qdrant's collection-level `Modifier.IDF` supplies the rest at query
time from its own statistics. That means there are no corpus counts to persist,
recompute, or let drift out of sync with the index - the failure mode that a
separate lexical index would have brought with it (CLAUDE.md review rule 2).
"""

from __future__ import annotations

import re
import zlib
from collections import Counter
from dataclasses import dataclass

from app.config import get_settings

settings = get_settings()

#: Identifier-ish runs. Punctuation and operators are not evidence.
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+")

#: One camelCase / PascalCase / SCREAMING_CASE segment. The first branch keeps
#: acronyms together, so `parseHTTPResponse` yields `parse`, `HTTP`, `Response`
#: rather than `parse`, `H`, `T`, `T`, `P`, `Response`.
_SEGMENT = re.compile(r"[A-Z]+(?![a-z])|[A-Z][a-z0-9]*|[a-z0-9]+")

#: Single characters carry no retrieval signal and inflate every vector.
_MIN_TERM_LENGTH = 2


@dataclass(frozen=True)
class SparseVector:
    """Term ids and their weights. Deliberately free of any vector-store type."""

    indices: tuple[int, ...] = ()
    values: tuple[float, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.indices)

    def __len__(self) -> int:
        return len(self.indices)


def term_id(term: str) -> int:
    """Stable 32-bit id for a term.

    Hashed rather than kept in a vocabulary: a vocabulary would be state that has
    to be persisted alongside the index and stay consistent with it forever.
    CRC32 is used instead of `hash()` because `hash()` is salted per process, so
    ids would change between the ingestion run and the query that follows it.
    """
    return zlib.crc32(term.encode("utf-8"))


def _segments(raw: str) -> list[str]:
    """Split one identifier into its parts: `get_userByID` -> get, user, By, ID."""
    parts: list[str] = []
    for piece in raw.split("_"):
        if piece:
            parts.extend(_SEGMENT.findall(piece))
    return parts


def tokenize(text: str) -> list[str]:
    """Terms for one piece of text, keeping duplicates - BM25 needs the counts.

    Each identifier contributes both its whole form and its parts, so
    `authenticate_user` is findable by the exact name and by either word. No
    stopword list: `self`, `def` and `return` appear in nearly every chunk, so
    IDF drives their weight to almost nothing on its own.
    """
    terms: list[str] = []
    for raw in _WORD.findall(text):
        whole = raw.lower()
        if len(whole) >= _MIN_TERM_LENGTH:
            terms.append(whole)

        segments = _segments(raw)
        if len(segments) > 1:
            terms.extend(
                segment.lower() for segment in segments if len(segment) >= _MIN_TERM_LENGTH
            )
    return terms


def _to_vector(weights: dict[str, float]) -> SparseVector:
    if not weights:
        return SparseVector()
    items = sorted((term_id(term), weight) for term, weight in weights.items())
    return SparseVector(
        indices=tuple(index for index, _ in items),
        values=tuple(weight for _, weight in items),
    )


def encode_document(
    text: str,
    *,
    symbol: str | None = None,
    average_length: float | None = None,
) -> SparseVector:
    """BM25 term weights for one chunk, without the IDF factor.

    `symbol` is the chunk's own qualified name, and passing it matters more than
    it looks. Plain BM25 scores the function that *defines* `authenticate_user`
    and the function that merely *calls* it identically - and length
    normalisation then hands the win to whichever is shorter, which is usually
    the caller. Treating the symbol as a boosted field is the standard fix
    (it is what a title field does in document search) and is what makes
    *"where is X implemented?"* land on the definition.

    The boost is added to term *frequency*, not to the final weight, so it still
    passes through k1 saturation and cannot run away. It also deliberately does
    not change the document length used for normalisation - the chunk did not get
    any longer.

    `average_length` is a fixed configured value rather than a statistic measured
    over the corpus. Measuring it would mean either a second pass over every
    repository or weights that shift depending on which batch a chunk landed in -
    and BM25's length normalisation is not sensitive enough for the difference to
    matter. Encoding therefore stays a pure function of its arguments.
    """
    terms = tokenize(text)
    if not terms:
        return SparseVector()

    frequencies: Counter[str] = Counter(terms)
    document_length = len(terms)
    if symbol:
        for term in dict.fromkeys(tokenize(symbol)):
            frequencies[term] += settings.bm25_symbol_boost

    k1 = settings.bm25_k1
    b = settings.bm25_b
    avg_length = average_length or settings.bm25_average_length
    length_norm = k1 * (1 - b + b * document_length / avg_length)

    return _to_vector(
        {
            term: frequency * (k1 + 1) / (frequency + length_norm)
            for term, frequency in frequencies.items()
        }
    )


def encode_query(text: str) -> SparseVector:
    """Query side of BM25: one unit of weight per distinct term.

    Distinct, not counted - repeating a word in a question should not let it
    dominate the score. Qdrant multiplies each of these by the term's IDF.
    """
    return _to_vector(dict.fromkeys(tokenize(text), 1.0))
