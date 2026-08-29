"""Roadmap 3.2 - BM25 sparse vectors and the code-aware tokenizer.

The tokenizer is the part that decides whether lexical search can find
`authenticate_user` at all, so it is tested on the identifier shapes real code
actually contains rather than on prose.
"""

import zlib

import pytest

from app.retrieval.sparse_encoder import (
    SparseVector,
    encode_document,
    encode_query,
    term_id,
    tokenize,
)


# -- tokenizer -------------------------------------------------------------
def test_snake_case_yields_the_whole_name_and_its_parts():
    """All three of these must find the definition, so all three are indexed."""
    assert tokenize("authenticate_user") == ["authenticate_user", "authenticate", "user"]


def test_camel_case_is_split():
    assert tokenize("getUserById") == ["getuserbyid", "get", "user", "by", "id"]


def test_acronyms_stay_whole():
    """`parseHTTPResponse` must not become p, t, t, p."""
    assert tokenize("parseHTTPResponse") == [
        "parsehttpresponse",
        "parse",
        "http",
        "response",
    ]


def test_single_word_is_not_duplicated():
    assert tokenize("login") == ["login"]


def test_punctuation_and_operators_are_dropped():
    assert tokenize("x = (a + b) / 2;") == []


def test_single_characters_are_dropped():
    """One-letter terms match everything and inflate every vector."""
    assert tokenize("a b cd") == ["cd"]


def test_realistic_signature():
    assert tokenize("def get_user(self, username: str) -> dict | None:") == [
        "def",
        "get_user",
        "get",
        "user",
        "self",
        "username",
        "str",
        "dict",
        "none",
    ]


def test_duplicates_are_kept_because_bm25_counts_them():
    assert tokenize("user user") == ["user", "user"]


def test_tokenizing_is_case_insensitive():
    assert tokenize("Login") == tokenize("login") == ["login"]


# -- term ids --------------------------------------------------------------
def test_term_id_is_stable_and_process_independent():
    """`hash()` is salted per process, which would break ids between runs."""
    assert term_id("authenticate_user") == zlib.crc32(b"authenticate_user")
    assert term_id("login") == term_id("login")


def test_term_ids_fit_qdrant_unsigned_32_bit_indices():
    for term in ("login", "authenticate_user", "UserRepository", "x" * 200):
        assert 0 <= term_id(term) < 2**32


# -- document weighting ----------------------------------------------------
def test_empty_text_yields_an_empty_vector():
    vector = encode_document("")
    assert vector == SparseVector()
    assert not vector
    assert len(vector) == 0


def test_text_with_no_indexable_terms_yields_an_empty_vector():
    assert not encode_document("{ } ( ) ;")


def test_indices_are_sorted_and_unique():
    vector = encode_document("def login(user): return authenticate_user(user)")
    assert list(vector.indices) == sorted(vector.indices)
    assert len(set(vector.indices)) == len(vector.indices)
    assert len(vector.indices) == len(vector.values)


def test_repeated_terms_saturate_rather_than_scaling_linearly():
    """BM25's k1 term: the tenth mention of a word is worth far less than the first."""
    once = _weight(encode_document("login"), "login")
    ten = _weight(encode_document(" ".join(["login"] * 10)), "login")
    assert ten > once
    assert ten < 10 * once


def test_longer_documents_are_normalised_down():
    """Otherwise a long file outranks a precise function on term count alone."""
    short = _weight(encode_document("login"), "login")
    padded = "login " + " ".join(f"filler_{n}" for n in range(300))
    assert _weight(encode_document(padded), "login") < short


def test_average_length_can_be_overridden_per_call():
    text = "login " + " ".join(f"filler_{n}" for n in range(50))
    assert _weight(encode_document(text, average_length=10.0), "login") < _weight(
        encode_document(text, average_length=1000.0), "login"
    )


def test_document_weights_carry_no_idf():
    """IDF is Qdrant's job; a rare and a common term weigh the same here.

    If this ever fails, IDF is being applied twice - once in these weights and
    once by the collection modifier - and ranking will be quietly wrong.
    """
    vector = encode_document("self authenticate_user")
    assert _weight(vector, "self") == pytest.approx(_weight(vector, "authenticate_user"))


# -- query encoding --------------------------------------------------------
def test_query_terms_all_weigh_one():
    vector = encode_query("where is authenticate_user implemented")
    assert set(vector.values) == {1.0}


def test_repeating_a_word_in_a_question_does_not_amplify_it():
    assert len(encode_query("user user user")) == len(encode_query("user"))


def test_query_and_document_agree_on_term_ids():
    """The two sides must hash identically or nothing ever matches."""
    document = encode_document("def authenticate_user(username, password): ...")
    query = encode_query("authenticate_user")
    assert set(query.indices) <= set(document.indices)


def test_empty_query_yields_a_falsy_vector():
    assert not encode_query("   ")


def _weight(vector: SparseVector, term: str) -> float:
    index = vector.indices.index(term_id(term))
    return vector.values[index]
