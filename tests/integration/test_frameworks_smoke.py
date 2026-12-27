"""Smoke-test importing fast_litellm before major agent frameworks."""

import pytest


@pytest.mark.integration
@pytest.mark.parametrize(
    "framework",
    ["langchain_litellm", "langgraph", "crewai", "pydantic_ai"],
)
def test_import_and_patch(framework):
    import fast_litellm  # noqa: F401  must be imported before the framework

    try:
        __import__(framework)
    except ImportError as exc:
        pytest.skip(f"{framework} is not installed: {exc}")

    import litellm

    assert litellm is not None
