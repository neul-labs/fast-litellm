"""Environment variable and config-file overrides for the Python feature-flag manager."""

import json
import logging
import os

import pytest

from fast_litellm import feature_flags
from fast_litellm.feature_flags import FeatureFlagManager, FeatureState


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    import os

    for key in list(os.environ):
        if key.startswith(("FAST_LITELLM_", "LITELLM_RUST_")):
            monkeypatch.delenv(key)
    # Each test should see the one-time deprecation warning afresh.
    monkeypatch.setattr(feature_flags, "_warned_legacy_env", set())


def _feature(name="rust_routing"):
    return FeatureFlagManager()._features[name]


@pytest.mark.parametrize("prefix", ["FAST_LITELLM_", "LITELLM_RUST_"])
@pytest.mark.parametrize(
    "value, state, percentage",
    [
        ("true", FeatureState.ENABLED, 100.0),
        ("enabled", FeatureState.ENABLED, 100.0),
        ("false", FeatureState.DISABLED, 0.0),
        ("disabled", FeatureState.DISABLED, 0.0),
        ("canary:10", FeatureState.CANARY, 10.0),
        ("rollout:50", FeatureState.GRADUAL_ROLLOUT, 50.0),
        ("rollout:150", FeatureState.GRADUAL_ROLLOUT, 100.0),
    ],
)
def test_feature_override(monkeypatch, prefix, value, state, percentage):
    monkeypatch.setenv(f"{prefix}RUST_ROUTING", value)
    feature = _feature()
    assert feature.state == state
    assert feature.rollout_percentage == percentage


@pytest.mark.parametrize("prefix", ["FAST_LITELLM_", "LITELLM_RUST_"])
@pytest.mark.parametrize("value", ["maybe", "canary:lots", "rollout:"])
def test_invalid_value_is_logged_and_ignored(monkeypatch, caplog, prefix, value):
    default = _feature()
    monkeypatch.setenv(f"{prefix}RUST_ROUTING", value)
    with caplog.at_level(logging.WARNING, logger="fast_litellm.feature_flags"):
        feature = _feature()
    assert (feature.state, feature.rollout_percentage) == (
        default.state,
        default.rollout_percentage,
    )
    assert "Invalid feature flag value" in caplog.text


def test_new_name_wins_over_legacy(monkeypatch):
    monkeypatch.setenv("FAST_LITELLM_RUST_ROUTING", "false")
    monkeypatch.setenv("LITELLM_RUST_RUST_ROUTING", "true")
    assert _feature().state == FeatureState.DISABLED


def test_legacy_name_warns_once(monkeypatch, caplog):
    monkeypatch.setenv("LITELLM_RUST_RUST_ROUTING", "false")
    with caplog.at_level(logging.WARNING, logger="fast_litellm.feature_flags"):
        FeatureFlagManager()
        FeatureFlagManager()
    messages = [
        r.getMessage() for r in caplog.records if "deprecated" in r.getMessage()
    ]
    assert messages == [
        "LITELLM_RUST_RUST_ROUTING is deprecated; use FAST_LITELLM_RUST_ROUTING instead"
    ]


