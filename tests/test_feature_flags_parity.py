"""Tests verifying a single source of truth for feature flags across Python and Rust.

Ensures ``fast_litellm.get_feature_status()``, ``fast_litellm.is_enabled()``, and
``fast_litellm.reset_errors()`` always reflect the same ``FeatureFlagManager``
state used by ``enhanced_monkeypatch``, both with and without the Rust extension.
"""

import importlib
import sys
import types

import pytest

import fast_litellm
from fast_litellm import enhanced_monkeypatch, feature_flags
from fast_litellm.feature_flags import FeatureFlagManager, FeatureState

EXPECTED_FEATURES = {
    "rust_routing",
    "rust_token_counting",
    "rust_rate_limiting",
    "rust_connection_pooling",
    "batch_token_counting",
    "async_routing",
    "performance_monitoring",
}


def test_public_api_matches_python_feature_manager():
    """Public feature-flag helpers must always delegate to the Python manager."""
    assert fast_litellm.is_enabled is feature_flags.is_enabled
    assert fast_litellm.get_feature_status is feature_flags.get_status
    assert fast_litellm.reset_errors is feature_flags.reset_errors


def test_feature_status_matches_enhanced_monkeypatch(monkeypatch):
    """get_feature_status() must report the exact state enhanced_monkeypatch uses."""
    manager = FeatureFlagManager()
    monkeypatch.setattr(feature_flags, "_feature_manager", manager)

    status = fast_litellm.get_feature_status()
    assert set(status.keys()) == EXPECTED_FEATURES
    assert "rust_connection_pool" not in status

    # Disable rust_routing and verify both get_feature_status() and PerformanceWrapper agree.
    manager._features["rust_routing"].state = FeatureState.DISABLED
    status = fast_litellm.get_feature_status()
    assert status["rust_routing"]["enabled"] is False
    assert status["rust_routing"]["state"] == "disabled"
    assert fast_litellm.is_enabled("rust_routing") is False

    wrapper = enhanced_monkeypatch.PerformanceWrapper(
        lambda: "py", lambda: "rs", "rust_routing"
    )
    assert wrapper._mode == "python_only"

    # Re-enable rust_routing and verify both agree on rust_direct.
    manager._features["rust_routing"].state = FeatureState.ENABLED
    status = fast_litellm.get_feature_status()
    assert status["rust_routing"]["enabled"] is True
    assert fast_litellm.is_enabled("rust_routing") is True

    wrapper_enabled = enhanced_monkeypatch.PerformanceWrapper(
        lambda: "py", lambda: "rs", "rust_routing"
    )
    assert wrapper_enabled._mode == "rust_direct"


def test_reset_errors_resets_active_manager(monkeypatch):
    """fast_litellm.reset_errors() must clear errors tracked by enhanced_monkeypatch."""
    manager = FeatureFlagManager()
    monkeypatch.setattr(feature_flags, "_feature_manager", manager)

    feature_flags.record_error("rust_routing", RuntimeError("boom"))
    assert fast_litellm.get_feature_status()["rust_routing"]["error_count"] == 1

    fast_litellm.reset_errors("rust_routing")
    assert fast_litellm.get_feature_status()["rust_routing"]["error_count"] == 0


def test_public_api_uses_python_manager_even_when_rust_extension_is_loaded(monkeypatch):
    """Even when fast_litellm._rust exports conflicting flag functions, Python owns state."""
    fake_rust = types.ModuleType("fast_litellm._rust")
    fake_rust.__version__ = "0.0.0-test"
    fake_rust.is_enabled = lambda name, request_id=None: False
    fake_rust.get_feature_status = lambda: {"rust_connection_pool": {"enabled": False}}
    fake_rust.reset_errors = lambda name=None: None
    fake_rust.apply_acceleration = lambda: None
    fake_rust.remove_acceleration = lambda: None
    fake_rust.get_patch_status = lambda: {}
    fake_rust.health_check = lambda: {"status": "ok"}
    fake_rust.record_performance = lambda *a, **kw: None
    fake_rust.get_performance_stats = lambda: {}
    fake_rust.compare_implementations = lambda: {}
    fake_rust.get_recommendations = lambda: []
    fake_rust.export_performance_data = lambda: {}

    monkeypatch.setitem(sys.modules, "fast_litellm._rust", fake_rust)
    monkeypatch.setattr(
        enhanced_monkeypatch, "enhanced_apply_acceleration", lambda _mod: None
    )

    reloaded = importlib.reload(fast_litellm)
    try:
        assert reloaded.RUST_ACCELERATION_AVAILABLE is True
        assert reloaded.is_enabled is feature_flags.is_enabled
        assert reloaded.get_feature_status is feature_flags.get_status
        assert reloaded.reset_errors is feature_flags.reset_errors

        status = reloaded.get_feature_status()
        assert set(status.keys()) == EXPECTED_FEATURES
        assert "rust_connection_pool" not in status
    finally:
        monkeypatch.undo()
        importlib.reload(fast_litellm)


def test_rust_feature_status_uses_same_feature_names():
    """If the Rust extension is built, its internal flag names match Python."""
    _rust = pytest.importorskip("fast_litellm._rust")
    rust_status = _rust.get_feature_status()
    assert set(rust_status.keys()) == EXPECTED_FEATURES
    assert "rust_connection_pool" not in rust_status
