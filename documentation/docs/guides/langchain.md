# LangChain Integration

LangChain's `ChatLiteLLM` and `ChatLiteLLMRouter` (package
[`langchain-litellm`](https://pypi.org/project/langchain-litellm/)) call
LiteLLM under the hood, so fast-litellm accelerates them with no code changes
beyond one import.

## Import order

Import `fast_litellm` **before** `litellm` and `langchain_litellm`:

```python
import fast_litellm  # first: installs the acceleration patches

import litellm
from langchain_litellm import ChatLiteLLM, ChatLiteLLMRouter
```

## ChatLiteLLM

```python
llm = ChatLiteLLM(model="gpt-4o-mini")
print(llm.invoke("Say hi").content)
```

## ChatLiteLLMRouter

```python
router = litellm.Router(
    model_list=[
        {"model_name": "chat", "litellm_params": {"model": "gpt-4o-mini", "api_key": "..."}},
        {"model_name": "chat", "litellm_params": {"model": "gpt-4o-mini", "api_key": "..."}},
    ]
)
llm = ChatLiteLLMRouter(router=router, model_name="chat")
```

## Runnable example (no API key)

[`examples/langchain_chatlitellm.py`](https://github.com/neul-labs/fast-litellm/blob/main/examples/langchain_chatlitellm.py)
builds both models and runs a short `prompt | model | parser` chain using
LiteLLM's `mock_response=` argument, so it needs no keys and no network:

```bash
uv run --extra examples python examples/langchain_chatlitellm.py
```

## LangGraph users

If you build agents with LangGraph, see
[fast-langgraph](https://github.com/neul-labs/fast-langgraph) for the
equivalent acceleration on the graph runtime.
