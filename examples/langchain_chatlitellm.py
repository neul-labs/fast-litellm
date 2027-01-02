#!/usr/bin/env python3
"""
LangChain + fast-litellm example: ChatLiteLLM and ChatLiteLLMRouter.

Runs with no API key and no network: LiteLLM's ``mock_response`` argument
short-circuits the provider call.

Requires the optional ``examples`` extra:

    uv run --extra examples python examples/langchain_chatlitellm.py
"""

# IMPORTANT: import fast_litellm BEFORE litellm / langchain_litellm so the
# acceleration patches are in place before LangChain binds to LiteLLM.
import fast_litellm  # noqa: F401  isort: skip

import litellm
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_litellm import ChatLiteLLM, ChatLiteLLMRouter


def build_chat_model() -> ChatLiteLLM:
    """A plain ChatLiteLLM that answers with a canned mock response."""
    return ChatLiteLLM(
        model="gpt-4o-mini",
        model_kwargs={"mock_response": "Rust makes this fast."},
    )


def build_router_model() -> ChatLiteLLMRouter:
    """A ChatLiteLLMRouter over a litellm.Router with two deployments."""
    router = litellm.Router(
        model_list=[
            {
                "model_name": "chat",
                "litellm_params": {
                    "model": "gpt-4o-mini",
                    "api_key": "not-a-real-key",
                    "mock_response": "Hello from deployment A.",
                },
            },
            {
                "model_name": "chat",
                "litellm_params": {
                    "model": "gpt-4o-mini",
                    "api_key": "not-a-real-key",
                    "mock_response": "Hello from deployment B.",
                },
            },
        ]
    )
    return ChatLiteLLMRouter(router=router, model_name="chat")


def run_chain(llm) -> str:
    """A short prompt | model | parser chain."""
    prompt = ChatPromptTemplate.from_messages(
        [("system", "You are terse."), ("human", "{question}")]
    )
    chain = prompt | llm | StrOutputParser()
    return chain.invoke({"question": "Why use fast-litellm?"})


def main() -> dict:
    print("ChatLiteLLM:")
    single = run_chain(build_chat_model())
    print(f"  {single}")

    print("ChatLiteLLMRouter:")
    routed = run_chain(build_router_model())
    print(f"  {routed}")

    return {"chat": single, "router": routed}


if __name__ == "__main__":
    main()
