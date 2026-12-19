"""Compare plain text counts against the tokenizer selected by tiktoken."""

import pytest

hypothesis = pytest.importorskip("hypothesis")
tiktoken = pytest.importorskip("tiktoken", minversion="0.12")
st = pytest.importorskip("hypothesis.strategies")


@pytest.fixture(scope="module")
def counter():
    return pytest.importorskip("fast_litellm._rust").SimpleTokenCounter()


@pytest.mark.parametrize(
    "model", ["gpt-4o", "gpt-4.1", "gpt-4.1-mini", "o1", "gpt-4", "gpt-3.5-turbo"]
)
@hypothesis.settings(max_examples=16, deadline=None)
@hypothesis.example(text="")
@hypothesis.example(text=" \t\r\n")
@hypothesis.example(text="你好")
@hypothesis.example(text="🙂")
@hypothesis.given(text=st.text())
def test_plain_text_token_count(counter, model: str, text: str) -> None:
    encoding = tiktoken.encoding_for_model(model)
    hypothesis.assume(not any(token in text for token in encoding.special_tokens_set))
    assert counter.count_tokens(text, model) == len(encoding.encode(text))
