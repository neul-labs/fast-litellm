# Fast LiteLLM

**High-performance Rust acceleration for LiteLLM**

Fast LiteLLM provides Rust implementations of selected [LiteLLM](https://github.com/BerriAI/litellm) operations. Token counting and routing use LiteLLM by default.

Created by **Dipankar Sarkar** at [Neul Labs](https://fast-litellm.neullabs.com).

## Key Benefits

| Component | Speedup | Best For |
|-----------|---------|----------|
| **Connection Pool** | 3.2x faster | HTTP connection management |
| **Rate Limiting** | 1.6x faster | Request throttling, quota management |
| **Token Counting** | 1.5-1.7x faster | Processing long documents |
| **Memory Efficiency** | 42x less memory | High-cardinality rate limiting |

## Quick Start

```python
import fast_litellm  # Install wrappers before importing LiteLLM
import litellm

response = litellm.completion(
    model="gpt-3.5-turbo",
    messages=[{"role": "user", "content": "Hello!"}]
)
```

LiteLLM's Router is not replaced; Rust `AdvancedRouter` is available as a standalone API because its selector does not preserve LiteLLM alias and weighted-routing behavior. `litellm.token_counter` is never replaced ([#56](https://github.com/neul-labs/fast-litellm/issues/56)).

## Features

- **Independent feature flags** - Enable Rust token counting and routing separately
- **Production Safe** - Built-in feature flags, monitoring, and automatic fallback
- **Performance Monitoring** - Real-time metrics and optimization recommendations
- **Gradual Rollout** - Support for canary deployments and percentage-based rollout
- **Thread Safe** - Lock-free data structures using DashMap
- **Type Safe** - Full Python type hints included

## Installation

=== "uv (recommended)"

    ```bash
    uv add fast-litellm
    ```

=== "pip"

    ```bash
    pip install fast-litellm
    ```

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│ LiteLLM Python Package                                      │
├─────────────────────────────────────────────────────────────┤
│ fast_litellm (Python Integration Layer)                     │
│ ├── Enhanced Monkeypatching                                 │
│ ├── Feature Flags & Gradual Rollout                         │
│ ├── Performance Monitoring                                  │
│ └── Automatic Fallback                                      │
├─────────────────────────────────────────────────────────────┤
│ Rust Acceleration Components (PyO3)                         │
│ ├── connection_pool    (Lock-free Connection Management)    │
│ ├── rate_limiter       (Atomic Rate Limiting)               │
│ ├── tokens             (Fast Token Counting)                │
│ └── core               (Advanced Routing)                   │
└─────────────────────────────────────────────────────────────┘
```

## Compatibility

| Component | Supported |
|-----------|-----------|
| **Python** | 3.8, 3.9, 3.10, 3.11, 3.12, 3.13 |
| **Platforms** | Linux, macOS, Windows |
| **LiteLLM** | Latest stable release |

Rust is **not** required for installation - prebuilt wheels are available for all major platforms.

## Next Steps

- [Installation Guide](getting-started/installation.md) - Detailed installation instructions
- [Quick Start](getting-started/quickstart.md) - Get up and running in minutes
- [Features Overview](features/overview.md) - Learn about all accelerated components
- [Proxy Integration](guides/proxy-integration.md) - Deploy with the LiteLLM proxy under gunicorn, Docker, or systemd
- [Architecture](development/architecture.md) - How the Python and Rust layers fit together
- [API Reference](api/reference.md) - Complete API documentation
- [Troubleshooting](guides/troubleshooting.md) - Diagnose installation and runtime issues
- [Changelog](release-notes/changelog.md) - Release history
- [Neul Labs](https://fast-litellm.neullabs.com) - About the team building Fast LiteLLM
