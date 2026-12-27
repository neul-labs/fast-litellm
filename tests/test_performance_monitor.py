"""Tests for the Python PerformanceMonitor, the fallback without the Rust extension."""

import csv
import io
import json
import random

import pytest

from fast_litellm.performance_monitor import PerformanceMonitor


@pytest.fixture
def monitor():
    monitor = PerformanceMonitor(enable_alerts=False)
    yield monitor
    monitor.shutdown()


def _record(monitor, component, durations, success=True):
    for duration in durations:
        monitor.record_metric(component, "op", duration, success=success)


def test_unknown_component_has_no_stats(monitor):
    assert monitor.get_component_stats("rust_routing") is None
    assert monitor.get_all_stats() == {}


def test_record_metric_updates_counts_and_averages(monitor):
    _record(monitor, "rust_routing", [10.0, 20.0, 30.0])
    _record(monitor, "rust_routing", [40.0], success=False)

    stats = monitor.get_component_stats("rust_routing")
    assert stats.total_calls == 4
    assert stats.successful_calls == 3
    assert stats.failed_calls == 1
    assert stats.avg_duration_ms == pytest.approx(25.0)
    assert stats.min_duration_ms == 10.0
    assert stats.max_duration_ms == 40.0
    assert stats.error_rate == pytest.approx(25.0)
    assert stats.last_updated is not None


def test_components_are_kept_apart(monitor):
    _record(monitor, "rust_routing", [1.0])
    _record(monitor, "python_routing", [5.0, 7.0])

    stats = monitor.get_all_stats()
    assert set(stats) == {"rust_routing", "python_routing"}
    assert stats["rust_routing"].total_calls == 1
    assert stats["python_routing"].avg_duration_ms == pytest.approx(6.0)


def test_percentiles_of_100_known_samples(monitor):
    samples = [float(n) for n in range(1, 101)]
    random.Random(0).shuffle(samples)  # the order of arrival must not matter
    _record(monitor, "rust_routing", samples)

    stats = monitor.get_component_stats("rust_routing")
    assert stats.p95_duration_ms == 95.0
    assert stats.p99_duration_ms == 99.0


def test_percentiles_need_20_samples(monitor):
    _record(monitor, "rust_routing", [10.0] * 19)
    assert monitor.get_component_stats("rust_routing").p95_duration_ms == 0.0

    _record(monitor, "rust_routing", [10.0])
    assert monitor.get_component_stats("rust_routing").p95_duration_ms == 10.0


def test_only_the_newest_metrics_are_kept():
    monitor = PerformanceMonitor(max_metrics_per_component=3, enable_alerts=False)
    try:
        _record(monitor, "rust_routing", [100.0, 1.0, 2.0, 3.0])
        stats = monitor.get_component_stats("rust_routing")
        assert stats.total_calls == 3
        assert stats.max_duration_ms == 3.0
    finally:
        monitor.shutdown()


def test_compare_performance_reports_speedup(monitor):
    _record(monitor, "rust_routing", [2.0] * 20)
    _record(monitor, "python_routing", [10.0] * 19)
    _record(monitor, "python_routing", [10.0], success=False)

    comparison = monitor.compare_performance("rust_routing", "python_routing")
    assert comparison["speed_improvement"]["avg_latency"] == pytest.approx(5.0)
    assert comparison["speed_improvement"]["p95_latency"] == pytest.approx(5.0)
    assert comparison["reliability"]["reliability_improvement"] == pytest.approx(5.0)
    assert comparison["rust_stats"]["total_calls"] == 20


def test_compare_performance_needs_both_components(monitor):
    _record(monitor, "rust_routing", [2.0])
    assert "error" in monitor.compare_performance("rust_routing", "python_routing")


