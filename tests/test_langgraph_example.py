"""Tests for examples/langgraph_router_agent.py. Skipped without langgraph."""

import importlib.util
import sys
from pathlib import Path

import pytest

pytest.importorskip("langgraph")

EXAMPLE = Path(__file__).parent.parent / "examples" / "langgraph_router_agent.py"


@pytest.fixture(scope="module")
def example():
    spec = importlib.util.spec_from_file_location("langgraph_router_agent", EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    # langgraph looks the module up by name to read the State type hints.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_runs_two_turns_and_prints_trimmed_counts(example, capsys):
    example.main()

    out = capsys.readouterr().out
    first, second = out.split("Turn 2:")
    assert "messages: 4 -> 4 (0 trimmed)" in first
    assert "answered by: gpt-4o-mini" in first
    # The second turn is over the budget, and its "chat" deployments fail.
    assert "messages: 6 -> 4 (2 trimmed)" in second
    assert "answered by: gpt-4o\n" in second


def test_trim_keeps_the_system_message_and_the_newest_that_fit(example):
    system = {"role": "system", "content": "Be brief."}
    old, middle, new = (
        {"role": "user", "content": text}
        for text in ("an old question", "a middle question", "a new question")
    )
    messages = [system, old, middle, new]
    counts = example.counter.count_tokens_batch(
        [m["content"] for m in messages], example.MODEL
    )

    assert example.trim_messages(messages, sum(counts)) == messages
    assert example.trim_messages(messages, sum(counts) - 1) == [system, middle, new]
    # The newest message is kept even when nothing fits.
    assert example.trim_messages(messages, 0) == [system, new]
    assert example.trim_messages([old, new], 0) == [new]


def test_trim_does_not_start_on_a_reply_without_its_question(example):
    question = {"role": "user", "content": "an old question"}
    reply = {"role": "assistant", "content": "an old reply"}
    new = {"role": "user", "content": "a new question"}
    counts = example.counter.count_tokens_batch(
        [m["content"] for m in (reply, new)], example.MODEL
    )

    # The reply fits the budget, but its question does not.
    assert example.trim_messages([question, reply, new], sum(counts)) == [new]
