#!/usr/bin/env python3
"""ChatLiteLLM and ChatLiteLLMRouter on top of fast-litellm (mocked, no keys)."""

import fast_litellm  # noqa: F401  # must be imported before LiteLLM / LangChain

import litellm
from langchain_litellm import ChatLiteLLM, ChatLiteLLMRouter


def main() -> None:
    llm = ChatLiteLLM(model="gpt-4o-mini")
    reply = llm.invoke("Say hello", mock_response="Hello from ChatLiteLLM")
    print("chat:", reply.content)

    router = litellm.Router(
        model_list=[
            {"model_name": "fast", "litellm_params": {"model": "gpt-4o-mini"}},
            {"model_name": "fast", "litellm_params": {"model": "gpt-4o-mini"}},
        ]
    )
    routed = ChatLiteLLMRouter(router=router, model="fast")
    reply = routed.invoke("Say hello", mock_response="Hello from the router")
    print("router:", reply.content)


if __name__ == "__main__":
    main()
