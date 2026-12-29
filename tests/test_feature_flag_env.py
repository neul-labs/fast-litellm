"""Environment variable overrides for the Python feature-flag manager."""

import logging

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
        ("shadow", FeatureState.SHADOW, 100.0),
        ("shadow:20", FeatureState.SHADOW, 20.0),
        ("shadow:150", FeatureState.SHADOW, 100.0),
        ("Canary:10", FeatureState.CANARY, 10.0),
        ("ROLLOUT:5", FeatureState.GRADUAL_ROLLOUT, 5.0),
        ("SHADOW", FeatureState.SHADOW, 100.0),
    ],
)
def test_feature_override(monkeypatch, prefix, value, state, percentage):
    monkeypatch.setenv(f"{prefix}RUST_ROUTING", value)
    feature = _feature()
    assert feature.state == state
    assert feature.rollout_percentage == percentage


@pytest.mark.parametrize("prefix", ["FAST_LITELLM_", "LITELLM_RUST_"])
@pytest.mark.parametrize("value", ["maybe", "canary:lots", "rollout:", "shadow:lots"])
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


def _write_config(tmp_path, features):
    import json

    path = tmp_path / "flags.json"
    path.write_text(json.dumps({"features": features}))
    return path


def test_config_file_outside_cwd_is_applied(monkeypatch, tmp_path):
    # tmp_path is outside the working directory, like /etc/fast-litellm/.
    path = _write_config(
        tmp_path,
        {"rust_routing": {"state": "enabled", "rollout_percentage": 100}},
    )
    monkeypatch.setenv("FAST_LITELLM_FEATURE_CONFIG", str(path))
    feature = _feature()
    assert feature.state == FeatureState.ENABLED
    assert feature.rollout_percentage == 100.0


@pytest.mark.parametrize(
    "entry",
    [
        {"state": "sometimes", "rollout_percentage": 10},
        {"state": "canary", "rollout_percentage": "lots"},
        {"state": "canary", "rollout_percentage": True},
        "not-an-object",
    ],
)
def test_invalid_config_entry_is_logged_and_skipped(
    monkeypatch, tmp_path, caplog, entry
):
    default = _feature()
    path = _write_config(
        tmp_path,
        {
            "rust_routing": entry,
            "performance_monitoring": {"state": "disabled"},
        },
    )
    monkeypatch.setenv("FAST_LITELLM_FEATURE_CONFIG", str(path))
    with caplog.at_level(logging.WARNING, logger="fast_litellm.feature_flags"):
        manager = FeatureFlagManager()
    feature = manager._features["rust_routing"]
    assert (feature.state, feature.rollout_percentage) == (
        default.state,
        default.rollout_percentage,
    )
    # A bad entry does not stop the valid ones from applying.
    assert manager._features["performance_monitoring"].state == FeatureState.DISABLED
    assert "Skipping feature 'rust_routing'" in caplog.text


def test_missing_config_file_is_logged(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("FAST_LITELLM_FEATURE_CONFIG", str(tmp_path / "missing.json"))
    with caplog.at_level(logging.WARNING, logger="fast_litellm.feature_flags"):
        FeatureFlagManager()
    assert "Failed to load feature config" in caplog.text


@pytest.mark.parametrize("name", ["rust_routing", "rust_token_counting"])
@pytest.mark.parametrize("partial_config", [False, True])
def test_rust_patches_are_opt_in(monkeypatch, tmp_path, name, partial_config):
    if partial_config:
        config = _write_config(tmp_path, {name: {"error_threshold": 7}})
        monkeypatch.setenv("FAST_LITELLM_FEATURE_CONFIG", str(config))
    manager = FeatureFlagManager()
    assert not manager.is_enabled(name)
    assert manager._features[name].state == FeatureState.DISABLED


@pytest.mark.parametrize("name", ["rust_routing", "rust_token_counting"])
def test_explicit_rust_opt_in(monkeypatch, name, tmp_path):
    monkeypatch.setenv(f"FAST_LITELLM_{name.upper()}", "true")
    assert FeatureFlagManager().is_enabled(name)
    monkeypatch.delenv(f"FAST_LITELLM_{name.upper()}")
    config = _write_config(tmp_path, {name: {"state": "enabled"}})
    monkeypatch.setenv("FAST_LITELLM_FEATURE_CONFIG", str(config))
    assert FeatureFlagManager().is_enabled(name)


def test_default_dependencies_are_independent():
    first = feature_flags.FeatureConfig("first", FeatureState.ENABLED)
    second = feature_flags.FeatureConfig("second", FeatureState.ENABLED)

    assert first.dependencies is not second.dependencies
    first.dependencies.add("base")
    assert second.dependencies == set()


def test_explicit_none_dependencies_become_an_empty_set():
    # Older callers may still pass None explicitly.
    config = feature_flags.FeatureConfig(
        "child",
        FeatureState.ENABLED,
        dependencies=None,  # type: ignore[arg-type]
    )
    assert config.dependencies == set()


def test_enabled_feature_requires_its_dependency():
    manager = FeatureFlagManager()
    dependencies = {"base"}
    child = feature_flags.FeatureConfig(
        "child", FeatureState.ENABLED, dependencies=dependencies
    )
    base = feature_flags.FeatureConfig("base", FeatureState.DISABLED)
    manager._features.update(base=base, child=child)

    assert child.dependencies is dependencies
    assert not manager.is_enabled("child")
    base.state = FeatureState.ENABLED
    assert manager.is_enabled("child")


@pytest.mark.parametrize("prefix", ["FAST_LITELLM_", "LITELLM_RUST_"])
def test_standalone_features_are_not_patch_flags(monkeypatch, tmp_path, prefix):
    removed = {"rust_rate_limiting", "rust_connection_pooling", "batch_token_counting"}
    for name in removed:
        monkeypatch.setenv(prefix + name.upper(), "enabled")
    entries = {name: {"state": "enabled"} for name in removed}
    entries["performance_monitoring"] = {"state": "disabled"}
    path = _write_config(tmp_path, entries)
    monkeypatch.setenv("FAST_LITELLM_FEATURE_CONFIG", str(path))

    manager = FeatureFlagManager()
    assert all(not manager.is_enabled(name) for name in removed)
    features = manager.get_status()["features"]
    assert removed.isdisjoint(features)
    assert features["performance_monitoring"]["state"] == FeatureState.DISABLED.value
