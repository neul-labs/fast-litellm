"""Property-based differential tests comparing Rust SimpleTokenCounter to tiktoken.

Verifies that ``SimpleTokenCounter.count_tokens`` (and ``count_tokens_batch``)
produce the exact same token counts as Python's ``tiktoken`` across arbitrary
Unicode plain text and multiple model encodings.
"""

import pytest

_rust = pytest.importorskip("fast_litellm._rust")
hypothesis = pytest.importorskip("hypothesis")
tiktoken = pytest.importorskip("tiktoken")

from hypothesis import example, given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

SimpleTokenCounter = _rust.SimpleTokenCounter

# Models spanning o200k_base and cl100k_base encodings supported by both
# src/tokens.rs (EncodingCache::model_to_encoding) and tiktoken.
TEST_MODELS = [
    # o200k_base
    "gpt-4o",
    "gpt-4o-mini",
    "o1-mini",
    # cl100k_base
    "gpt-4",
    "gpt-3.5-turbo",
    "text-embedding-ada-002",
]

# Valid UTF-8 Unicode text (excludes lone surrogates, which cannot be encoded as UTF-8).
UNICODE_TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",)),
    max_size=500,
)

_COUNTER = SimpleTokenCounter()
_ENCODINGS = {model: tiktoken.encoding_for_model(model) for model in TEST_MODELS}


def _tiktoken_count(text: str, model: str) -> int:
    """Count tokens with tiktoken matching Rust's encode_with_special_tokens."""
    return len(_ENCODINGS[model].encode(text, allowed_special="all"))


@pytest.mark.parametrize("model", TEST_MODELS)
@given(text=UNICODE_TEXT)
@example(text="")
@example(text="   \t\n\r  ")
@example(text="Hello, world!")
@example(text="🚀🔥👨\u200d👩\u200d👧\u200d👦🎉")
@example(text="你好世界，こんにちは世界，안녕하세요")
@example(text="Café naïve résumé — «quoted»")
@settings(max_examples=100, deadline=None)
def test_count_tokens_matches_tiktoken(model: str, text: str) -> None:
    """Rust SimpleTokenCounter.count_tokens must equal tiktoken on any plain text."""
    rust_count = _COUNTER.count_tokens(text, model)
    expected_count = _tiktoken_count(text, model)
    assert rust_count == expected_count


@pytest.mark.parametrize("model", ["gpt-4o", "gpt-4", "gpt-3.5-turbo"])
@given(texts=st.lists(UNICODE_TEXT, min_size=0, max_size=10))
@example(texts=[])
@example(texts=["", "   ", "Hello, world!", "你好🚀"])
@settings(max_examples=50, deadline=None)
def test_count_tokens_batch_matches_tiktoken(model: str, texts: list[str]) -> None:
    """Rust SimpleTokenCounter.count_tokens_batch must match tiktoken element-wise."""
    rust_counts = _COUNTER.count_tokens_batch(texts, model)
    expected_counts = [_tiktoken_count(t, model) for t in texts]
    assert rust_counts == expected_counts
