"""Tests for the Rust SimpleRateLimiter.

Each SimpleRateLimiter instance must enforce its own limits: creating a second
limiter must not change the first one's limits or reset its counters.
"""

import pytest

_rust = pytest.importorskip("fast_litellm._rust")
SimpleRateLimiter = _rust.SimpleRateLimiter


def _allowed_in_a_row(limiter, attempts):
    """Count how many back-to-back requests the limiter allows."""
    return sum(1 for _ in range(attempts) if limiter.is_allowed())


def test_instances_enforce_their_own_limits():
    # 60 rpm gives a burst of 6 (minute limit / 10, at least 5).
    strict = SimpleRateLimiter(requests_per_minute=60)
    # 6000 rpm gives a burst of 600; it must not loosen the first limiter.
    loose = SimpleRateLimiter(requests_per_minute=6000)

    assert _allowed_in_a_row(strict, 50) == 6
    assert _allowed_in_a_row(loose, 50) == 50


def test_new_instance_does_not_reset_another_instances_counters():
    first = SimpleRateLimiter(requests_per_minute=60)
    assert _allowed_in_a_row(first, 50) == 6
    assert not first.is_allowed()

    SimpleRateLimiter(requests_per_minute=60)

    assert not first.is_allowed()


def test_instances_do_not_share_a_bucket():
    a = SimpleRateLimiter(requests_per_minute=60)
    b = SimpleRateLimiter(requests_per_minute=60)

    assert _allowed_in_a_row(a, 50) == 6
    # Draining a must leave b's burst untouched.
    assert _allowed_in_a_row(b, 50) == 6


def test_named_key_uses_instance_limits_on_first_check():
    limiter = SimpleRateLimiter(requests_per_minute=60)
    result = limiter.check("user-a")

    assert result["allowed"] is True
    assert result["remaining_requests"] == 5
    config = limiter.get_stats()["user-a"]["config"]
    assert config["requests_per_minute"] == 60
    assert config["burst_size"] == 6


def test_named_keys_are_tracked_per_instance():
    a = SimpleRateLimiter(requests_per_minute=60)
    b = SimpleRateLimiter(requests_per_minute=60)

    while a.is_allowed("shared-name"):
        pass

    assert b.is_allowed("shared-name")


def test_cleanup_idle_evicts_10000_keys_with_zero_threshold():
    limiter = SimpleRateLimiter(requests_per_minute=60)
    for i in range(10_000):
        limiter.check(f"key-{i}")

    assert len(limiter.get_stats()) >= 10_000
    removed = limiter.cleanup_idle(0)

    assert removed >= 10_000
    assert limiter.get_stats() == {}


def test_remove_key_evicts_single_key_and_resets_state():
    limiter = SimpleRateLimiter(requests_per_minute=60)
    while limiter.is_allowed("user-a"):
        pass
    assert not limiter.is_allowed("user-a")
    assert limiter.is_allowed("user-b")

    assert limiter.remove_key("user-a") is True
    assert limiter.remove_key("user-a") is False

    stats = limiter.get_stats()
    assert "user-a" not in stats
    assert "user-b" in stats

    # Re-checking after removal starts with a fresh bucket using instance defaults.
    allowed_after_reset = sum(1 for _ in range(10) if limiter.is_allowed("user-a"))
    assert allowed_after_reset == 6


def test_cleanup_idle_keeps_recently_seen_keys():
    limiter = SimpleRateLimiter(requests_per_minute=60)
    assert limiter.is_allowed("recent-user")

    assert limiter.cleanup_idle(60_000) == 0
    assert "recent-user" in limiter.get_stats()


def test_module_level_rate_limit_cleanup():
    key = "test-module-cleanup-key"
    result = _rust.check_rate_limit(key)
    assert result["allowed"] is True
    assert key in _rust.get_rate_limit_stats()

    assert _rust.cleanup_idle_rate_limits(60_000) == 0
    assert key in _rust.get_rate_limit_stats()

    assert _rust.remove_rate_limit_key(key) is True
    assert key not in _rust.get_rate_limit_stats()
