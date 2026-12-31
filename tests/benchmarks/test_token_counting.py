"""Benchmarks comparing SimpleTokenCounter against tiktoken (issue #118).

Compares plain-text tokenization for ``gpt-4o`` (``o200k_base``) and ``gpt-4``
(``cl100k_base``) across 1 KB (1,024-byte) and 100 KB (102,400-byte)
deterministic ASCII payloads, for single-text and batched calls (batch sizes
1, 100, and 1,000):

- Single text: ``SimpleTokenCounter().count_tokens(text, model)`` vs
  ``len(enc.encode(text, allowed_special="all"))``.
- Batch: ``SimpleTokenCounter().count_tokens_batch(texts, model)`` vs
  ``enc.encode_batch(texts, allowed_special="all")``.

API comparability notes:
- Both single and batch calls use ``allowed_special="all"`` semantics to match
  ``SimpleTokenCounter``'s ``tiktoken-rs`` ``encode_with_special_tokens`` path.
- For batches, ``tiktoken.Encoding.encode_batch`` uses its default threaded
  execution (``num_threads=8``) and returns ``list[list[int]]`` token IDs,
  whereas ``SimpleTokenCounter.count_tokens_batch`` runs serially in Rust and
  returns ``list[int]`` token counts only.
- Inputs are deterministic ASCII strings built outside timed operations. Both
  counters are warmed up and count/output equivalence is asserted before
  measurement, with bounded repetitions for large payloads.
"""

from __future__ import annotations

from typing import Any

import pytest

_rust = pytest.importorskip("fast_litellm._rust")
tiktoken = pytest.importorskip("tiktoken")

SimpleTokenCounter = _rust.SimpleTokenCounter

pytestmark = pytest.mark.benchmark

ONE_KB = 1_024
HUNDRED_KB = 100 * ONE_KB

MODELS = ("gpt-4o", "gpt-4")
EXPECTED_ENCODINGS = {
    "gpt-4o": "o200k_base",
    "gpt-4": "cl100k_base",
}
TEXT_SIZES = (
    ("1kb", ONE_KB),
    ("100kb", HUNDRED_KB),
)
BATCH_SIZES = (1, 100, 1_000)

_BASE_PARAGRAPH = (
    "Fast LiteLLM accelerates plain-text token counting with tiktoken-rs while "
    "preserving model encoding selection across gpt-4o (o200k_base) and gpt-4 "
    "(cl100k_base). Benchmarks compare deterministic ASCII payloads of 1 KB and "
    "100 KB across single and batched inputs with counts verified before timing. "
)


