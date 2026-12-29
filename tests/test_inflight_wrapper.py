"""Regression test for rollback and re-enablement during an in-flight async call."""

import asyncio
import os

import pytest

from fast_litellm import feature_flags
from fast_litellm.enhanced_monkeypatch import AsyncPerformanceWrapper


@pytest.mark.asyncio
async def test_inflight_rust_call_does_not_prevent_rollback(monkeypatch):
    for key in os.environ.copy():
        if key.startswith(("FAST_LITELLM_", "LITELLM_RUST_")):
            monkeypatch.delenv(key)

    feature = "rust_routing"
    monkeypatch.setenv("FAST_LITELLM_RUST_ROUTING", "enabled")
    manager = feature_flags.FeatureFlagManager()
    monkeypatch.setattr(feature_flags, "_feature_manager", manager)

    timeout = 5
    started = asyncio.Event()
    release = asyncio.Event()
    rust_calls = []
    python_calls = []

    async def rust(request):
        rust_calls.append(request)
        if request == "first":
            started.set()
            await asyncio.wait_for(release.wait(), timeout=4 * timeout)
        return "rust"

    async def python(request):
        python_calls.append(request)
        return "python"

    wrapper = AsyncPerformanceWrapper(python, rust, feature)
    first = asyncio.create_task(wrapper("first"))
    try:
        await asyncio.wait_for(started.wait(), timeout=timeout)

        # Simulate the manager automatically disabling a slow feature.
        manager.record_performance(feature, 2000)
        assert not manager.is_enabled(feature)

        assert await asyncio.wait_for(wrapper("second"), timeout=timeout) == "python"
        assert rust_calls == ["first"]
        assert not first.done()

        # Reload the feature on the same manager while the first call is blocked.
        monkeypatch.setenv("FAST_LITELLM_RUST_ROUTING", "enabled")
        manager._load_env_overrides()
        assert manager.is_enabled(feature)

        assert await asyncio.wait_for(wrapper("third"), timeout=timeout) == "rust"
        assert not first.done()

        release.set()
        assert await asyncio.wait_for(first, timeout=timeout) == "rust"
        assert rust_calls == ["first", "third"]
        assert python_calls == ["second"]
    finally:
        release.set()
        if not first.done():
            first.cancel()
        await asyncio.wait_for(
            asyncio.gather(first, return_exceptions=True), timeout=timeout
        )
