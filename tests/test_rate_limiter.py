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


def test_named_keys_are_tracked_per_instance():
    a = SimpleRateLimiter(requests_per_minute=60)
    b = SimpleRateLimiter(requests_per_minute=60)

    while a.is_allowed("shared-name"):
        pass

    assert b.is_allowed("shared-name")
