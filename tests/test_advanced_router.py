"""Every strategy of the standalone Rust `AdvancedRouter`, with fake metrics."""

import pytest

import fast_litellm

pytestmark = pytest.mark.skipif(
    not fast_litellm.RUST_ACCELERATION_AVAILABLE, reason="needs the Rust extension"
)


def _deployment(deployment_id, model="gpt-4"):
    return {"model_name": model, "model_info": {"id": deployment_id}}


MODELS = [_deployment("a"), _deployment("b"), _deployment("other", "gpt-3.5-turbo")]


def _picks(router, tries=50, models=MODELS):
    return {
        router.get_available_deployment(models, "gpt-4")["model_info"]["id"]
        for _ in range(tries)
    }


def test_simple_shuffle_uses_every_deployment_and_needs_no_id():
    router = fast_litellm.AdvancedRouter()
    assert router.strategy == "simple_shuffle"
    assert _picks(router, tries=200) == {"a", "b"}

    deployment = {"model_name": "gpt-4"}
    assert router.get_available_deployment([deployment], "gpt-4") is deployment


def test_least_busy_picks_the_deployment_with_fewest_active_requests():
    router = fast_litellm.AdvancedRouter("least_busy")
    router.increment_active("a")
    assert _picks(router) == {"b"}

    router.increment_active("b")
    router.increment_active("b")
    assert _picks(router) == {"a"}

    router.decrement_active("b")
    router.decrement_active("b")
    assert _picks(router) == {"b"}


def test_latency_based_picks_the_fastest_deployment():
    router = fast_litellm.AdvancedRouter("latency_based")
    router.update_metrics("a", latency_ms=300, cost=0.01)
    router.update_metrics("b", latency_ms=100, cost=0.09)
    assert _picks(router) == {"b"}


def test_cost_based_picks_the_cheapest_deployment():
    router = fast_litellm.AdvancedRouter("cost_based")
    router.update_metrics("a", latency_ms=300, cost=0.01)
    router.update_metrics("b", latency_ms=100, cost=0.09)
    assert _picks(router) == {"a"}


@pytest.mark.parametrize("strategy", ["latency_based", "cost_based"])
def test_new_deployments_are_tried_first_and_fast_failures_do_not_win(strategy):
    router = fast_litellm.AdvancedRouter(strategy)
    router.update_metrics("a", latency_ms=300, cost=0.01)
    assert _picks(router) == {"b"}

    router.update_metrics("b", latency_ms=1, success=False)
    assert _picks(router) == {"a"}


def test_get_metrics():
    router = fast_litellm.AdvancedRouter("latency_based")
    router.update_metrics("a", latency_ms=100, cost=0.5)
    router.update_metrics("a", latency_ms=200, cost=0.5)
    router.increment_active("a")
    assert router.get_metrics() == {
        "a": {
            "requests": 2,
            "success_rate": pytest.approx(1.0),
            "latency_ms": pytest.approx(110.0),
            "cost_per_request": pytest.approx(0.5),
            "active_requests": 1,
        }
    }


@pytest.mark.parametrize(
    "strategy", ["simple_shuffle", "least_busy", "latency_based", "cost_based"]
)
def test_no_match_or_blocked_model_returns_none(strategy):
    router = fast_litellm.AdvancedRouter(strategy)
    assert router.get_available_deployment(MODELS, "missing") is None
    assert router.get_available_deployment(MODELS, "gpt-4", ["gpt-4"]) is None


def test_unknown_strategy_raises():
    with pytest.raises(ValueError, match="round_robin.*simple_shuffle"):
        fast_litellm.AdvancedRouter("round_robin")


def test_metric_strategies_need_a_deployment_id():
    router = fast_litellm.AdvancedRouter("least_busy")
    with pytest.raises(ValueError, match="model_info.id"):
        router.get_available_deployment([{"model_name": "gpt-4"}], "gpt-4")


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_metrics_must_be_finite(bad):
    router = fast_litellm.AdvancedRouter("latency_based")
    with pytest.raises(ValueError, match="finite"):
        router.update_metrics("a", latency_ms=bad)
