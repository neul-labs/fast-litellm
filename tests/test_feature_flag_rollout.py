"""Regression coverage for request-ID rollout bucketing."""

import hashlib
import hmac

import pytest

from fast_litellm.feature_flags import FeatureFlagManager


@pytest.mark.parametrize("secret", [None, "test-secret"])
def test_request_id_rollout_bucket(monkeypatch, secret):
    feature_name = "rust_routing"
    request_id = "test-request"
    for key in (
        "FAST_LITELLM_ENABLED",
        "FAST_LITELLM_DISABLE_ALL",
        "LITELLM_RUST_DISABLE_ALL",
        "FAST_LITELLM_FEATURE_CONFIG",
        "LITELLM_RUST_FEATURE_CONFIG",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("FAST_LITELLM_RUST_ROUTING", "rollout:50")
    if secret is None:
        monkeypatch.delenv("LITELLM_ROLLOUT_SECRET", raising=False)
    else:
        monkeypatch.setenv("LITELLM_ROLLOUT_SECRET", secret)
    from fast_litellm.feature_flags import rollout_bucket

    bucket = rollout_bucket(feature_name, request_id)

    manager = FeatureFlagManager()
    manager._features[feature_name].rollout_percentage = bucket - 1
    assert not manager.is_enabled(feature_name, request_id)
    manager._features[feature_name].rollout_percentage = bucket
    assert manager.is_enabled(feature_name, request_id)
