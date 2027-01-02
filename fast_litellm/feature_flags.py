"""
Feature flag system for LiteLLM Rust acceleration.

This module provides a flexible feature flag system that allows for gradual
rollout of Rust acceleration features with automatic degradation capabilities.
"""

import hashlib
import hmac
import json
import logging
import os
import threading
from dataclasses import dataclass, field
from enum import Enum
from math import isfinite
from typing import Any, Dict, Optional, Set

logger = logging.getLogger(__name__)

ENV_PREFIX = "FAST_LITELLM_"
LEGACY_ENV_PREFIX = "LITELLM_RUST_"
_warned_legacy_env: Set[str] = set()
_MIN_PERFORMANCE_SAMPLES = 20


def get_env(name: str, legacy_name: Optional[str] = None) -> Optional[str]:
    """Read ``FAST_LITELLM_<name>``, falling back to the legacy variable.

    ``legacy_name`` defaults to ``LITELLM_RUST_<name>``; pass ``""`` for a
    variable that has no legacy name. When only the legacy
    variable is set, its value is used and a deprecation warning is logged once
    per variable.
    """
    value = os.environ.get(ENV_PREFIX + name)
    if value is not None:
        return value
    legacy_key = LEGACY_ENV_PREFIX + name if legacy_name is None else legacy_name
    if not legacy_key:
        return None
    value = os.environ.get(legacy_key)
    if value is not None and legacy_key not in _warned_legacy_env:
        _warned_legacy_env.add(legacy_key)
        logger.warning(
            "%s is deprecated; use %s instead", legacy_key, ENV_PREFIX + name
        )
    return value


class FeatureState(Enum):
    """States for feature flags."""

    DISABLED = "disabled"
    ENABLED = "enabled"
    CANARY = "canary"  # Enable for small percentage of traffic
    SHADOW = "shadow"  # Run in shadow mode (collect metrics, don't change behavior)
    GRADUAL_ROLLOUT = "gradual_rollout"  # Gradual percentage-based rollout


@dataclass
class FeatureConfig:
    """Configuration for a feature flag."""

    name: str
    state: FeatureState
    rollout_percentage: float = 0.0  # 0-100
    fallback_on_error: bool = True
    error_threshold: int = 5  # Number of errors before auto-disable
    performance_threshold_ms: float = 1000.0  # Auto-disable if slower than this
    # Required features to be enabled
    dependencies: Set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        if self.dependencies is None:
            self.dependencies = set()