def test_export_json(monitor):
    _record(monitor, "rust_routing", [1.0, 3.0])
    _record(monitor, "python_routing", [5.0])

    data = json.loads(monitor.export_metrics())
    assert set(data["component_stats"]) == {"rust_routing", "python_routing"}
    assert data["component_stats"]["rust_routing"]["avg_duration_ms"] == 2.0
    assert "raw_metrics" not in data

    data = json.loads(monitor.export_metrics("rust_routing", include_raw_metrics=True))
    assert set(data["component_stats"]) == {"rust_routing"}
    durations = [m["duration_ms"] for m in data["raw_metrics"]["rust_routing"]]
    assert durations == [1.0, 3.0]


def test_export_csv(monitor):
    _record(monitor, "rust_routing", [1.0, 3.0])
    _record(monitor, "python_routing", [5.0], success=False)

    rows = list(csv.DictReader(io.StringIO(monitor.export_metrics(format="csv"))))
    assert [row["component"] for row in rows] == ["rust_routing", "python_routing"]
    assert rows[0]["total_calls"] == "2"
    assert float(rows[0]["avg_duration_ms"]) == 2.0
    assert rows[1]["failed_calls"] == "1"


def test_export_rejects_unknown_format(monitor):
    with pytest.raises(ValueError, match="xml"):
        monitor.export_metrics(format="xml")


def test_reset_one_component(monitor):
    _record(monitor, "rust_routing", [1.0])
    _record(monitor, "python_routing", [5.0])

    monitor.reset_metrics("rust_routing")
    assert monitor.get_component_stats("rust_routing") is None
    assert monitor.get_component_stats("python_routing").total_calls == 1

    # Old samples must not come back with the next one.
    _record(monitor, "rust_routing", [9.0])
    assert monitor.get_component_stats("rust_routing").avg_duration_ms == 9.0


def test_reset_all_components(monitor):
    _record(monitor, "rust_routing", [1.0])
    _record(monitor, "python_routing", [5.0])

    monitor.reset_metrics()
    assert monitor.get_all_stats() == {}
    assert json.loads(monitor.export_metrics())["component_stats"] == {}


def test_shutdown_stops_the_cleanup_thread():
    monitor = PerformanceMonitor(enable_alerts=False)
    assert monitor._cleanup_thread.is_alive()
    monitor.shutdown()
    assert not monitor._cleanup_thread.is_alive()


def test_alert_requires_sustained_violation_and_rearms():
    from datetime import datetime, timedelta

    class Clock(datetime):
        current = datetime(2026, 1, 1)

        @classmethod
        def now(cls):
            return cls.current

    monitor = PerformanceMonitor(max_metrics_per_component=1, clock=Clock.now)
    try:
        component = "rust_routing"
        for elapsed, duration, expected in [
            # Recovery before the first minute must restart the timer.
            (-60, 600, 0),
            (-1, 100, 0),
            (0, 600, 0),
            (59, 600, 0),
            (60, 600, 1),
            (61, 600, 1),
            (62, 100, 1),
            (63, 600, 1),
            (122, 600, 1),
            (123, 600, 2),
        ]:
            Clock.current = datetime(2026, 1, 1) + timedelta(seconds=elapsed)
            monitor.record_metric(component, "route", duration)
            assert len(monitor._alert_history) == expected
    finally:
        monitor.shutdown()


@pytest.mark.parametrize("reset_all", [False, True])
def test_reset_discards_pending_and_fired_alert_state(reset_all):
    from datetime import datetime, timedelta

    now = datetime(2026, 1, 1)
    monitor = PerformanceMonitor(max_metrics_per_component=1, clock=lambda: now)
    try:
        monitor.record_metric("rust_routing", "route", 600)
        now += timedelta(seconds=60)
        monitor.record_metric("rust_routing", "route", 600)
        assert len(monitor._alert_history) == 1

        monitor.reset_metrics(None if reset_all else "rust_routing")
        prior = len(monitor._alert_history)
        monitor.record_metric("rust_routing", "route", 600)
        assert len(monitor._alert_history) == prior
        now += timedelta(seconds=60)
        monitor.record_metric("rust_routing", "route", 600)
        assert len(monitor._alert_history) == prior + 1
    finally:
        monitor.shutdown()
