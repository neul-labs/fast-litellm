"""Run the LangChain ChatLiteLLM example when langchain-litellm is installed."""

from pathlib import Path

import pytest


def test_chatlitellm_example(capsys):
    pytest.importorskip("langchain_litellm")
    example = Path(__file__).resolve().parents[1] / "examples" / "langchain_chatlitellm.py"
    import importlib.util

    spec = importlib.util.spec_from_file_location("langchain_chatlitellm", example)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    module.main()
    out = capsys.readouterr().out
    assert "Hello from ChatLiteLLM" in out
    assert "Hello from the router" in out
