"""Tests for the temporary_disable_feature context manager."""

import pytest

from fast_litellm.enhanced_monkeypatch import temporary_disable_feature
from fast_litellm.feature_flags import FeatureState, _feature_manager, is_enabled

FEATURE = "performance_monitoring"


@pytest.fixture
def enabled_feature():
    """Enable the feature, and put its state back afterwards."""
    with _feature_manager._lock:
        original = _feature_manager._features[FEATURE].state
        _feature_manager._set_state(
            _feature_manager._features[FEATURE], FeatureState.ENABLED
        )
    yield
    with _feature_manager._lock:
        _feature_manager._set_state(_feature_manager._features[FEATURE], original)


def test_feature_is_disabled_inside_and_restored_after(enabled_feature):
    assert is_enabled(FEATURE)

    with temporary_disable_feature(FEATURE):
        assert not is_enabled(FEATURE)

    assert is_enabled(FEATURE)


def test_state_is_restored_when_the_block_raises(enabled_feature):
    with pytest.raises(ValueError, match="boom"):
        with temporary_disable_feature(FEATURE):
            assert not is_enabled(FEATURE)
            raise ValueError("boom")

    assert is_enabled(FEATURE)


def test_unknown_feature_is_a_no_op():
    with temporary_disable_feature("no_such_feature"):
        pass
