# Routing

Fast LiteLLM provides advanced routing capabilities for distributing requests across multiple model deployments. The router supports multiple strategies for optimal load distribution.

## Overview

The router helps you:

- Distribute requests across multiple deployments
- Implement failover and load balancing
- Optimize for latency or cost
- Handle blocked or unavailable models

### Key Features

- **Multiple routing strategies** (shuffle, least busy, latency-based, cost-based)
- **Thread-safe concurrent access** using DashMap
- **Real-time metrics tracking**
- **Automatic failover** to available deployments

## LiteLLM compatibility

Fast LiteLLM leaves LiteLLM's `Router` and routing selector unchanged. LiteLLM's
simple-shuffle selector resolves model aliases and supports request-specific
weights and deployment `weight`, `rpm`, and `tpm` values. The Rust
`AdvancedRouter` selector does not preserve those semantics, so it is exposed
as a standalone API rather than patched into LiteLLM. The
`FAST_LITELLM_RUST_ROUTING` is accepted for feature-status compatibility, but
does not change LiteLLM routing or replace LiteLLM's Router.

!!! note
    Routing performance depends on model-list complexity and strategy. For
    simple cases, LiteLLM may be faster because a standalone Rust API incurs
    FFI overhead; for complex deployments, `AdvancedRouter` may provide better
    scalability when used directly.

## Basic Usage

### Direct API Access

Use the router directly:

```python
from fast_litellm import AdvancedRouter

router = AdvancedRouter(strategy="simple_shuffle")

# Define your deployments
deployments = [
    {"model_name": "gpt-4", "endpoint": "https://api.openai.com", "model_info": {"id": "openai"}},
    {"model_name": "gpt-4", "endpoint": "https://api.azure.com", "model_info": {"id": "azure"}},
    {"model_name": "gpt-3.5-turbo", "endpoint": "https://api.openai.com", "model_info": {"id": "openai-35"}},
]

# Get an available deployment
deployment = router.get_available_deployment(
    model_list=deployments,
    model="gpt-4"
)

if deployment:
    print(f"Using: {deployment['endpoint']}")
```

## Routing Strategies

An unknown strategy name raises `ValueError`. Equally good deployments are picked from at random.

