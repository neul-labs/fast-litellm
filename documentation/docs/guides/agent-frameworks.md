# Using fast-litellm with agent frameworks

Most users reach fast-litellm through an agent framework. The rule for every
framework is the same: **import `fast_litellm` before the framework or
`litellm` itself**, because the optional patches run at import time.

What fast-litellm does and does not do today:

- LiteLLM stays installed and handles the provider calls. The Rust pieces are
  standalone components (token counter, rate limiter, connection pool, router)
  and the optional rollout-controlled patches (`FAST_LITELLM_RUST_ROUTING` is
  opt-in; `litellm.Router` itself is not replaced).
- `litellm.token_counter` is **not** patched; plain-text counting is available
  through `fast_litellm.SimpleTokenCounter`.
- Performance numbers live in [the benchmarks page](../benchmarks.md); no
  framework-specific speed-ups are claimed here.

## LangChain

```bash
pip install langchain-litellm
```

```python
import fast_litellm  # noqa: F401  # must come first
from langchain_litellm import ChatLiteLLM

llm = ChatLiteLLM(model="gpt-4o-mini")
print(llm.invoke("Hello").content)
```

For LangGraph itself, [fast-langgraph](https://github.com/neul-labs/fast-langgraph)
covers the graph runtime.

## LangGraph

```python
import fast_litellm  # noqa: F401
from langchain_litellm import ChatLiteLLM
from langgraph.graph import StateGraph

llm = ChatLiteLLM(model="gpt-4o-mini")
graph = StateGraph(dict)
graph.add_node("chat", lambda state: {"out": llm.invoke(state["in"]).content})
graph.set_entry_point("chat")
app = graph.compile()
```

## CrewAI

```python
import fast_litellm  # noqa: F401
from crewai import Agent, LLM

agent = Agent(role="assistant", llm=LLM(model="gpt-4o-mini"))
```

CrewAI's own hot paths are covered by
[fast-crewai](https://github.com/neul-labs/fast-crewai).

## PydanticAI

```python
import fast_litellm  # noqa: F401
from pydantic_ai import Agent

agent = Agent("openai:gpt-4o-mini")
print(agent.run_sync("Hello").output)
```

## fastagentic

[fastagentic](https://github.com/neul-labs/fastagentic) wraps these agents as a
service. Import `fast_litellm` before building the app so the shim loads first;
fastagentic's `CostTracker` can price calls from its own table or from
`fast_litellm.get_model_pricing` once that API lands (#122).

## Standalone components

Regardless of framework, call the Rust components directly when you need them:

```python
from fast_litellm import SimpleTokenCounter, SimpleRateLimiter

counter = SimpleTokenCounter()
print(counter.count_tokens("Hello world", model="gpt-3.5-turbo"))

limiter = SimpleRateLimiter(requests_per_minute=60)
print(limiter.check("user-1"))
```
