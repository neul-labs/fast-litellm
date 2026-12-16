# AGENTS.md

Guidance for AI coding agents working in `neul-labs/fast-litellm`.

## Project Overview

Fast LiteLLM is a drop-in Rust acceleration layer for LiteLLM built with PyO3 and `maturin`. It compiles a native extension module (`fast_litellm._rust`) and automatically monkeypatches performance-critical LiteLLM components, falling back to pure-Python implementations when the Rust extension is unavailable.

## Critical Rule: Import Order

**`import fast_litellm` must always come before `import litellm`.**

```python
import fast_litellm  # Must be imported first to apply monkeypatches
import litellm
```

Importing `fast_litellm` loads `fast_litellm._rust` and patches LiteLLM at import time. Importing `litellm` first can leave callers holding unpatched references.

## Setup & Build

This project uses `uv` for Python dependency management and `maturin` to build the Rust/PyO3 extension. Supported Python versions are 3.9–3.13 (PyO3 0.24 rejects Python 3.14+; pass `--python 3.11` to `uv venv` if your system Python is 3.14+).

```bash
# Install all Python and dev dependencies
uv sync --all-extras

# Build and install the Rust extension in editable (development) mode
uv run maturin develop

# Build an optimized release wheel
uv run maturin build --release

# Verify the compiled Rust extension loads
uv run python -c "import fast_litellm; assert fast_litellm.RUST_ACCELERATION_AVAILABLE"
```

After any change under `src/`, rebuild with `uv run maturin develop` before running `pytest`.

## Testing

```bash
# Run the full Python test suite
uv run pytest tests/

# Run with verbose output and coverage (matches CI)
uv run pytest tests/ -v --cov=fast_litellm --cov-report=term-missing

# Run a specific test file
uv run pytest tests/test_rust_acceleration.py -v

# Run a single test
uv run pytest tests/test_rust_acceleration.py::TestRustAccelerationAvailable::test_rust_module_available

# Verify pure-Python fallback modules import cleanly on their own
uv run pytest tests/test_python_modules_import.py

# Run Rust unit tests
cargo test

# Run a specific Rust test module (unit tests live in rate_limiter and tokens)
cargo test --lib rate_limiter
cargo test --lib tokens
```

If your system default Python is 3.14+, prefix `cargo` commands with `PYO3_PYTHON=.venv/bin/python` (matching `.github/workflows/ci.yml`).

### Test Layout (`tests/`)

- `tests/test_rust_acceleration.py` — extension availability, exported symbols, and `health_check()`
- `tests/test_rust_code_paths.py` — end-to-end verification that Rust code paths execute
- `tests/test_rate_limiter.py` — rate limiter behavior
- `tests/test_feature_flag_env.py` — environment variable overrides for feature flags
- `tests/test_python_modules_import.py` — ensures pure-Python fallback modules import standalone
- `tests/benchmarks/` — benchmark scripts and performance comparison tests

## Lint, Format & Type Checks

These commands match the `lint` job in `.github/workflows/ci.yml`:

```bash
# Python formatting (check / apply)
uv run ruff format --check fast_litellm/ tests/ scripts/ examples/
uv run ruff format fast_litellm/ tests/ scripts/ examples/

# Python linting
uv run ruff check fast_litellm/ tests/

# Python type checking
uv run mypy fast_litellm/

# Rust formatting (check / apply)
cargo fmt --all -- --check
cargo fmt --all

# Rust linting
cargo clippy --all-targets --all-features -- -D warnings
```

> **Note:** `Makefile`, `.flake8`, and `pyproject.toml` still contain legacy `black`/`isort`/`flake8` configuration. Migration of those files to `ruff` is tracked in [#18](https://github.com/neul-labs/fast-litellm/issues/18). Always use the `ruff` commands above to match CI.

## Repository Layout: `src/` vs `fast_litellm/`

The codebase is split into two layers:

### Rust Layer (`src/`)

Compiled via `Cargo.toml` and `[tool.maturin]` in `pyproject.toml` into `fast_litellm._rust`:

- `src/lib.rs` — PyO3 `#[pymodule]` entry point exporting Rust functions and classes to Python
- `src/core.rs` — lock-free routing built on `DashMap`
- `src/tokens.rs` — token counting backed by `tiktoken-rs`
- `src/connection_pool.rs` — lock-free connection pool management
- `src/rate_limiter.rs` — token-bucket and sliding-window rate limiting with atomic operations
- `src/pricing.rs` — model pricing and context window lookup (refresh pricing data with `DOWNLOAD_MODEL_PRICING=1 cargo build`)
- `src/feature_flags.rs` — gradual rollout and canary feature-flag logic
- `src/performance_monitor.rs` — in-memory metrics collection

### Python Layer (`fast_litellm/`)

Public Python API, monkeypatching, configuration, and fallback implementations:

- `fast_litellm/__init__.py` & `fast_litellm/__init__.pyi` — package entry point; imports `._rust`, applies monkeypatches automatically, and falls back to pure-Python implementations with an `ImportWarning` if the extension is unavailable
- `fast_litellm/enhanced_monkeypatch.py` — LiteLLM monkeypatching with feature-flag gating, timing, and automatic error fallback
- `fast_litellm/feature_flags.py` & `fast_litellm/feature_flags.json` — feature-flag configuration, env var overrides (`FAST_LITELLM_ENABLED`), and circuit-breaker error tracking
- `fast_litellm/performance_monitor.py` — Python-side metrics tracking and Rust vs Python comparisons
- `fast_litellm/diagnostics.py` — `health_check()` diagnostics for Rust components

## Working Conventions

- **Adding Rust functionality**: implement in `src/*.rs`, expose via `#[pyfunction]` / `#[pyclass]` and register in `src/lib.rs`, rebuild with `uv run maturin develop`, update `fast_litellm/__init__.pyi` / Python wrappers as needed, and add tests in `tests/`.
- **Keep pure-Python fallbacks working**: modules under `fast_litellm/` must import cleanly even without the compiled `_rust` extension (`tests/test_python_modules_import.py`).
- **LiteLLM integration scripts**: `scripts/setup_litellm.sh`, `scripts/run_litellm_tests.sh`, `scripts/compare_performance.py`, and `scripts/test_rust.sh` are available for running upstream LiteLLM tests and benchmarks against this package.
