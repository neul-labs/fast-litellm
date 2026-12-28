"""Regression coverage for LiteLLM Router compatibility and routing behavior."""

import os
import subprocess
import sys
import textwrap
from types import SimpleNamespace

import litellm
import litellm.router as router_module
import pytest

from fast_litellm import enhanced_monkeypatch

REAL_ROUTER = litellm.Router


def _model_list():
    return [
        {
            "model_name": "mock-chat",
            "litellm_params": {
                "model": "openai/mock-model-a",
                "api_base": "http://mock.invalid/v1",
                "weight": 1,
            },
            "model_info": {"id": "deployment-a"},
        },
        {
            "model_name": "mock-chat",
            "litellm_params": {
                "model": "openai/mock-model-b",
                "api_base": "http://mock.invalid/v1",
                "weight": 9,
            },
            "model_info": {"id": "deployment-b"},
        },
        {
            "model_name": "mock-chat",
            "litellm_params": {
                "model": "openai/mock-model-c",
                "api_base": "http://mock.invalid/v1",
                "weight": 3,
            },
            "model_info": {"id": "deployment-c"},
        },
    ]


def _run_with_routing_flag(value, script):
    env = os.environ.copy()
    env["FAST_LITELLM_RUST_ROUTING"] = value
    env["LITELLM_LOCAL_MODEL_COST_MAP"] = "true"
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(script)],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )


@pytest.mark.parametrize(
    "value, expected_state", [("true", "enabled"), ("false", "disabled")]
)
def test_router_construction_preserves_real_router_with_flag_state(
    value, expected_state
):
    script = f"""
        import litellm
        import fast_litellm

        model_list = {_model_list()!r}
        router = litellm.router.Router(model_list=model_list, routing_strategy="simple-shuffle")
        status = fast_litellm.feature_flags.get_status()["features"]["rust_routing"]

        assert isinstance(router, litellm.Router)
        assert litellm.Router is litellm.router.Router
        assert status["state"] == {expected_state!r}
        assert status["error_count"] == 0
    """
    _run_with_routing_flag(value, script)


def test_enabled_routing_flag_does_not_invoke_litellm_router_patch(monkeypatch):
    """The flag may report enabled, but must not replace LiteLLM's Router."""
    monkeypatch.setenv("FAST_LITELLM_RUST_ROUTING", "true")
    patch_calls = []

    def record_patch(module_name, class_name, *_args):
        patch_calls.append((module_name, class_name))
        return True

    monkeypatch.setattr(enhanced_monkeypatch, "enhanced_patch_class", record_patch)
    rust_module = SimpleNamespace(
        RUST_ACCELERATION_AVAILABLE=True,
        _rust=SimpleNamespace(),
        fast_litellm=SimpleNamespace(AdvancedRouter=object),
    )

    enhanced_monkeypatch.enhanced_apply_acceleration(rust_module)

    assert ("litellm.router", "Router") not in patch_calls


def test_router_import_paths_are_consistent():
    top_level_router = litellm.Router(
        model_list=_model_list(), routing_strategy="simple-shuffle"
    )
    module_router = router_module.Router(
        model_list=_model_list(), routing_strategy="simple-shuffle"
    )
    assert isinstance(top_level_router, REAL_ROUTER)
    assert isinstance(module_router, REAL_ROUTER)
    assert litellm.Router is router_module.Router


def test_mocked_completion_keeps_litellm_selector_with_routing_flag_enabled():
    script = f"""
        import litellm
        import fast_litellm

        router = litellm.Router(
            model_list={_model_list()!r}, routing_strategy="simple-shuffle"
        )
        for _ in range(30):
            response = router.completion(
                model="mock-chat",
                messages=[{{"role": "user", "content": "hello"}}],
                mock_response="ok",
            )
            assert response.choices[0].message.content == "ok"

        status = fast_litellm.feature_flags.get_status()["features"]["rust_routing"]
        assert status["state"] == "enabled"
        assert status["error_count"] == 0
    """
    _run_with_routing_flag("true", script)
