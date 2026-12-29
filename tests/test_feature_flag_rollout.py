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
    message = f"{feature_name}:{request_id}".encode()
    if secret is None:
        monkeypatch.delenv("LITELLM_ROLLOUT_SECRET", raising=False)
        digest = hashlib.pbkdf2_hmac(
            "sha256", message, b"fast-litellm-rollout-salt", 1000
        )
    else:
        monkeypatch.setenv("LITELLM_ROLLOUT_SECRET", secret)
        digest = hmac.digest(secret.encode(), message, "sha256")
    bucket = int.from_bytes(digest[:4], "big") % 100 + 1

    manager = FeatureFlagManager()
    manager._features[feature_name].rollout_percentage = bucket - 1
    assert not manager.is_enabled(feature_name, request_id)
    manager._features[feature_name].rollout_percentage = bucket
    assert manager.is_enabled(feature_name, request_id)
