"""Cost of one rollout decision, which conditional mode makes on every request.

Run with ``uv run pytest tests/benchmarks/test_feature_flag_benchmark.py``.
"""

from fast_litellm.feature_flags import FeatureFlagManager, FeatureState


def test_is_enabled_with_request_id(benchmark, monkeypatch):
    monkeypatch.delenv("LITELLM_ROLLOUT_SECRET", raising=False)
    manager = FeatureFlagManager()
    feature = manager._features["rust_routing"]
    feature.state = FeatureState.GRADUAL_ROLLOUT
    feature.rollout_percentage = 50.0

    result = benchmark(manager.is_enabled, "rust_routing", "request-1")

    assert result is manager.is_enabled("rust_routing", "request-1")
