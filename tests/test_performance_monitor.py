"""Tests for the Python PerformanceMonitor, the fallback without the Rust extension."""

import csv
import io
import json
import multiprocessing
import random
import subprocess
import sys
import threading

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


def test_import_starts_no_cleanup_thread():
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import threading; "
            "import fast_litellm; from fast_litellm import performance_monitor; "
            "assert performance_monitor._performance_monitor._cleanup_thread is None; "
            "assert all("
            "m._cleanup_thread is None for m in performance_monitor._monitors); "
            "assert not any("
            "t.name == performance_monitor._CLEANUP_THREAD_NAME "
            "for t in threading.enumerate())",
        ],
        check=True,
        timeout=60,
    )


def test_shutdown_before_first_metric(monitor):
    assert monitor._cleanup_thread is None
    monitor.shutdown()
    assert monitor._cleanup_thread is None


def test_shutdown_stops_the_cleanup_thread(monitor):
    monitor.record_metric("worker", "op", 1.0)
    thread = monitor._cleanup_thread
    assert thread.is_alive()
    assert thread.name == "fast-litellm-monitor-cleanup"
    monitor.shutdown()
    assert not thread.is_alive()


def _record_in_worker(monitor):
    inherited = monitor._cleanup_thread
    try:
        monitor.record_metric("worker", "op", 1.0)
        thread = monitor._cleanup_thread
        assert thread is not inherited
        assert thread.is_alive()
        monitor.record_metric("worker", "op", 2.0)
        assert monitor._cleanup_thread is thread
        assert thread.is_alive()
    finally:
        monitor.shutdown()


@pytest.mark.skipif(
    "fork" not in multiprocessing.get_all_start_methods(), reason="requires fork"
)
@pytest.mark.parametrize("parent_active", [False, True])
def test_forked_worker_starts_one_cleanup_thread(monitor, parent_active):
    if parent_active:
        monitor.record_metric("parent", "op", 1.0)
    _check_forked_worker(monitor)


@pytest.mark.skipif(
    "fork" not in multiprocessing.get_all_start_methods(), reason="requires fork"
)
def test_fork_while_another_thread_holds_monitor_lock(monitor):
    locked = threading.Event()
    release = threading.Event()

    def hold_lock():
        with monitor._lock:
            locked.set()
            release.wait(timeout=20)

    helper = threading.Thread(target=hold_lock, daemon=True)
    helper.start()
    try:
        assert locked.wait(timeout=5)
        _check_forked_worker(monitor)
    finally:
        release.set()
        helper.join(timeout=5)
    assert not helper.is_alive()


def _check_forked_worker(monitor):
    worker = multiprocessing.get_context("fork").Process(
        target=_record_in_worker, args=(monitor,)
    )
    worker.start()
    try:
        worker.join(timeout=10)
        assert worker.exitcode == 0
    finally:
        if worker.is_alive():
            worker.kill()
            worker.join(timeout=5)