class FeatureFlagManager:
    """
    Manages feature flags for LiteLLM Rust acceleration.

    Features:
    - Environment variable configuration
    - Automatic degradation on errors
    - Performance-based rollback
    - Gradual rollout support
    - Dependency management
    """

    def __init__(self) -> None:
        self._features: Dict[str, FeatureConfig] = {}
        self._error_counts: Dict[str, int] = {}
        # State each feature had before errors disabled it, for reset_errors.
        self._disabled_by_errors: Dict[str, FeatureState] = {}
        self._performance_metrics: Dict[str, float] = {}
        # The list length counts samples until the minimum. An average
        # without a list means the feature has finished warming up.
        self._performance_warmup: Dict[str, list[float]] = {}
        self._lock = threading.RLock()
        self.generation = 0
        self._load_config()

    def _load_config(self) -> None:
        """Load feature flag configuration from environment variables and files."""

        # Default feature flags
        default_features = {
            "rust_routing": FeatureConfig(
                name="rust_routing",
                state=FeatureState.DISABLED,
                rollout_percentage=0.0,
                fallback_on_error=True,
                error_threshold=10,
                performance_threshold_ms=500.0,
            ),
            "rust_token_counting": FeatureConfig(
                name="rust_token_counting",
                state=FeatureState.DISABLED,
                rollout_percentage=0.0,
                fallback_on_error=True,
                error_threshold=5,
                performance_threshold_ms=100.0,
            ),
            "rust_rate_limiting": FeatureConfig(
                name="rust_rate_limiting",
                state=FeatureState.ENABLED,
                rollout_percentage=90.0,
                fallback_on_error=True,
                error_threshold=3,
            ),
            "rust_connection_pooling": FeatureConfig(
                name="rust_connection_pooling",
                state=FeatureState.GRADUAL_ROLLOUT,
                rollout_percentage=50.0,
                fallback_on_error=True,
                error_threshold=5,
            ),
            "batch_token_counting": FeatureConfig(
                name="batch_token_counting",
                state=FeatureState.CANARY,
                rollout_percentage=10.0,
                fallback_on_error=True,
                dependencies={"rust_token_counting"},
            ),
            "async_routing": FeatureConfig(
                name="async_routing",
                state=FeatureState.SHADOW,
                rollout_percentage=5.0,
                fallback_on_error=True,
                dependencies={"rust_routing"},
            ),
            "performance_monitoring": FeatureConfig(
                name="performance_monitoring",
                state=FeatureState.ENABLED,
                rollout_percentage=100.0,
                fallback_on_error=False,
            ),
        }

        with self._lock:
            changed = any(
                name not in self._features
                or self._features[name].state != feature.state
                for name, feature in default_features.items()
            )
            self._features.update(default_features)
            self._disabled_by_errors.clear()
            if changed:
                self.generation += 1

        # Override with environment variables
        self._load_env_overrides()

        # Load from config file if the operator named one. The path comes
        # from an environment variable the operator controls, so it may
        # point anywhere (e.g. /etc/fast-litellm/flags.json); a missing
        # file is reported by _load_config_file instead of ignored here.
        config_file = get_env("FEATURE_CONFIG")
        if config_file:
            self._load_config_file(config_file)

    def _set_state(self, feature: FeatureConfig, state: FeatureState) -> None:
        # Call with _lock held so readers can refresh a consistent mode.
        if feature.state != state:
            feature.state = state
            self.generation += 1

    def _configure_state(self, feature: FeatureConfig, state: FeatureState) -> None:
        # Call with _lock held. An explicit setting wins over a remembered state.
        self._disabled_by_errors.pop(feature.name, None)
        self._set_state(feature, state)

    def _load_env_overrides(self) -> None:
        """Load feature flag overrides from environment variables."""

        # Global enable/disable
        enabled = get_env("ENABLED", legacy_name="")
        disable_all = get_env("DISABLE_ALL")
        if (enabled is not None and enabled.lower() in ("false", "0", "disabled")) or (
            disable_all is not None and disable_all.lower() == "true"
        ):
            with self._lock:
                for feature in self._features.values():
                    self._configure_state(feature, FeatureState.DISABLED)
            return

        # Individual feature overrides
        for feature_name in self._features:
            env_key = f"{ENV_PREFIX}{feature_name.upper()}"
            env_value = get_env(feature_name.upper())

            if env_value:
                try:
                    # Lower-case once so prefixes are case-insensitive too
                    # ("Canary:10" works like "TRUE" already did).
                    value = env_value.lower()
                    if value in ("true", "enabled"):
                        state = FeatureState.ENABLED
                        percentage = 100.0
                    elif value in ("false", "disabled"):
                        state = FeatureState.DISABLED
                        percentage = 0.0
                    elif value == "shadow":
                        state = FeatureState.SHADOW
                        percentage = 100.0
                    elif value.startswith(("canary:", "rollout:", "shadow:")):
                        state = {
                            "canary": FeatureState.CANARY,
                            "rollout": FeatureState.GRADUAL_ROLLOUT,
                            "shadow": FeatureState.SHADOW,
                        }[value.split(":", 1)[0]]
                        percentage = float(value.split(":", 1)[1])
                        percentage = min(max(percentage, 0.0), 100.0)  # Validate bounds
                    else:
                        raise ValueError(env_value)

                    with self._lock:
                        if feature_name in self._features:
                            self._configure_state(self._features[feature_name], state)
                            self._features[feature_name].rollout_percentage = percentage

                except (ValueError, IndexError):
                    logger.warning(
                        f"Invalid feature flag value for {env_key}: {env_value}"
                    )

    def _load_config_file(self, config_file: str) -> None:
        """Load feature flags from a JSON configuration file.

        The path is set explicitly by the operator through an environment
        variable, so it is accepted wherever it points. Entries with an
        unknown state or a non-numeric value are logged and skipped; the
        remaining entries still apply.
        """
        resolved_path = os.path.abspath(config_file)
        try:
            with open(resolved_path) as f:
                config = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            logger.warning(f"Failed to load feature config from {config_file}: {e}")
            return

        features = config.get("features", {}) if isinstance(config, dict) else None
        if not isinstance(features, dict):
            logger.warning(
                f"Ignoring feature config {config_file}: 'features' is not an object"
            )
            return

        for feature_name, feature_config in features.items():
            if feature_name not in self._features:
                continue
            if not isinstance(feature_config, dict):
                logger.warning(
                    f"Skipping feature {feature_name!r} in {config_file}: "
                    "entry is not an object"
                )
                continue
            with self._lock:
                feature = self._features[feature_name]
                try:
                    state = FeatureState(
                        feature_config.get("state", feature.state.value)
                    )
                    percentage = feature_config.get(
                        "rollout_percentage", feature.rollout_percentage
                    )
                    error_threshold = feature_config.get(
                        "error_threshold", feature.error_threshold
                    )
                    performance_threshold = feature_config.get(
                        "performance_threshold_ms", feature.performance_threshold_ms
                    )
                    # bool is an int subclass; True is not a percentage.
                    if any(
                        isinstance(value, bool)
                        for value in (
                            percentage,
                            error_threshold,
                            performance_threshold,
                        )
                    ):
                        raise ValueError("boolean is not a number")
                    percentage = min(max(float(percentage), 0.0), 100.0)
                    error_threshold = int(error_threshold)
                    performance_threshold = float(performance_threshold)
                except (TypeError, ValueError) as e:
                    logger.warning(
                        f"Skipping feature {feature_name!r} in {config_file}: {e}"
                    )
                    continue
                self._configure_state(feature, state)
                feature.rollout_percentage = percentage
                feature.error_threshold = error_threshold
                feature.performance_threshold_ms = performance_threshold

    def is_enabled(
        self,
        feature_name: str,
        request_id: Optional[str] = None,
        visited: Optional[Set[str]] = None,
    ) -> bool:
        """
        Check if a feature is enabled for the current request.

        Args:
            feature_name: Name of the feature to check
            request_id: Optional request ID for consistent rollout decisions
            visited: Set of visited features to detect circular dependencies

        Returns:
            True if the feature should be enabled, False otherwise
        """
        with self._lock:
            if feature_name not in self._features:
                return False

            feature = self._features[feature_name]

            # Initialize visited set for cycle detection
            if visited is None:
                visited = set()

            # Check for circular dependency
            if feature_name in visited:
                logger.warning(
                    f"Circular dependency detected for feature: {feature_name}"
                )
                return False
            visited.add(feature_name)

            # Check dependencies first
            for dep in feature.dependencies:
                if not self.is_enabled(dep, request_id, visited):
                    return False

            # Check state
            if feature.state == FeatureState.DISABLED:
                return False
            elif feature.state == FeatureState.ENABLED:
                return True
            elif feature.state in (
                FeatureState.CANARY,
                FeatureState.GRADUAL_ROLLOUT,
                FeatureState.SHADOW,
            ):
                # Use consistent rollout based on request_id or random
                if request_id:
                    # Use HMAC with a secret key to prevent gaming
                    # If no secret is configured, use a hash of machine-specific values
                    # This prevents gaming but doesn't expose a hardcoded secret
                    secret_key = os.environ.get("LITELLM_ROLLOUT_SECRET")

                    if secret_key:
                        # Use configured secret (prefer secure configuration)
                        hash_value = int(
                            hmac.new(
                                secret_key.encode(),
                                f"{feature_name}:{request_id}".encode(),
                                hashlib.sha256,
                            ).hexdigest()[:8],
                            16,
                        )
                    else:
                        # Fallback to hash without secret (less secure but no secret exposure)
                        # Use multiple hash rounds to make reversal harder
                        hash_value = int(
                            hashlib.pbkdf2_hmac(
                                "sha256",
                                f"{feature_name}:{request_id}".encode(),
                                b"fast-litellm-rollout-salt",  # Fixed salt, not a secret
                                1000,  # Number of iterations
                            ).hex()[:8],
                            16,
                        )
                    percentage = (hash_value % 100) + 1
                else:
                    import random

                    percentage = random.randint(1, 100)

                return percentage <= feature.rollout_percentage

        return False

    def record_error(self, feature_name: str, error: Exception) -> None:
        """
        Record an error for a feature and potentially disable it.

        Args:
            feature_name: Name of the feature that encountered an error
            error: The exception that occurred
        """
        with self._lock:
            if feature_name not in self._features:
                return

            feature = self._features[feature_name]
            if not feature.fallback_on_error:
                return

            self._error_counts[feature_name] = (
                self._error_counts.get(feature_name, 0) + 1
            )

            if self._error_counts[feature_name] >= feature.error_threshold:
                logger.warning(
                    f"Disabling feature '{feature_name}' due to {self._error_counts[feature_name]} errors. "
                    f"Latest error: {error}"
                )
                if feature.state != FeatureState.DISABLED:
                    self._disabled_by_errors[feature_name] = feature.state
                    self._set_state(feature, FeatureState.DISABLED)
                # Keep the error count to show history, don't reset it

    def record_performance(self, feature_name: str, duration_ms: float) -> None:
        """
        Record performance metrics for a feature.

        Args:
            feature_name: Name of the feature
            duration_ms: Duration in milliseconds
        """
        with self._lock:
            feature = self._features.get(feature_name)
            if feature is None:
                return

            previous = self._performance_metrics.get(feature_name)
            warmup = self._performance_warmup.get(feature_name)
            if previous is not None and warmup is None:
                average = previous + 0.1 * (duration_ms - previous)
            else:
                if type(duration_ms) is not float:
                    if isinstance(duration_ms, (str, bytes, bytearray)):
                        raise TypeError("duration_ms must be a number")
                    duration_ms = float(duration_ms)
                if warmup is None:
                    warmup = []
                    self._performance_warmup[feature_name] = warmup
                elif not warmup and feature.state == FeatureState.DISABLED:
                    # Ignore late completions after a performance rollback.
                    return
                warmup.append(duration_ms)
                if len(warmup) < _MIN_PERFORMANCE_SAMPLES:
                    return
                average = self._average_performance(feature_name)
                del self._performance_warmup[feature_name]
            self._performance_metrics[feature_name] = average

            if (
                average > feature.performance_threshold_ms
                and feature.fallback_on_error
                and feature.state != FeatureState.DISABLED
            ):
                logger.warning(
                    f"Disabling feature '{feature_name}' due to poor performance: "
                    f"average {average:.2f}ms > {feature.performance_threshold_ms}ms threshold"
                )
                self._set_state(feature, FeatureState.DISABLED)
                # An empty list resets the count while keeping the last
                # average visible until the first sample after re-enabling.
                self._performance_warmup[feature_name] = []

    def _average_performance(self, feature_name: str) -> float:
        samples = self._performance_warmup.get(feature_name)
        if not samples:
            return self._performance_metrics.get(feature_name, 0.0)

        # Float denominators are powers of two. Use the largest as a common
        # denominator so the sum cannot overflow and only the mean is rounded.
        try:
            ratios = [sample.as_integer_ratio() for sample in samples]
        except (OverflowError, ValueError):
            # Only infinities and NaNs contribute to a non-finite mean.
            return sum(x for x in samples if isinstance(x, float) and not isfinite(x))
        scale = max(d for _, d in ratios)
        total = sum(n * (scale // d) for n, d in ratios)
        return total / (scale * len(samples))

    def get_status(self) -> Dict[str, Any]:
        """Get the current status of all feature flags."""
        with self._lock:
            return {
                "features": {
                    name: {
                        "state": feature.state.value,
                        "rollout_percentage": feature.rollout_percentage,
                        "error_count": self._error_counts.get(name, 0),
                        "avg_performance_ms": self._average_performance(name),
                        "dependencies": list(feature.dependencies),
                    }
                    for name, feature in self._features.items()
                },
                "global_status": {
                    "total_features": len(self._features),
                    "enabled_features": sum(
                        1
                        for f in self._features.values()
                        if f.state != FeatureState.DISABLED
                    ),
                    "error_count": sum(self._error_counts.values()),
                },
            }

    def reset_errors(self, feature_name: Optional[str] = None) -> None:
        """
        Reset error counts for a specific feature or all features.

        A feature that was disabled by its errors gets its earlier state back.
        One disabled by configuration or by poor performance stays disabled.
        """
        with self._lock:
            names = [feature_name] if feature_name else list(self._features)
            for name in names:
                self._error_counts.pop(name, None)
                state = self._disabled_by_errors.pop(name, None)
                if (
                    state is not None
                    and self._features[name].state == FeatureState.DISABLED
                ):
                    self._set_state(self._features[name], state)


# Global instance
_feature_manager = FeatureFlagManager()


def is_enabled(feature_name: str, request_id: Optional[str] = None) -> bool:
    """Check if a feature is enabled."""
    return _feature_manager.is_enabled(feature_name, request_id)


def record_error(feature_name: str, error: Exception) -> None:
    """Record an error for a feature."""
    _feature_manager.record_error(feature_name, error)


def record_performance(feature_name: str, duration_ms: float) -> None:
    """Record performance metrics for a feature."""
    _feature_manager.record_performance(feature_name, duration_ms)


def get_status() -> Dict[str, Any]:
    """Get the current status of all feature flags."""
    return _feature_manager.get_status()


def reset_errors(feature_name: Optional[str] = None) -> None:
    """Reset error counts and re-enable features that errors disabled."""
    _feature_manager.reset_errors(feature_name)
