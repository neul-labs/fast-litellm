"""Percentage rollout decisions of the Python feature-flag manager."""

import random
import threading

import pytest

from fast_litellm import feature_flags
from fast_litellm.feature_flags import FeatureFlagManager, FeatureState


@pytest.fixture
def rollout(monkeypatch):
    """Return a function that builds a manager with one feature at a percentage."""
    monkeypatch.delenv("LITELLM_ROLLOUT_SECRET", raising=False)

    def make(percentage, state=FeatureState.GRADUAL_ROLLOUT):
        manager = FeatureFlagManager()
        feature = manager._features["rust_routing"]
        feature.state = state
        feature.rollout_percentage = percentage
        feature.dependencies = set()
        return manager

    return make


def _request_ids(count):
    rng = random.Random(114)
    return [f"{rng.getrandbits(128):032x}" for _ in range(count)]


# A secret longer than 64 bytes is over blake2b's key limit.
@pytest.mark.parametrize("secret", [None, "s3cret", "x" * 200])
@pytest.mark.parametrize("percentage", [10.0, 50.0])
def test_rollout_is_repeatable_and_close_to_the_percentage(
    rollout, monkeypatch, secret, percentage
):
    if secret:
        monkeypatch.setenv("LITELLM_ROLLOUT_SECRET", secret)
    request_ids = _request_ids(10_000)

    decisions = [rollout(percentage).is_enabled("rust_routing", i) for i in request_ids]

    again = rollout(percentage)
    assert decisions == [again.is_enabled("rust_routing", i) for i in request_ids]
    assert sum(decisions) / 100 == pytest.approx(percentage, abs=3)


def test_the_secret_changes_which_requests_are_enabled(rollout, monkeypatch):
    request_ids = _request_ids(200)
    manager = rollout(50.0)
    without = [manager.is_enabled("rust_routing", i) for i in request_ids]

    monkeypatch.setenv("LITELLM_ROLLOUT_SECRET", "s3cret")

    assert [manager.is_enabled("rust_routing", i) for i in request_ids] != without


@pytest.mark.parametrize("percentage, enabled", [(0.0, False), (100.0, True)])
def test_the_ends_of_the_range_hold_for_every_request(rollout, percentage, enabled):
    manager = rollout(percentage)

    assert {manager.is_enabled("rust_routing", i) for i in _request_ids(1000)} == {
        enabled
    }


def test_hashing_does_not_hold_the_lock(rollout, monkeypatch):
    manager = rollout(50.0)
    lock_was_free = []

    def bucket(feature_name, request_id):
        def try_lock():
            acquired = manager._lock.acquire(blocking=False)
            lock_was_free.append(acquired)
            if acquired:
                manager._lock.release()

        # The lock is re-entrant, so only another thread can tell if it is held.
        thread = threading.Thread(target=try_lock)
        thread.start()
        thread.join()
        return 1

    monkeypatch.setattr(feature_flags, "_rollout_bucket", bucket)

    assert manager.is_enabled("rust_routing", "request-1")
    assert lock_was_free == [True]
