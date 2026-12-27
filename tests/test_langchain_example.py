"""Smoke test for examples/langchain_chatlitellm.py (no API key, no network)."""

import importlib.util
import os

import pytest

pytest.importorskip("langchain_litellm")

EXAMPLE = os.path.join(
    os.path.dirname(__file__), "..", "examples", "langchain_chatlitellm.py"
)


def _load_example():
    spec = importlib.util.spec_from_file_location("langchain_chatlitellm", EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_langchain_example_main_runs():
    result = _load_example().main()
    assert result["chat"] == "Rust makes this fast."
    assert result["router"] in {"Hello from deployment A.", "Hello from deployment B."}
