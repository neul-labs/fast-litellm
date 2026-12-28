"""Run the standalone example scripts."""

import importlib.util
from pathlib import Path

EXAMPLES = Path(__file__).parent.parent / "examples"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, EXAMPLES / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_rate_limit_per_user_example():
    _load("rate_limit_per_user").main()


def test_token_budget_example():
    _load("token_budget").main()


def test_connection_pool_example():
    _load("connection_pool").main()