def _build_ascii_text(size_bytes: int, index: int = 0) -> str:
    """Build a deterministic ASCII string of exactly ``size_bytes`` bytes."""
    prefix = f"sample-{index:04d}: "
    if size_bytes <= len(prefix):
        text = prefix[:size_bytes]
    else:
        body_len = size_bytes - len(prefix)
        offset = (index * 17) % len(_BASE_PARAGRAPH)
        rotated = _BASE_PARAGRAPH[offset:] + _BASE_PARAGRAPH[:offset]
        repeats = (body_len // len(rotated)) + 1
        text = prefix + (rotated * repeats)[:body_len]
    assert len(text) == size_bytes
    assert text.isascii()
    return text


def _pedantic_schedule(total_bytes: int) -> tuple[int, int, int]:
    """Return bounded ``(rounds, iterations, warmup_rounds)`` for payload size."""
    if total_bytes <= ONE_KB:
        return (25, 5, 1)
    if total_bytes <= HUNDRED_KB:
        return (10, 1, 1)
    if total_bytes <= 1_024 * ONE_KB:
        return (5, 1, 1)
    return (3, 1, 0)


@pytest.fixture(scope="module")
def token_counters() -> tuple[Any, dict[str, Any]]:
    """Create and warm both SimpleTokenCounter and tiktoken encodings."""
    counter = SimpleTokenCounter()
    encodings: dict[str, Any] = {}
    warmup_text = _build_ascii_text(ONE_KB, index=0)

    for model in MODELS:
        enc = tiktoken.encoding_for_model(model)
        assert enc.name == EXPECTED_ENCODINGS[model]
        encodings[model] = enc

        # Warm BPE tables, caches, and tiktoken batch threads outside timing.
        rust_single = counter.count_tokens(warmup_text, model)
        tiktoken_single = len(enc.encode(warmup_text, allowed_special="all"))
        assert rust_single == tiktoken_single

        rust_batch = counter.count_tokens_batch([warmup_text], model)
        tiktoken_batch = enc.encode_batch([warmup_text], allowed_special="all")
        assert rust_batch == [len(tokens) for tokens in tiktoken_batch]

    return counter, encodings


@pytest.fixture(scope="module")
def ascii_text_pools() -> dict[int, list[str]]:
    """Lazily cache deterministic ASCII text pools keyed by byte length."""
    return {}


@pytest.fixture(scope="module")
def verified_counts() -> dict[tuple[str, str, int, int], Any]:
    """Cache pre-timing verified counts per (kind, model, size_bytes, batch_size)."""
    return {}


def _get_texts(
    pools: dict[int, list[str]],
    size_bytes: int,
    batch_size: int,
) -> list[str]:
    """Return ``batch_size`` deterministic ASCII strings of ``size_bytes`` bytes."""
    pool = pools.get(size_bytes)
    if pool is None or len(pool) < batch_size:
        start = 0 if pool is None else len(pool)
        if pool is None:
            pool = []
            pools[size_bytes] = pool
        pool.extend(
            _build_ascii_text(size_bytes, idx) for idx in range(start, batch_size)
        )
    return pool[:batch_size]


def _verify_single_equivalence(
    verified: dict[tuple[str, str, int, int], Any],
    counter: Any,
    enc: Any,
    text: str,
    model: str,
    size_bytes: int,
) -> int:
    """Assert single-text count and output equivalence before measurement."""
    key = ("single", model, size_bytes, 1)
    if key not in verified:
        rust_count = counter.count_tokens(text, model)
        tiktoken_tokens = enc.encode(text, allowed_special="all")
        tiktoken_count = len(tiktoken_tokens)
        assert isinstance(rust_count, int)
        assert isinstance(tiktoken_tokens, list)
        assert rust_count > 0
        assert rust_count == tiktoken_count
        assert isinstance(tiktoken_tokens[0], int)
        verified[key] = rust_count
    return verified[key]


def _verify_batch_equivalence(
    verified: dict[tuple[str, str, int, int], Any],
    counter: Any,
    enc: Any,
    texts: list[str],
    model: str,
    size_bytes: int,
    batch_size: int,
) -> list[int]:
    """Assert batch count and output equivalence before measurement."""
    key = ("batch", model, size_bytes, batch_size)
    if key not in verified:
        rust_counts = counter.count_tokens_batch(texts, model)
        tiktoken_batches = enc.encode_batch(texts, allowed_special="all")
        tiktoken_counts = [len(tokens) for tokens in tiktoken_batches]
        assert isinstance(rust_counts, list)
        assert isinstance(tiktoken_batches, list)
        assert len(rust_counts) == batch_size
        assert len(tiktoken_batches) == batch_size
        assert all(isinstance(c, int) and c > 0 for c in rust_counts)
        assert all(isinstance(tokens, list) for tokens in tiktoken_batches)
        assert rust_counts == tiktoken_counts
        assert isinstance(tiktoken_batches[0][0], int)
        verified[key] = rust_counts
    return verified[key]


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize(
    ("size_label", "size_bytes"),
    TEXT_SIZES,
    ids=["1kb", "100kb"],
)
def test_single_simple_token_counter_count_tokens(
    benchmark: Any,
    token_counters: tuple[Any, dict[str, Any]],
    ascii_text_pools: dict[int, list[str]],
    verified_counts: dict[tuple[str, str, int, int], Any],
    model: str,
    size_label: str,
    size_bytes: int,
) -> None:
    """Benchmark SimpleTokenCounter().count_tokens(text, model)."""
    counter, encodings = token_counters
    enc = encodings[model]
    text = _get_texts(ascii_text_pools, size_bytes, 1)[0]

    expected_count = _verify_single_equivalence(
        verified_counts,
        counter,
        enc,
        text,
        model,
        size_bytes,
    )

    rounds, iterations, warmup_rounds = _pedantic_schedule(size_bytes)
    benchmark.group = f"single:{model}:{size_label}"
    metadata = {
        "api": "SimpleTokenCounter.count_tokens",
        "model": model,
        "encoding": enc.name,
        "text_bytes": size_bytes,
        "token_count": expected_count,
        "return_type": "int",
        "execution": "serial_rust",
    }
    benchmark.extra_info.update(metadata)

    measured = benchmark.pedantic(
        counter.count_tokens,
        args=(text, model),
        rounds=rounds,
        iterations=iterations,
        warmup_rounds=warmup_rounds,
    )
    assert measured == expected_count


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize(
    ("size_label", "size_bytes"),
    TEXT_SIZES,
    ids=["1kb", "100kb"],
)
def test_single_tiktoken_len_encode(
    benchmark: Any,
    token_counters: tuple[Any, dict[str, Any]],
    ascii_text_pools: dict[int, list[str]],
    verified_counts: dict[tuple[str, str, int, int], Any],
    model: str,
    size_label: str,
    size_bytes: int,
) -> None:
    """Benchmark len(enc.encode(text, allowed_special="all"))."""
    counter, encodings = token_counters
    enc = encodings[model]
    text = _get_texts(ascii_text_pools, size_bytes, 1)[0]

    expected_count = _verify_single_equivalence(
        verified_counts,
        counter,
        enc,
        text,
        model,
        size_bytes,
    )

    rounds, iterations, warmup_rounds = _pedantic_schedule(size_bytes)
    benchmark.group = f"single:{model}:{size_label}"
    metadata = {
        "api": 'len(tiktoken.Encoding.encode(..., allowed_special="all"))',
        "model": model,
        "encoding": enc.name,
        "text_bytes": size_bytes,
        "token_count": expected_count,
        "return_type": "int (from list[int] token IDs)",
        "execution": "serial_tiktoken",
    }
    benchmark.extra_info.update(metadata)

    def _count_with_tiktoken() -> int:
        return len(enc.encode(text, allowed_special="all"))

    measured = benchmark.pedantic(
        _count_with_tiktoken,
        rounds=rounds,
        iterations=iterations,
        warmup_rounds=warmup_rounds,
    )
    assert measured == expected_count


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize(
    ("size_label", "size_bytes"),
    TEXT_SIZES,
    ids=["1kb", "100kb"],
)
@pytest.mark.parametrize(
    "batch_size",
    BATCH_SIZES,
    ids=["batch1", "batch100", "batch1000"],
)
def test_batch_simple_token_counter_count_tokens_batch(
    benchmark: Any,
    token_counters: tuple[Any, dict[str, Any]],
    ascii_text_pools: dict[int, list[str]],
    verified_counts: dict[tuple[str, str, int, int], Any],
    model: str,
    size_label: str,
    size_bytes: int,
    batch_size: int,
) -> None:
    """Benchmark SimpleTokenCounter().count_tokens_batch(texts, model) (serial Rust)."""
    counter, encodings = token_counters
    enc = encodings[model]
    texts = _get_texts(ascii_text_pools, size_bytes, batch_size)

    expected_counts = _verify_batch_equivalence(
        verified_counts,
        counter,
        enc,
        texts,
        model,
        size_bytes,
        batch_size,
    )

    rounds, iterations, warmup_rounds = _pedantic_schedule(size_bytes * batch_size)
    benchmark.group = f"batch:{model}:{size_label}:n{batch_size}"
    metadata = {
        "api": "SimpleTokenCounter.count_tokens_batch",
        "model": model,
        "encoding": enc.name,
        "text_bytes": size_bytes,
        "batch_size": batch_size,
        "total_tokens": sum(expected_counts),
        "return_type": "list[int] (counts only)",
        "execution": "serial_rust",
    }
    benchmark.extra_info.update(metadata)

    measured = benchmark.pedantic(
        counter.count_tokens_batch,
        args=(texts, model),
        rounds=rounds,
        iterations=iterations,
        warmup_rounds=warmup_rounds,
    )
    assert measured == expected_counts


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize(
    ("size_label", "size_bytes"),
    TEXT_SIZES,
    ids=["1kb", "100kb"],
)
@pytest.mark.parametrize(
    "batch_size",
    BATCH_SIZES,
    ids=["batch1", "batch100", "batch1000"],
)
def test_batch_tiktoken_encode_batch(
    benchmark: Any,
    token_counters: tuple[Any, dict[str, Any]],
    ascii_text_pools: dict[int, list[str]],
    verified_counts: dict[tuple[str, str, int, int], Any],
    model: str,
    size_label: str,
    size_bytes: int,
    batch_size: int,
) -> None:
    """Benchmark tiktoken enc.encode_batch (default threaded, token-ID lists)."""
    counter, encodings = token_counters
    enc = encodings[model]
    texts = _get_texts(ascii_text_pools, size_bytes, batch_size)

    expected_counts = _verify_batch_equivalence(
        verified_counts,
        counter,
        enc,
        texts,
        model,
        size_bytes,
        batch_size,
    )

    rounds, iterations, warmup_rounds = _pedantic_schedule(size_bytes * batch_size)
    benchmark.group = f"batch:{model}:{size_label}:n{batch_size}"
    metadata = {
        "api": 'tiktoken.Encoding.encode_batch(..., allowed_special="all")',
        "model": model,
        "encoding": enc.name,
        "text_bytes": size_bytes,
        "batch_size": batch_size,
        "total_tokens": sum(expected_counts),
        "return_type": "list[list[int]] (token IDs)",
        "execution": "default_threaded_tiktoken",
    }
    benchmark.extra_info.update(metadata)

    measured = benchmark.pedantic(
        enc.encode_batch,
        args=(texts,),
        kwargs={"allowed_special": "all"},
        rounds=rounds,
        iterations=iterations,
        warmup_rounds=warmup_rounds,
    )
    assert len(measured) == batch_size
    assert [len(tokens) for tokens in measured] == expected_counts
