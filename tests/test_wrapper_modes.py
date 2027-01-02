"""Existing sync and async wrappers must follow feature state changes."""

import json
import os
from fractions import Fraction

import pytest

from fast_litellm import feature_flags
from fast_litellm.enhanced_monkeypatch import (
    AsyncPerformanceWrapper,
    PerformanceWrapper,
    temporary_disable_feature,
)

FEATURE = "rust_rate_limiting"


@pytest.fixture
def manager(monkeypatch):
    for key in os.environ.copy():
        if key.startswith(("FAST_LITELLM_", "LITELLM_RUST_")):
            monkeypatch.delenv(key)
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

    wrapper = create(failing_rust)
    for _ in range(5):
        assert await call(wrapper) == "python"
    assert attempts == 3
    assert manager.get_status()["features"][FEATURE]["error_count"] == 3


@pytest.mark.asyncio
async def test_disabled_wrapper_recovers_after_env_override(manager, wrap, monkeypatch):
    create, call = wrap
    monkeypatch.setenv("FAST_LITELLM_RUST_RATE_LIMITING", "false")
    manager._load_env_overrides()
    wrapper = create(lambda: "rust")
    assert await call(wrapper) == "python"

    monkeypatch.setenv("FAST_LITELLM_RUST_RATE_LIMITING", "true")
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


def test_slow_first_call_does_not_disable_feature(manager):
    manager.record_performance(FEATURE, 10_000)
    assert manager.is_enabled(FEATURE)

    for count in range(1, 20):
        manager.record_performance(FEATURE, 100)
        average = manager.get_status()["features"][FEATURE]["avg_performance_ms"]
        assert average == (10_000 + 100 * count) / (count + 1)
    assert manager.is_enabled(FEATURE)


@pytest.mark.parametrize(
    "threshold,durations",
    [
        (1000, [900] * 10 + [1100] * 10),
        (0.11, [0.11] * 20),
        (0.11, [0.12] * 10 + [0.10] * 10),
        (1e308, [1e308] * 20),
    ],
)
def test_performance_warmup_at_threshold(manager, tmp_path, threshold, durations):
    path = tmp_path / "flags.json"
    features = {FEATURE: {"performance_threshold_ms": threshold}}
    path.write_text(json.dumps({"features": features}))
    manager._load_config_file(str(path))

    for duration in durations:
        manager.record_performance(FEATURE, duration)
    assert manager.get_status()["features"][FEATURE]["avg_performance_ms"] == threshold
    assert manager.is_enabled(FEATURE)

    manager.record_performance(FEATURE, threshold * 1.1)
    assert not manager.is_enabled(FEATURE)


def test_performance_warmup_accepts_fractional_durations(manager):
    for _ in range(20):
        manager.record_performance(FEATURE, Fraction(1, 4))
    assert manager.get_status()["features"][FEATURE]["avg_performance_ms"] == 0.25


@pytest.mark.parametrize(
    "duration,error",
    [
        (None, TypeError),
        ("123", TypeError),
        (b"123", TypeError),
        (bytearray(b"123"), TypeError),
        pytest.param(10**400, OverflowError, id="oversized-integer"),
    ],
)
def test_invalid_duration_does_not_corrupt_warmup(manager, duration, error):
    manager.record_performance(FEATURE, 100)
    with pytest.raises(error):
        manager.record_performance(FEATURE, duration)
    assert manager.get_status()["features"][FEATURE]["avg_performance_ms"] == 100


def test_performance_rollback_uses_moving_average(manager):
    for _ in range(20):
        manager.record_performance(FEATURE, 900)

    # The latest call is slow, but the average is exactly at the threshold.
    manager.record_performance(FEATURE, 1900)
    assert manager.get_status()["features"][FEATURE]["avg_performance_ms"] == 1000
    assert manager.is_enabled(FEATURE)

    manager.record_performance(FEATURE, 1100)
    assert not manager.is_enabled(FEATURE)


def test_performance_rollback_restarts_warmup(manager, tmp_path):
    for _ in range(20):
        manager.record_performance(FEATURE, 2000)
    assert not manager.is_enabled(FEATURE)

    path = tmp_path / "flags.json"
    path.write_text(json.dumps({"features": {FEATURE: {"state": "enabled"}}}))
    manager._load_config_file(str(path))
    for _ in range(19):
        manager.record_performance(FEATURE, 2000)
    assert manager.is_enabled(FEATURE)
    manager.record_performance(FEATURE, 2000)
    assert not manager.is_enabled(FEATURE)


def test_performance_warmup_is_per_feature(manager, monkeypatch):
    monkeypatch.setenv("FAST_LITELLM_RUST_ROUTING", "enabled")
    manager._load_env_overrides()
    for _ in range(19):
        manager.record_performance(FEATURE, 2000)
    manager.record_performance("rust_routing", 1000)
    assert manager.is_enabled("rust_routing")
    assert manager.is_enabled(FEATURE)

    # A fast twentieth call still leaves this feature's average too high.
    manager.record_performance(FEATURE, 100)
    assert not manager.is_enabled(FEATURE)
    assert manager.is_enabled("rust_routing")


@pytest.mark.asyncio
async def test_performance_rollback_and_config_reenable(manager, wrap, tmp_path):
    create, call = wrap
    wrapper = create(lambda: "rust")
    assert await call(wrapper) == "rust"
    for _ in range(20):
        manager.record_performance(FEATURE, 2000)
    assert await call(wrapper) == "python"

    # A late completion should not replace the average that triggered rollback.
    manager.record_performance(FEATURE, 1)
    assert manager.get_status()["features"][FEATURE]["avg_performance_ms"] == 2000

    manager.reset_errors(FEATURE)
    assert await call(wrapper) == "python"

    path = tmp_path / "flags.json"
    path.write_text(json.dumps({"features": {FEATURE: {"state": "enabled"}}}))
    manager._load_config_file(str(path))
    manager.record_performance(FEATURE, 10)
    assert manager.get_status()["features"][FEATURE]["avg_performance_ms"] == 10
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
    monkeypatch.setenv("FAST_LITELLM_RUST_RATE_LIMITING", "rollout:0")
    manager._load_env_overrides()
    assert await call(wrapper) == "python"
    monkeypatch.setenv("FAST_LITELLM_RUST_RATE_LIMITING", "rollout:100")
    manager._load_env_overrides()
    assert await call(wrapper) == "rust"


def test_generation_only_changes_when_state_changes(manager, monkeypatch):
    before = manager.generation
    monkeypatch.setenv("FAST_LITELLM_RUST_RATE_LIMITING", "true")
    manager._load_env_overrides()
    assert manager.generation == before
    manager.record_error(FEATURE, ValueError("first error"))
    assert manager.generation == before
    manager.reset_errors(FEATURE)
    assert manager.generation == before
    monkeypatch.setenv("FAST_LITELLM_RUST_RATE_LIMITING", "false")
    manager._load_env_overrides()
    assert manager.generation == before + 1
