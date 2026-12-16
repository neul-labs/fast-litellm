"""Optional OpenTelemetry metrics bridge for Fast LiteLLM.

This module is only imported and activated when OpenTelemetry export is
explicitly enabled (via ``FAST_LITELLM_OTEL=1`` or ``fast_litellm.enable_otel()``).
When ``opentelemetry-api`` is not installed, enabling logs a warning and leaves
metric recording as a zero-overhead no-op.
"""

import logging
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

METER_NAME = "fast_litellm"

# OpenTelemetry instrument names
METRIC_DURATION = "fast_litellm.operation.duration"
METRIC_CALLS = "fast_litellm.calls"
METRIC_ERRORS = "fast_litellm.errors"
METRIC_FALLBACKS = "fast_litellm.fallbacks"


def normalize_metric_attributes(
    component: str, metadata: Optional[Dict[str, Any]] = None
) -> Dict[str, str]:
    """Derive ``component`` and ``implementation`` (``rust``/``python``) attributes."""
    implementation = (metadata or {}).get("implementation")
    component_name, inferred_impl = _split_component_name(component)
    if implementation not in ("rust", "python"):
        implementation = inferred_impl
    return {
        "component": component_name,
        "implementation": str(implementation),
    }


def _split_component_name(component: str) -> Tuple[str, str]:
    if component.startswith("python_"):
        return component[len("python_") :], "python"
    if component.startswith("rust_"):
        return component[len("rust_") :], "rust"
    return component, "rust"


class OTelMetricsRecorder:
    """Emits Fast LiteLLM performance and fallback metrics via OpenTelemetry."""

    def __init__(self, meter: Any) -> None:
        self._meter = meter
        self._duration = meter.create_histogram(
            name=METRIC_DURATION,
            unit="ms",
            description="Duration of fast-litellm operations in milliseconds",
        )
        self._calls = meter.create_counter(
            name=METRIC_CALLS,
            unit="{call}",
            description="Total number of calls recorded by fast-litellm",
        )
        self._errors = meter.create_counter(
            name=METRIC_ERRORS,
            unit="{error}",
            description="Total number of failed calls recorded by fast-litellm",
        )
        self._fallbacks = meter.create_counter(
            name=METRIC_FALLBACKS,
            unit="{fallback}",
            description="Total number of fallbacks from Rust to Python",
        )

    def record(
        self,
        component: str,
        duration_ms: float,
        success: bool = True,
        fallback: bool = False,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Record a single operation's duration, call count, error, and fallback."""
        attrs = normalize_metric_attributes(component, metadata)
        self._duration.record(duration_ms, attributes=attrs)
        self._calls.add(1, attributes=attrs)
        if not success:
            self._errors.add(1, attributes=attrs)
        if fallback or bool((metadata or {}).get("fallback", False)):
            self._fallbacks.add(1, attributes=attrs)


def create_otel_recorder(
    meter_provider: Optional[Any] = None,
) -> Optional[OTelMetricsRecorder]:
    """Create an ``OTelMetricsRecorder`` if ``opentelemetry-api`` is installed."""
    try:
        from opentelemetry import metrics as otel_metrics
    except ImportError:
        logger.warning(
            "OpenTelemetry export requested, but 'opentelemetry-api' is not installed. "
            "Install it with: pip install 'fast-litellm[otel]'"
        )
        return None

    if meter_provider is not None:
        meter = meter_provider.get_meter(METER_NAME)
    else:
        meter = otel_metrics.get_meter(METER_NAME)
    return OTelMetricsRecorder(meter)
