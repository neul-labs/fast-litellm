"""litellm.token_counter must return LiteLLM's own counts (#56).

Each check runs in a fresh interpreter so the feature flag is read at import,
the way users set it.
"""

import json
import os
import subprocess
import sys
import textwrap

import pytest

pytest.importorskip("litellm")

SCRIPT = textwrap.dedent(
    """
    import json
    import litellm
    from litellm.litellm_core_utils.token_counter import token_counter as reference

    before = litellm.token_counter
    import fast_litellm  # noqa: F401

    tool = {
        "type": "function",
        "function": {
            "name": "lookup",
            "description": "Look up a word",
            "parameters": {
                "type": "object",
                "properties": {"word": {"type": "string"}},
            },
        },
    }
    image = {
        "type": "image_url",
        "image_url": {"url": "https://example.com/cat.png", "detail": "low"},
    }
    cases = [
        ("gpt-4o", {"text": "Hello, world!"}),
        ("gpt-4o", {"messages": [{"role": "user", "content": "Hello!"}]}),
        ("gpt-3.5-turbo", {"messages": [
            {"role": "system", "content": "Be brief."},
            {"role": "user", "content": "Hi", "name": "ana"},
        ]}),
        ("gpt-4o", {"messages": [{"role": "user", "content": "Hi"}],
                    "tools": [tool]}),
        ("gpt-4o", {"messages": [{"role": "user", "content": [
            {"type": "text", "text": "What is this?"}, image]}],
            "use_default_image_token_count": True}),
        ("claude-3-5-sonnet-20240620", {"text": "Hello, world! How are you?"}),
        ("gpt-4o", {"text": "x " * 20000}),
    ]
    results = []
    for model, kwargs in cases:
        results.append([
            model,
            sorted(kwargs),
            reference(model=model, **kwargs),
            litellm.token_counter(model=model, **kwargs),
            litellm.utils.token_counter(model=model, **kwargs),
        ])
    litellm.disable_token_counter = True
    disabled = litellm.token_counter(model="gpt-4o", text="hello")
    print(json.dumps({
        "unchanged": litellm.token_counter is before,
        "results": results,
        "disabled": disabled,
    }))
    """
)


@pytest.mark.parametrize("flag", [None, "true"])
def test_token_counter_matches_litellm(flag):
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("FAST_LITELLM_RUST_TOKEN_COUNTING", "LITELLM_RUST_TOKEN_COUNTING")
    }
    if flag is not None:
        env["FAST_LITELLM_RUST_TOKEN_COUNTING"] = flag
    proc = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        capture_output=True,
        text=True,
        env=env,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])

    assert out["unchanged"] is True
    for model, keys, expected, top_level, utils_level in out["results"]:
        assert top_level == expected, (model, keys, expected, top_level)
        assert utils_level == expected, (model, keys, expected, utils_level)
    assert out["disabled"] == 0
    if flag == "true":
        assert "no longer replaces litellm.token_counter" in proc.stderr
