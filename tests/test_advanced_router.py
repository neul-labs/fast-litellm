"""Tests for the standalone Rust-backed AdvancedRouter strategies."""

import pytest

from fast_litellm import AdvancedRouter


def _deployments():
    return [
        {
            "model_name": "gpt-4",
            "model_info": {"id": "dep-a"},
            "litellm_params": {"model": "openai/gpt-4"},
        },
        {
            "model_name": "gpt-4",
            "model_info": {"id": "dep-b"},
            "litellm_params": {"model": "azure/gpt-4"},
        },
        {
            "model_name": "gpt-3.5-turbo",
            "model_info": {"id": "dep-c"},
            "litellm_params": {"model": "openai/gpt-3.5-turbo"},
        },
    ]


def test_unknown_strategy_raises_value_error():
    with pytest.raises(ValueError, match="Unknown routing strategy"):
        AdvancedRouter(strategy="not_a_strategy")


def test_simple_shuffle_filters_matching_and_blocked():
    router = AdvancedRouter(strategy="simple_shuffle")
    deployments = _deployments()

    chosen_ids = {
        router.get_available_deployment(deployments, "gpt-4")["model_info"]["id"]
        for _ in range(30)
    }
    assert chosen_ids.issubset({"dep-a", "dep-b"})
    assert len(chosen_ids) == 2

    assert router.get_available_deployment(deployments, "missing") is None
    assert (
        router.get_available_deployment(deployments, "gpt-4", blocked_models=["gpt-4"])
        is None
    )


def test_least_busy_selects_fewest_active_requests():
    router = AdvancedRouter(strategy="least_busy")
    assert router.strategy == "least_busy"
    deployments = _deployments()

    # Mark dep-a busy before update_metrics has ever been called for it
    router.increment_active("dep-a")
    router.increment_active("dep-a")
    selected = router.get_available_deployment(deployments, "gpt-4")
    assert selected is not None
    assert selected["model_info"]["id"] == "dep-b"

    # Now make dep-b busier than dep-a
    router.increment_active("dep-b")
    router.increment_active("dep-b")
    router.increment_active("dep-b")
    selected = router.get_available_deployment(deployments, "gpt-4")
    assert selected is not None
    assert selected["model_info"]["id"] == "dep-a"

    # Decrement dep-b back below dep-a
    router.decrement_active("dep-b")
    router.decrement_active("dep-b")
    selected = router.get_available_deployment(deployments, "gpt-4")
    assert selected is not None
    assert selected["model_info"]["id"] == "dep-b"


def test_latency_based_selects_lowest_latency():
    router = AdvancedRouter(strategy="latency_based")
    assert router.strategy == "latency_based"
    deployments = _deployments()

    router.update_metrics("dep-a", latency_ms=250.0, success=True, cost=0.01)
    router.update_metrics("dep-b", latency_ms=40.0, success=True, cost=0.05)

    for _ in range(10):
        selected = router.get_available_deployment(deployments, "gpt-4")
        assert selected is not None
        assert selected["model_info"]["id"] == "dep-b"


def test_latency_based_ignores_active_only_entries_for_latency():
    router = AdvancedRouter(strategy="latency_based")
    deployments = _deployments()

    # dep-a has only active request count, no latency sample yet
    router.increment_active("dep-a")
    router.update_metrics("dep-b", latency_ms=80.0, success=True, cost=0.02)

    selected = router.get_available_deployment(deployments, "gpt-4")
    assert selected is not None
    assert selected["model_info"]["id"] == "dep-b"

    # First latency sample for dep-a sets its value directly without EMA bias
    router.update_metrics("dep-a", latency_ms=20.0, success=True, cost=0.02)
    selected = router.get_available_deployment(deployments, "gpt-4")
    assert selected is not None
    assert selected["model_info"]["id"] == "dep-a"


def test_cost_based_selects_lowest_cost():
    router = AdvancedRouter(strategy="cost_based")
    assert router.strategy == "cost_based"
    deployments = _deployments()

    router.update_metrics("dep-a", latency_ms=50.0, success=True, cost=0.08)
    router.update_metrics("dep-b", latency_ms=200.0, success=True, cost=0.005)

    for _ in range(10):
        selected = router.get_available_deployment(deployments, "gpt-4")
        assert selected is not None
        assert selected["model_info"]["id"] == "dep-b"


def test_get_metrics_returns_recorded_values():
    router = AdvancedRouter(strategy="latency_based")
    router.update_metrics("dep-a", latency_ms=120.0, success=True, cost=0.03)
    router.increment_active("dep-a")

    metrics = router.get_metrics()
    assert "dep-a" in metrics
    assert metrics["dep-a"]["latency_ms"] == pytest.approx(120.0)
    assert metrics["dep-a"]["cost_per_request"] == pytest.approx(0.03)
    assert metrics["dep-a"]["success_rate"] == pytest.approx(1.0)
    assert metrics["dep-a"]["active_requests"] == 1


def test_fallback_to_endpoint_key_when_model_info_missing():
    router = AdvancedRouter(strategy="cost_based")
    deployments = [
        {"model_name": "gpt-4", "endpoint": "https://expensive.example"},
        {"model_name": "gpt-4", "endpoint": "https://cheap.example"},
    ]

    router.update_metrics("https://expensive.example", 50.0, True, 0.10)
    router.update_metrics("https://cheap.example", 50.0, True, 0.01)

    selected = router.get_available_deployment(deployments, "gpt-4")
    assert selected is not None
    assert selected["endpoint"] == "https://cheap.example"
