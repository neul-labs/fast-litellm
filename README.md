# Fast LiteLLM

[![CI](https://github.com/neul-labs/fast-litellm/actions/workflows/ci.yml/badge.svg)](https://github.com/neul-labs/fast-litellm/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/fast-litellm.svg)](https://pypi.org/project/fast-litellm/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python Versions](https://img.shields.io/pypi/pyversions/fast-litellm.svg)](https://pypi.org/project/fast-litellm/)

**Rust acceleration for [LiteLLM](https://github.com/BerriAI/litellm).** Lock-free connection pooling, rate limiting and token counting built in Rust with PyO3, plus import-time patching of LiteLLM's token counter and router.

**Links:** [Website](https://fast-litellm.neullabs.com) · [Docs](https://docs.neullabs.com/fast-litellm) · [GitHub](https://github.com/neul-labs/fast-litellm)

## Why Fast LiteLLM?

Fast LiteLLM is a drop-in Rust acceleration layer for LiteLLM that provides targeted performance improvements where it matters most:

- **3.2x faster** connection-pool lookups with DashMap lock-free data structures
- **1.6x faster** rate-limit checks with atomic operations
- **1.7x faster** token counting for large texts (100 x 1,000-character batch, direct API)
- **Lock-free concurrent access** using DashMap for thread-safe operations

These figures come from micro-benchmarks against equivalent thread-safe Python implementations (see [Performance Benchmarks](#performance-benchmarks)). Built with PyO3 and Rust, it installs alongside existing LiteLLM code with zero configuration required.

> **Status:** Importing `fast_litellm` patches LiteLLM's `token_counter` and `Router` (tested with LiteLLM 1.83). The Rust rate limiter and connection pool are not yet wired into LiteLLM's own code paths; use them directly through the `fast_litellm` API ([#9](https://github.com/neul-labs/fast-litellm/issues/9)). The patched `token_counter` does not yet match LiteLLM's counts for message overhead, tools and images ([#11](https://github.com/neul-labs/fast-litellm/issues/11)).

## Installation

```bash
# Using uv (recommended)
uv add fast-litellm

# Or using pip
pip install fast-litellm
```

### Verifying Releases

Every tagged release ships with signed build provenance, signed SBOM attestations, and CycloneDX JSON SBOMs (`fast-litellm-rust.cdx.json` and `fast-litellm-python.cdx.json`) attached to the [GitHub Release](https://github.com/neul-labs/fast-litellm/releases), alongside PEP 740 attestations on PyPI.

Verify any downloaded wheel or source archive with the GitHub CLI:

```bash
# Verify build provenance
gh attestation verify <file> --repo neul-labs/fast-litellm

# Verify CycloneDX SBOM attestations
gh attestation verify <file> --repo neul-labs/fast-litellm --predicate-type https://cyclonedx.org/bom
```

## Quick Start

```python
import fast_litellm  # Automatically accelerates LiteLLM
import litellm

# LiteLLM's token_counter and Router are now patched with Rust implementations
response = litellm.completion(
    model="gpt-3.5-turbo",
    messages=[{"role": "user", "content": "Hello!"}]
)
```

That's it! Just import `fast_litellm` before `litellm` and the supported patches are applied automatically. The rate limiter and connection pool are standalone APIs; see the [API Reference](docs/api.md).

## Architecture

The acceleration uses PyO3 to create Python extensions from Rust code:

```
┌─────────────────────────────────────────────────────────────┐
│ LiteLLM Python Package                                      │
├─────────────────────────────────────────────────────────────┤
│ fast_litellm (Python Integration Layer)                    │
│ ├── Enhanced Monkeypatching                                │
│ ├── Feature Flags & Gradual Rollout                        │
│ ├── Performance Monitoring                                 │
│ └── Automatic Fallback                                     │
├─────────────────────────────────────────────────────────────┤
│ Rust Acceleration Components (PyO3)                        │
│ ├── core               (Advanced Routing)                   │
│ ├── tokens             (Token Counting)                    │
│ ├── connection_pool    (Connection Management)             │
│ └── rate_limiter       (Rate Limiting)                     │
└─────────────────────────────────────────────────────────────┘
```

## Features

- **Zero Configuration**: Works automatically on import
- **Production Safe**: Built-in feature flags, monitoring, and automatic fallback to Python
- **Performance Monitoring**: Real-time metrics and optimization recommendations
- **Gradual Rollout**: Support for canary deployments and percentage-based feature rollout
- **Thread Safe**: Lock-free data structures using DashMap for concurrent operations
- **Type Safe**: Full Python type hints and type stubs included

## Performance Benchmarks

Micro-benchmarks comparing the Rust components with equivalent thread-safe Python implementations written for the benchmark (not LiteLLM's own code). Generated 2025-12-10 with fast-litellm 0.1.0 and LiteLLM 1.80.0; a re-run against current releases, including memory measured by RSS, is tracked in [#10](https://github.com/neul-labs/fast-litellm/issues/10).

| Component | Speedup | Best For |
|-----------|---------|----------|
| **Connection Pool** | **3.2x faster** | HTTP connection management |
| **Rate Limiting** | **1.6x faster** | Request throttling, quota management |
| **Large Text Tokenization** | **1.7x faster** | Processing long documents |
| **High-Cardinality Rate Limits** | **1.1x faster** | Many unique API keys/users |
| Concurrent Connection Pool | **1.2x faster** | Multi-threaded workloads |
| Concurrent Rate Limiting (8 threads) | 0.7x (Python faster) | Multi-threaded request throttling |
| Token Counting (patched `token_counter`) | 0.5x (Python faster) | Use the direct API for large texts |
| Routing | 0.4x (Python faster) | Model selection (FFI overhead) |
| Concurrent Routing (8 threads) | 0.6x (Python faster) | Model selection (FFI overhead) |

### Key Insights

✅ **Use Rust acceleration for:**
- Connection pooling (3x+ speedup)
- Rate limiting (1.5x+ speedup, single-threaded)
- Large text token counting (1.5x+ speedup)

⚠️ **Python may be faster for:**
- Small text token counting (FFI overhead dominates)
- Routing with complex Python objects
- Concurrent rate limiting

Run benchmarks yourself:
```bash
python scripts/run_benchmarks.py --iterations 200
```

See [BENCHMARK.md](BENCHMARK.md) for detailed results.

## Proxy Mode (Gunicorn)

Fast LiteLLM works with LiteLLM's proxy server. When using gunicorn, the easiest approach is to create a small wrapper module and use the `--preload` flag.

**Create `app.py`:**

```python
import fast_litellm  # Apply acceleration before litellm loads
from litellm.proxy.proxy_server import app
```

**Run with gunicorn:**

```bash
gunicorn app:app --preload -w 4 -k uvicorn.workers.UvicornWorker -b 0.0.0.0:4000
```

The `--preload` flag ensures fast_litellm patches litellm in the master process before workers fork, so all workers inherit the accelerated components.

For more deployment options (Docker, systemd, config files), see the [Proxy Integration Guide](docs/proxy-integration.md).

## Configuration

Fast LiteLLM works out of the box with zero configuration. For advanced use cases, you can configure behavior via environment variables:

```bash
# Disable specific features
export FAST_LITELLM_RUST_ROUTING=false

# Gradual rollout (10% of traffic)
export FAST_LITELLM_BATCH_TOKEN_COUNTING=canary:10

# Custom configuration file
export FAST_LITELLM_FEATURE_CONFIG=/path/to/config.json
```

See the configuration section in [CLAUDE.md](CLAUDE.md) for more options.

## Compatibility

[![Compatibility Tests](https://github.com/neul-labs/fast-litellm/actions/workflows/compatibility-tests.yml/badge.svg)](https://github.com/neul-labs/fast-litellm/actions/workflows/compatibility-tests.yml)

| Component | Supported Versions |
|-----------|-------------------|
| **Python** | 3.8, 3.9, 3.10, 3.11, 3.12, 3.13 |
| **Platforms** | Linux (x86_64, aarch64), macOS (x86_64, ARM64), Windows (x86_64) |
| **LiteLLM** | 1.83 (last tested: 1.83.14) |
| **PyO3** | 0.24+ |

Rust is **not** required for installation - prebuilt wheels are available for all major platforms.

For detailed compatibility information, see [COMPATIBILITY.md](COMPATIBILITY.md).

## Development

To contribute or build from source:

**Prerequisites:**
- Python 3.8+ (3.12 recommended)
- Rust toolchain (1.70+)
- [uv](https://docs.astral.sh/uv/) for package management (recommended)
- [maturin](https://www.maturin.rs/) for building Python extensions

**Setup:**

```bash
git clone https://github.com/neul-labs/fast-litellm.git
cd fast-litellm

# Install uv (if not already installed)
curl -LsSf https://astral.sh/uv/install.sh | sh

# Create virtual environment
uv venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install maturin
uv add --dev maturin

# Build and install in development mode
uv run maturin develop

# Run unit tests
uv add --dev pytest pytest-asyncio
uv run pytest tests/
```

### Integration Testing

Fast LiteLLM includes comprehensive integration tests that run LiteLLM's test suite with acceleration enabled:

```bash
# Setup LiteLLM for testing
./scripts/setup_litellm.sh

# Run LiteLLM tests with acceleration
./scripts/run_litellm_tests.sh

# Compare performance (with vs without acceleration)
./scripts/compare_performance.py
```

This ensures Fast LiteLLM doesn't break any LiteLLM functionality.

## Documentation

- [API Reference](docs/api.md) - Complete API documentation
- [Proxy Integration Guide](docs/proxy-integration.md) - Using with LiteLLM proxy and gunicorn
- [Contributing Guide](docs/contributing.md) - Development setup and guidelines
- [Troubleshooting Guide](TROUBLESHOOTING.md) - Common issues and solutions

## Troubleshooting

Having issues? See our [Troubleshooting Guide](TROUBLESHOOTING.md) for common problems and solutions.

## Contributing

We welcome contributions! Please see our [Contributing Guide](docs/contributing.md).

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Links

- **Website**: https://fast-litellm.neullabs.com
- **Documentation**: https://docs.neullabs.com/fast-litellm
- **GitHub**: https://github.com/neul-labs/fast-litellm
- **PyPI**: https://pypi.org/project/fast-litellm/
- **Issues**: https://github.com/neul-labs/fast-litellm/issues
- **LiteLLM**: https://github.com/BerriAI/litellm

## Part of the Neul Labs toolchain

Fast LiteLLM is part of the Neul Labs accelerators family. Explore the rest of the toolchain from [Neul Labs](https://www.neullabs.com):

| Project | What it does |
|---------|--------------|
| [fast-langgraph](https://fast-langgraph.neullabs.com) | Rust accelerators for LangGraph — Rust-backed checkpointing, state updates and caching. |
| [fast-crewai](https://fast-crewai.neullabs.com) | Drop-in Rust acceleration for CrewAI. |
| [fast-axolotl](https://fast-axolotl.neullabs.com) | Rust extensions for Axolotl fine-tuning — streaming data loading, hashing and packing. |
| [fastagentic](https://fastagentic.neullabs.com) | Build agents with any framework; ship them with FastAgentic. |
