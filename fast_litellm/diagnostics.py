"""
Health check and diagnostics for Fast LiteLLM Rust acceleration.
"""

import importlib
from typing import Any, Dict


def _load_rust() -> Any:
    """Return the compiled extension module, or None when it is missing."""
    try:
        return importlib.import_module("fast_litellm._rust")
    except ImportError:
        return None


def health_check() -> Dict[str, Any]:
    """
    Perform a comprehensive health check of all Rust components.

    Returns:
        Dict[str, Any]: Health check results
    """
    rust = _load_rust()
    results: Dict[str, Any] = {
        "rust_acceleration_available": rust is not None,
        "components": {},
    }

    if rust is None:
        results["error"] = "Rust acceleration is not available"
        results["message"] = "Install from source with maturin for full acceleration"
        return results

    # Check if health_check function exists in Rust module
    if hasattr(rust, "health_check"):
        try:
            rust_health = rust.health_check()
            results["components"]["rust"] = rust_health
            results["overall_healthy"] = rust_health.get("status") == "ok"
        except Exception as e:
            results["components"]["rust"] = {"error": str(e)}
            results["overall_healthy"] = False
    else:
        results["components"]["rust"] = {
            "status": "available",
            "health_check": "not_implemented",
        }
        results["overall_healthy"] = True

    return results


def get_performance_stats() -> Dict[str, Any]:
    """
    Get performance statistics from all Rust components.

    Returns:
        Dict[str, Any]: Performance statistics
    """
    rust = _load_rust()
    stats: Dict[str, Any] = {
        "rust_acceleration_available": rust is not None,
        "components": {},
    }

    if rust is None:
        stats["error"] = "Rust acceleration is not available"
        return stats

    # Get stats if available
    if hasattr(rust, "get_performance_stats"):
        try:
            stats["components"]["rust"] = rust.get_performance_stats()
        except Exception as e:
            stats["components"]["rust"] = {"error": str(e)}
    else:
        stats["components"]["rust"] = {
            "message": "Performance stats not yet implemented"
        }

    return stats


def get_version_info() -> Dict[str, Any]:
    """
    Get version information for Fast LiteLLM components.

    Returns:
        Dict[str, Any]: Version information
    """
    try:
        fast_litellm = importlib.import_module("fast_litellm")
        version = fast_litellm.__version__
    except Exception:
        version = "unknown"

    rust = _load_rust()
    rust_version = getattr(rust, "__version__", "0.1.0") if rust is not None else "not installed"

    return {
        "fast_litellm_version": version,
        "rust_module_version": rust_version,
        "rust_available": rust is not None,
    }
