#!/usr/bin/env python3
"""
LangGraph agent whose LLM node runs on a LiteLLM Router.

The graph has two nodes:

    trim      drops old messages that do not fit a token budget, counting them
              with fast_litellm.SimpleTokenCounter (Rust)
    call_llm  sends what is left through litellm.Router, which picks one of two
              deployments and falls back to a third if they fail

Replies are mocked, so it needs no API key and no network:

    uv run --extra examples python examples/langgraph_router_agent.py
"""

import operator
from typing import Annotated, TypedDict

# isort: off
# fast_litellm goes before litellm, so its patches are in place first.
import fast_litellm
import litellm
# isort: on

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

# To speed up the graph itself, install fast-langgraph and enable it here, before
# the graph is built. This example does not depend on it.
#
#     import fast_langgraph
#     fast_langgraph.shim.patch_langgraph()

MODEL = "gpt-4o-mini"
TOKEN_BUDGET = 40

counter = fast_litellm.SimpleTokenCounter()


def deployment(group: str, model: str) -> dict:
    # The key is never used, because every reply is mocked.
    return {
        "model_name": group,
        "litellm_params": {"model": f"openai/{model}", "api_key": "not-used"},
    }


router = litellm.Router(
    model_list=[
        deployment("chat", MODEL),
        deployment("chat", MODEL),
        deployment("backup", "gpt-4o"),
    ],
    fallbacks=[{"chat": ["backup"]}],
)


class State(TypedDict):
    messages: Annotated[list, operator.add]  # the whole conversation
    prompt: list  # the part of it that fits the budget
    primary_down: bool  # pretend both "chat" deployments fail
    model: str  # the model that replied


def trim_messages(messages: list, budget: int = TOKEN_BUDGET) -> list:
    """Keep the system message and the newest messages that fit the budget.

    The newest message is always kept, even when it is over the budget alone.
    Only message text is counted: the few tokens a provider adds around each
    message are not, so leave some room when you choose a budget.
    """
    counts = counter.count_tokens_batch([m["content"] for m in messages], MODEL)
    first = 1 if messages[0]["role"] == "system" else 0
    start = len(messages) - 1
    used = sum(counts[:first]) + counts[start]
    while start > first and used + counts[start - 1] <= budget:
        start -= 1
        used += counts[start]
    # Do not start on a reply whose question was dropped: some providers reject it.
    while start < len(messages) - 1 and messages[start]["role"] == "assistant":
        start += 1
    return messages[:first] + messages[start:]


def trim(state: State) -> dict:
    return {"prompt": trim_messages(state["messages"])}


def call_llm(state: State) -> dict:
    question = state["prompt"][-1]["content"]
    response = router.completion(
        model="chat",
        messages=state["prompt"],
        mock_response=f"(mock reply to: {question})",
        # Makes the Router treat "chat" as failed, so "backup" replies.
        mock_testing_fallbacks=state["primary_down"],
    )
    reply = {"role": "assistant", "content": response.choices[0].message.content}
    return {"messages": [reply], "model": response.model}


def build_graph():
    graph = StateGraph(State)
    graph.add_node("trim", trim)
    graph.add_node("call_llm", call_llm)
    graph.add_edge(START, "trim")
    graph.add_edge("trim", "call_llm")
    graph.add_edge("call_llm", END)
    # The checkpointer carries the conversation from one turn to the next.
    return graph.compile(checkpointer=InMemorySaver())


def main() -> None:
    graph = build_graph()
    config = {"configurable": {"thread_id": "demo"}}

    history = [
        {"role": "system", "content": "You are a helpful travel assistant."},
        {"role": "user", "content": "I want a quiet beach holiday in March."},
        {"role": "assistant", "content": "Try the Algarve: mild, and quiet then."},
    ]
    turns = [
        ("How do I get there from Berlin?", False),
        ("What should I pack?", True),
    ]
    for number, (question, primary_down) in enumerate(turns, start=1):
        new_messages = [{"role": "user", "content": question}]
        if number == 1:
            new_messages = history + new_messages
        state = graph.invoke(
            {"messages": new_messages, "primary_down": primary_down}, config
        )
        before = len(state["messages"]) - 1  # without the reply just added
        sent = len(state["prompt"])
        print(f"Turn {number}: {question}")
        print(f"  messages: {before} -> {sent} ({before - sent} trimmed)")
        print(f"  answered by: {state['model']}")
        print(f"  reply: {state['messages'][-1]['content']}")


if __name__ == "__main__":
    main()