Every strategy except `simple_shuffle` chooses from metrics that you report to the router (see
[Reporting metrics](#reporting-metrics)). It finds them by `model_info.id`, so each matching
deployment needs a string there; a missing one raises `ValueError`.

### Simple Shuffle (Default)

Randomly selects from available deployments:

```python
router = AdvancedRouter(strategy="simple_shuffle")
```

Best for: Even distribution across healthy deployments

### Least Busy

Routes to the deployment with the fewest active requests:

```python
router = AdvancedRouter(strategy="least_busy")
```

Best for: Balancing load across deployments

### Latency-Based

Routes to the deployment with the lowest average latency. A deployment without any finished
request is tried first, and one whose requests all failed is used last:

```python
router = AdvancedRouter(strategy="latency_based")
```

Best for: Minimizing response time

### Cost-Based

Routes to the deployment with the lowest average cost per request, with the same rule for new and
failing deployments:

```python
router = AdvancedRouter(strategy="cost_based")
```

Best for: Minimizing API costs

### Reporting Metrics

The router doesn't send requests itself, so tell it when they start and end:

```python
import time

deployment = router.get_available_deployment(deployments, "gpt-4")
deployment_id = deployment["model_info"]["id"]

router.increment_active(deployment_id)
start = time.monotonic()
success = False
try:
    response = call_model(deployment)  # your own request code
    success = True
finally:
    router.decrement_active(deployment_id)
    latency_ms = (time.monotonic() - start) * 1000
    router.update_metrics(deployment_id, latency_ms, success=success, cost=0.002)
```

Latency and cost are moving averages in which a new request weighs 10%. Only successful requests
count towards them, so a deployment that fails quickly doesn't look fast.

## API Reference

### AdvancedRouter

```python
class AdvancedRouter:
    def __init__(self, strategy: str = "simple_shuffle") -> None:
        """
        Create a router with specified strategy.

        Args:
            strategy: One of "simple_shuffle", "least_busy",
                     "latency_based", "cost_based"
        """

    def get_available_deployment(
        self,
        model_list: List[Dict],
        model: str,
        blocked_models: Optional[List[str]] = None
    ) -> Optional[Dict]:
        """
        Get an available deployment for the specified model.

        Args:
            model_list: List of deployment configurations
            model: The model name to route to
            blocked_models: Models to exclude from routing

        Returns:
            A deployment dict or None if no deployment available
        """

    def update_metrics(
        self,
        deployment_id: str,
        latency_ms: float,
        success: bool = True,
        cost: float = 0.0,
    ) -> None:
        """Record a finished request."""

    def increment_active(self, deployment_id: str) -> None:
        """Count a request that starts."""

    def decrement_active(self, deployment_id: str) -> None:
        """Count a request that ended."""

    def get_metrics(self) -> Dict[str, Dict]:
        """Get the metrics of every deployment seen so far."""

    @property
    def strategy(self) -> str:
        """Get the current routing strategy."""
```

### Standalone Function

```python
deployment = fast_litellm.get_available_deployment(
    model_list=[...],
    model="gpt-4",
    blocked_models=["gpt-4-preview"],
    context=None,
    settings=None
)
```

## Blocking Models

Exclude specific models from routing:

```python
from fast_litellm import AdvancedRouter

router = AdvancedRouter()

# Block a problematic deployment
deployment = router.get_available_deployment(
    model_list=deployments,
    model="gpt-4",
    blocked_models=["gpt-4-azure-east"]  # Skip this deployment
)
```

## Deployment Configuration

Each deployment in the model list should include:

```python
deployment = {
    "model_name": "gpt-4",              # Model identifier
    "litellm_params": {
        "model": "openai/gpt-4",        # Provider/model
        "api_key": "your-api-key",      # API credentials
        "api_base": "https://...",      # Optional: custom endpoint
    },
    # Optional metadata
    "metadata": {
        "region": "us-east-1",
        "priority": 1,
    }
}
```

## Failover Example

Implement automatic failover:

```python
import fast_litellm
import litellm

def call_with_failover(messages, max_retries=3):
    deployments = litellm.model_list.copy()
    blocked = []

    for attempt in range(max_retries):
        deployment = fast_litellm.get_available_deployment(
            model_list=deployments,
            model="gpt-4",
            blocked_models=blocked
        )

        if not deployment:
            raise Exception("No deployments available")

        try:
            return litellm.completion(
                model=deployment["model_name"],
                messages=messages
            )
        except Exception as e:
            # Block this deployment and retry
            blocked.append(deployment["model_name"])
            print(f"Deployment failed, trying next: {e}")

    raise Exception("All deployments failed")
```

## Load Balancing Example

Send each request to the deployment with the fewest active ones:

```python
from fast_litellm import AdvancedRouter

router = AdvancedRouter(strategy="least_busy")

deployments = [
    {"model_name": "gpt-4", "endpoint": "primary", "model_info": {"id": "primary"}},
    {"model_name": "gpt-4", "endpoint": "secondary", "model_info": {"id": "secondary"}},
]

def get_best_deployment():
    return router.get_available_deployment(
        model_list=deployments,
        model="gpt-4"
    )
```

## How It Works

The Rust implementation uses DashMap for thread-safe concurrent access:

```rust
// Simplified implementation
use dashmap::DashMap;

struct AdvancedRouter {
    strategy: Strategy,
    metrics: DashMap<String, DeploymentMetrics>,
}

impl AdvancedRouter {
    // Index of the deployment with the lowest score, at random among equals
    fn select(&self, deployment_ids: &[String]) -> Option<usize>;
}
```

## Next Steps

- [Configuration](../guides/configuration.md) - Configure routing behavior
- [Performance Tuning](../guides/performance.md) - Optimize routing performance
