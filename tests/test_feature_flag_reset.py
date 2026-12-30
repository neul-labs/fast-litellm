"""reset_errors restores features that were disabled by their errors."""

import json
import os

import pytest

from fast_litellm.feature_flags import FeatureFlagManager, FeatureState

FEATURE = "rust_rate_limiting"  # disabled after 3 errors


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in list(os.environ):
        if key.startswith(("FAST_LITELLM_", "LITELLM_RUST_")):
            monkeypatch.delenv(key)


def _fail(manager, feature=FEATURE, times=3):
    for _ in range(times):
        manager.record_error(feature, ValueError("Rust failed"))


def _state(manager, feature=FEATURE):
    return manager._features[feature].state


@pytest.mark.parametrize(
    "value, state, percentage",
    [
        ("true", FeatureState.ENABLED, 100.0),
        ("canary:10", FeatureState.CANARY, 10.0),
        ("rollout:50", FeatureState.GRADUAL_ROLLOUT, 50.0),
    ],
)
@pytest.mark.parametrize("name", [FEATURE, None])
def test_reset_restores_the_state_before_the_errors(
    monkeypatch, name, value, state, percentage
):
    monkeypatch.setenv("FAST_LITELLM_RUST_RATE_LIMITING", value)
    manager = FeatureFlagManager()
    # Errors of calls already in flight may arrive after the threshold.
    _fail(manager, times=5)
    assert _state(manager) == FeatureState.DISABLED

    manager.reset_errors(name)

    assert _state(manager) == state
    assert manager._features[FEATURE].rollout_percentage == percentage
    assert manager.get_status()["features"][FEATURE]["error_count"] == 0

    # The threshold counts from zero again.
    _fail(manager, times=2)
    assert _state(manager) == state
    _fail(manager, times=1)
    assert _state(manager) == FeatureState.DISABLED


def test_reset_of_one_feature_leaves_the_others_disabled():
    manager = FeatureFlagManager()
    other = "rust_connection_pooling"
    _fail(manager)
    _fail(manager, other, times=5)

    manager.reset_errors(FEATURE)

    assert _state(manager) == FeatureState.ENABLED
    assert _state(manager, other) == FeatureState.DISABLED


def test_reset_keeps_a_feature_disabled_by_the_operator(monkeypatch):
    monkeypatch.setenv("FAST_LITELLM_RUST_RATE_LIMITING", "false")
    manager = FeatureFlagManager()
    _fail(manager)

    manager.reset_errors()

    assert _state(manager) == FeatureState.DISABLED


@pytest.mark.parametrize("source", ["feature", "all", "file"])
def test_operator_disable_after_the_errors_wins(monkeypatch, tmp_path, source):
    manager = FeatureFlagManager()
    _fail(manager)

    if source == "file":
        path = tmp_path / "flags.json"
        path.write_text(json.dumps({"features": {FEATURE: {"state": "disabled"}}}))
        manager._load_config_file(str(path))
    else:
        if source == "feature":
            monkeypatch.setenv("FAST_LITELLM_RUST_RATE_LIMITING", "false")
        else:
            monkeypatch.setenv("FAST_LITELLM_DISABLE_ALL", "true")
        manager._load_env_overrides()
    manager.reset_errors()

    assert _state(manager) == FeatureState.DISABLED


def test_reset_keeps_a_feature_disabled_by_poor_performance():
    manager = FeatureFlagManager()
    manager.record_performance(FEATURE, 2000)
    _fail(manager)

    manager.reset_errors()

    assert _state(manager) == FeatureState.DISABLED


def test_reset_of_an_unknown_feature_does_nothing():
    FeatureFlagManager().reset_errors("no_such_feature")
