"""Existing sync and async wrappers must follow feature state changes."""

import json
import os

import pytest

from fast_litellm import feature_flags
from fast_litellm.enhanced_monkeypatch import (
    AsyncPerformanceWrapper,
    PerformanceWrapper,
    temporary_disable_feature,
)

FEATURE = "rust_routing"


@pytest.fixture
def manager(monkeypatch):
    for key in os.environ.copy():
        if key.startswith(("FAST_LITELLM_", "LITELLM_RUST_")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("FAST_LITELLM_RUST_ROUTING", "enabled")
    manager = feature_flags.FeatureFlagManager()
    monkeypatch.setattr(feature_flags, "_feature_manager", manager)
    return manager


@pytest.fixture(params=[PerformanceWrapper, AsyncPerformanceWrapper])
def wrap(request):
    def create(rust):
        def original():
            return "python"

        if request.param is AsyncPerformanceWrapper:

            async def original_async():
                return original()

            async def rust_async():
                return rust()

            return request.param(original_async, rust_async, FEATURE)
        return request.param(original, rust, FEATURE)

    async def call(wrapper):
        if request.param is AsyncPerformanceWrapper:
            return await wrapper()
        return wrapper()

    return create, call


@pytest.mark.asyncio
async def test_existing_wrapper_stops_calling_rust_after_errors(manager, wrap):
    create, call = wrap
    attempts = 0

    def failing_rust():
        nonlocal attempts
        attempts += 1
        raise ValueError("Rust failed")

    manager._features[FEATURE].error_threshold = 3
    wrapper = create(failing_rust)
    for _ in range(5):
        assert await call(wrapper) == "python"
    assert attempts == 3
    assert manager.get_status()["features"][FEATURE]["error_count"] == 3


@pytest.mark.asyncio
async def test_disabled_wrapper_recovers_after_env_override(manager, wrap, monkeypatch):
    create, call = wrap
    monkeypatch.setenv("FAST_LITELLM_RUST_ROUTING", "false")
    manager._load_env_overrides()
    wrapper = create(lambda: "rust")
    assert await call(wrapper) == "python"

    monkeypatch.setenv("FAST_LITELLM_RUST_ROUTING", "true")
    manager._load_env_overrides()
    assert await call(wrapper) == "rust"


@pytest.mark.asyncio
async def test_temporary_disable_and_restore_existing_wrapper(manager, wrap):
    create, call = wrap
    wrapper = create(lambda: "rust")
    assert await call(wrapper) == "rust"

    with pytest.raises(ValueError, match="rollback"):
        with temporary_disable_feature(FEATURE):
            assert await call(wrapper) == "python"
            with temporary_disable_feature(FEATURE):
                assert await call(wrapper) == "python"
            assert await call(wrapper) == "python"
            raise ValueError("rollback")
    assert await call(wrapper) == "rust"


@pytest.mark.asyncio
async def test_performance_rollback_and_config_reenable(manager, wrap, tmp_path):
    create, call = wrap
    wrapper = create(lambda: "rust")
    assert await call(wrapper) == "rust"
    manager.record_performance(FEATURE, 2000)
    assert await call(wrapper) == "python"

    manager.reset_errors(FEATURE)
    assert await call(wrapper) == "python"

    path = tmp_path / "flags.json"
    path.write_text(json.dumps({"features": {FEATURE: {"state": "enabled"}}}))
    manager._load_config_file(str(path))
    assert await call(wrapper) == "rust"


@pytest.mark.asyncio
async def test_existing_wrapper_observes_global_disable(manager, wrap, monkeypatch):
    create, call = wrap
    wrapper = create(lambda: "rust")
    monkeypatch.setenv("FAST_LITELLM_DISABLE_ALL", "true")
    manager._load_env_overrides()
    assert await call(wrapper) == "python"
    monkeypatch.delenv("FAST_LITELLM_DISABLE_ALL")
    manager._load_config()
    assert await call(wrapper) == "rust"


@pytest.mark.asyncio
async def test_existing_wrapper_switches_to_conditional_rollout(
    manager, wrap, monkeypatch
):
    create, call = wrap
    wrapper = create(lambda: "rust")
    monkeypatch.setenv("FAST_LITELLM_RUST_ROUTING", "rollout:0")
    manager._load_env_overrides()
    assert await call(wrapper) == "python"
    monkeypatch.setenv("FAST_LITELLM_RUST_ROUTING", "rollout:100")
    manager._load_env_overrides()
    assert await call(wrapper) == "rust"


def test_generation_only_changes_when_state_changes(manager, monkeypatch):
    before = manager.generation
    monkeypatch.setenv("FAST_LITELLM_RUST_ROUTING", "true")
    manager._load_env_overrides()
    assert manager.generation == before
    manager.record_error(FEATURE, ValueError("first error"))
    assert manager.generation == before
    manager.reset_errors(FEATURE)
    assert manager.generation == before
    monkeypatch.setenv("FAST_LITELLM_RUST_ROUTING", "false")
    manager._load_env_overrides()
    assert manager.generation == before + 1