@pytest.mark.parametrize(
    "key, value",
    [
        ("FAST_LITELLM_ENABLED", "false"),
        ("FAST_LITELLM_ENABLED", "0"),
        ("FAST_LITELLM_DISABLE_ALL", "true"),
        ("LITELLM_RUST_DISABLE_ALL", "true"),
    ],
)
def test_disable_all(monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    manager = FeatureFlagManager()
    assert {f.state for f in manager._features.values()} == {FeatureState.DISABLED}


def test_enabled_true_keeps_defaults(monkeypatch):
    default = _feature()
    monkeypatch.setenv("FAST_LITELLM_ENABLED", "true")
    assert _feature().state == default.state


@pytest.mark.parametrize(
    "key", ["FAST_LITELLM_FEATURE_CONFIG", "LITELLM_RUST_FEATURE_CONFIG"]
)
def test_feature_config_variable_is_read(monkeypatch, key):
    seen = []
    monkeypatch.setattr(
        FeatureFlagManager, "_load_config_file", lambda self, path: seen.append(path)
    )
    monkeypatch.setattr(feature_flags.os.path, "exists", lambda path: True)
    monkeypatch.setenv(key, "/etc/fast-litellm/flags.json")
    FeatureFlagManager()
    assert seen == ["/etc/fast-litellm/flags.json"]


@pytest.mark.parametrize(
    "key", ["FAST_LITELLM_FEATURE_CONFIG", "LITELLM_RUST_FEATURE_CONFIG"]
)
def test_config_file_outside_cwd_is_loaded(monkeypatch, tmp_path, key):
    config_path = tmp_path / "flags.json"
    assert os.path.commonpath([str(config_path), os.getcwd()]) != os.getcwd()

    config_path.write_text(
        json.dumps(
            {
                "features": {
                    "rust_routing": {
                        "state": "canary",
                        "rollout_percentage": 25.0,
                        "error_threshold": 42,
                        "performance_threshold_ms": 123.5,
                    },
                    "rust_rate_limiting": {
                        "state": "disabled",
                        "rollout_percentage": 0,
                    },
                }
            }
        )
    )
    monkeypatch.setenv(key, str(config_path))

    manager = FeatureFlagManager()
    routing = manager._features["rust_routing"]
    assert routing.state == FeatureState.CANARY
    assert routing.rollout_percentage == 25.0
    assert routing.error_threshold == 42
    assert routing.performance_threshold_ms == 123.5

    rate_limiting = manager._features["rust_rate_limiting"]
    assert rate_limiting.state == FeatureState.DISABLED
    assert rate_limiting.rollout_percentage == 0.0


def test_config_file_unknown_state_and_non_numeric_percentage_are_skipped(
    monkeypatch, tmp_path, caplog
):
    defaults = FeatureFlagManager()
    default_routing_state = defaults._features["rust_routing"].state
    default_routing_pct = defaults._features["rust_routing"].rollout_percentage

    config_path = tmp_path / "invalid_values.json"
    config_path.write_text(
        json.dumps(
            {
                "features": {
                    "rust_routing": {
                        "state": "not_a_real_state",
                        "rollout_percentage": "fifty",
                        "error_threshold": 99,
                    },
                    "rust_token_counting": {
                        "state": "disabled",
                        "rollout_percentage": True,
                    },
                    "rust_rate_limiting": {
                        "state": "gradual_rollout",
                        "rollout_percentage": 150,
                    },
                }
            }
        )
    )
    monkeypatch.setenv("FAST_LITELLM_FEATURE_CONFIG", str(config_path))

    with caplog.at_level(logging.WARNING, logger="fast_litellm.feature_flags"):
        manager = FeatureFlagManager()

    routing = manager._features["rust_routing"]
    assert routing.state == default_routing_state
    assert routing.rollout_percentage == default_routing_pct
    assert routing.error_threshold == 99

    token_counting = manager._features["rust_token_counting"]
    assert token_counting.state == FeatureState.DISABLED
    assert (
        token_counting.rollout_percentage
        == defaults._features["rust_token_counting"].rollout_percentage
    )

    rate_limiting = manager._features["rust_rate_limiting"]
    assert rate_limiting.state == FeatureState.GRADUAL_ROLLOUT
    assert rate_limiting.rollout_percentage == 100.0

    assert "Unknown state" in caplog.text
    assert "Invalid rollout_percentage" in caplog.text


def test_config_file_missing_and_invalid_json_log_warning(
    monkeypatch, tmp_path, caplog
):
    missing = tmp_path / "does_not_exist.json"
    monkeypatch.setenv("FAST_LITELLM_FEATURE_CONFIG", str(missing))
    with caplog.at_level(logging.WARNING, logger="fast_litellm.feature_flags"):
        FeatureFlagManager()
    assert "Config file not found" in caplog.text

    caplog.clear()
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not valid json")
    monkeypatch.setenv("FAST_LITELLM_FEATURE_CONFIG", str(bad_json))
    with caplog.at_level(logging.WARNING, logger="fast_litellm.feature_flags"):
        FeatureFlagManager()
    assert "Failed to load feature config" in caplog.text
