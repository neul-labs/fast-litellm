"""Measure stable rust_direct dispatch (no real provider or native work).

Run in an unchanged checkout and again with the patch. Use the same Python
interpreter and run several times under similar machine load.
"""

import asyncio
import statistics
import time
import timeit

from fast_litellm import feature_flags
from fast_litellm.enhanced_monkeypatch import (
    AsyncPerformanceWrapper,
    PerformanceWrapper,
)


def identity(value):
    return value


async def async_identity(value):
    return value


def report(name, samples):
    print(f"{name}: {statistics.median(samples):.1f} ns/call (median of 7 runs)")


async def main():
    name = "performance_monitoring"
    if (
        feature_flags._feature_manager._features[name].state
        != feature_flags.FeatureState.ENABLED
    ):
        raise RuntimeError("Run with performance_monitoring enabled")

    wrapper = PerformanceWrapper(identity, identity, name)
    samples = timeit.repeat(lambda: wrapper(42), repeat=7, number=350_000)
    report("sync", [sample * 1e9 / 350_000 for sample in samples])

    wrapper = AsyncPerformanceWrapper(async_identity, async_identity, name)
    samples = []
    for _ in range(7):
        start = time.perf_counter_ns()
        for i in range(250_000):
            await wrapper(i)
        samples.append((time.perf_counter_ns() - start) / 250_000)
    report("async", samples)


if __name__ == "__main__":
    asyncio.run(main())
