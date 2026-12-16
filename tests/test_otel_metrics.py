"""Unit tests for optional OpenTelemetry metrics export."""

import builtins
import logging
import sys

import pytest

import fast_litellm
from fast_litellm import performance_monitor
from fast_litellm.otel import (
    METRIC_CALLS,
    METRIC_DURATION,
    METRIC_ERRORS,
    METRIC_FALLBACKS,
)
from fast_litellm.performance_monitor import PerformanceMonitor


def _collect_metrics(reader):
    """Flatten InMemoryMetricReader output into {metric_name: list[data_points]}."""
    data = reader.get_metrics_data()
    collected = {}
    if data is None:
        return collected
    for resource_metric in data.resource_metrics:
        for scope_metric in resource_metric.scope_metrics:
            for metric in scope_metric.metrics:
                collected[metric.name] = list(metric.data.data_points)
    return collected


def test_otel_disabled_by_default_has_no_overhead(monkeypatch):
    """When FAST_LITELLM_OTEL is unset, PerformanceMonitor does not activate OTel."""
    monkeypatch.delenv("FAST_LITELLM_OTEL", raising=False)
    monitor = PerformanceMonitor(enable_alerts=False)
    assert monitor._otel_recorder is None

    # Recording metrics works normally without touching OpenTelemetry
    monitor.record_metric("rust_routing", "route", 1.25, success=True)
    stats = monitor.get_component_stats("rust_routing")
    assert stats.total_calls == 1


def test_enable_otel_emits_histogram_and_counters():
    """enable_otel() emits duration histogram plus calls, errors, and fallbacks counters."""
    sdk_metrics = pytest.importorskip("opentelemetry.sdk.metrics")
    sdk_export = pytest.importorskip("opentelemetry.sdk.metrics.export")

    reader = sdk_export.InMemoryMetricReader()
    provider = sdk_metrics.MeterProvider(metric_readers=[reader])

    monitor = PerformanceMonitor(enable_alerts=False)
    assert monitor.enable_otel(meter_provider=provider) is True

    # 1. Successful Rust call
    monitor.record_metric("rust_routing", "route_request", 2.5, success=True)
    # 2. Failed Rust call that fell back to Python
    monitor.record_metric(
        "rust_routing", "route_request", 5.0, success=False, fallback=True
    )
    # 3. Python call with metadata fallback flag
    monitor.record_metric(
        "python_token_counting",
        "count_tokens",
        10.0,
        success=True,
        metadata={"fallback": True},
    )

    emitted = _collect_metrics(reader)
    assert METRIC_DURATION in emitted
    assert METRIC_CALLS in emitted
    assert METRIC_ERRORS in emitted
    assert METRIC_FALLBACKS in emitted

    calls_by_attrs = {
        (dp.attributes["component"], dp.attributes["implementation"]): dp.value
        for dp in emitted[METRIC_CALLS]
    }
    assert calls_by_attrs[("routing", "rust")] == 2
    assert calls_by_attrs[("token_counting", "python")] == 1

    errors_by_attrs = {
        (dp.attributes["component"], dp.attributes["implementation"]): dp.value
        for dp in emitted[METRIC_ERRORS]
    }
    assert errors_by_attrs == {("routing", "rust"): 1}

    fallbacks_by_attrs = {
        (dp.attributes["component"], dp.attributes["implementation"]): dp.value
        for dp in emitted[METRIC_FALLBACKS]
    }
    assert fallbacks_by_attrs[("routing", "rust")] == 1
    assert fallbacks_by_attrs[("token_counting", "python")] == 1

    duration_by_attrs = {
        (dp.attributes["component"], dp.attributes["implementation"]): (
            dp.count,
            dp.sum,
        )
        for dp in emitted[METRIC_DURATION]
    }
    assert duration_by_attrs[("routing", "rust")] == (2, pytest.approx(7.5))
    assert duration_by_attrs[("token_counting", "python")] == (
        1,
        pytest.approx(10.0),
    )

    monitor.disable_otel()
    assert monitor._otel_recorder is None


def test_global_enable_otel_via_public_api():
    """fast_litellm.enable_otel() wires the global performance monitor."""
    sdk_metrics = pytest.importorskip("opentelemetry.sdk.metrics")
    sdk_export = pytest.importorskip("opentelemetry.sdk.metrics.export")

    reader = sdk_export.InMemoryMetricReader()
    provider = sdk_metrics.MeterProvider(metric_readers=[reader])

    try:
        assert fast_litellm.enable_otel(meter_provider=provider) is True
        performance_monitor.record_performance(
            "rust_rate_limiting", "check", 0.4, success=True
        )
        emitted = _collect_metrics(reader)
        calls_by_attrs = {
            (dp.attributes["component"], dp.attributes["implementation"]): dp.value
            for dp in emitted[METRIC_CALLS]
        }
        assert calls_by_attrs[("rate_limiting", "rust")] >= 1
    finally:
        fast_litellm.disable_otel()


def test_env_var_auto_enables_otel(monkeypatch):
    """FAST_LITELLM_OTEL=1 auto-enables OTel when PerformanceMonitor initializes."""
    otel_metrics = pytest.importorskip("opentelemetry.metrics")
    sdk_metrics = pytest.importorskip("opentelemetry.sdk.metrics")
    sdk_export = pytest.importorskip("opentelemetry.sdk.metrics.export")

    reader = sdk_export.InMemoryMetricReader()
    provider = sdk_metrics.MeterProvider(metric_readers=[reader])
    monkeypatch.setattr(otel_metrics, "get_meter", provider.get_meter)
    monkeypatch.setenv("FAST_LITELLM_OTEL", "1")

    monitor = PerformanceMonitor(enable_alerts=False)
    assert monitor._otel_recorder is not None

    monitor.record_metric("rust_connection_pooling", "acquire", 1.0, success=True)
    emitted = _collect_metrics(reader)
    calls_by_attrs = {
        (dp.attributes["component"], dp.attributes["implementation"]): dp.value
        for dp in emitted[METRIC_CALLS]
    }
    assert calls_by_attrs[("connection_pooling", "rust")] == 1


def test_missing_opentelemetry_logs_warning_and_returns_false(monkeypatch, caplog):
    """If opentelemetry-api is not installed, enable_otel() returns False cleanly."""
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "opentelemetry" or name.startswith("opentelemetry."):
            raise ImportError("No module named 'opentelemetry'")
        return real_import(name, *args, **kwargs)

    for mod in list(sys.modules):
        if mod == "opentelemetry" or mod.startswith("opentelemetry."):
            monkeypatch.delitem(sys.modules, mod)
    monkeypatch.setattr(builtins, "__import__", fake_import)

    monitor = PerformanceMonitor(enable_alerts=False)
    with caplog.at_level(logging.WARNING, logger="fast_litellm.otel"):
        assert monitor.enable_otel() is False

    assert "opentelemetry-api" in caplog.text
    # Metric recording still succeeds as a no-op for OTel
    monitor.record_metric("rust_routing", "route", 1.0, success=True)
