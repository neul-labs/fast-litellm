# Changelog

All notable changes to Fast LiteLLM will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- `AdvancedRouter` now has `update_metrics`, `increment_active`, `decrement_active` and `get_metrics`, which feed its `least_busy`, `latency_based` and `cost_based` strategies ([#75](https://github.com/neul-labs/fast-litellm/issues/75))
- Added idle key eviction (`remove_key`, `cleanup_idle`, and opportunistic cleanup every 1,024 checks with a 1-hour idle threshold) to `RateLimiter` and `SimpleRateLimiter`, plus `remove_rate_limit_key` and `cleanup_idle_rate_limits` standalone functions ([#113](https://github.com/neul-labs/fast-litellm/issues/113))

### Changed
- `AdvancedRouter` raises `ValueError` for an unknown strategy, and for a deployment without `model_info.id` when the strategy is not `simple_shuffle` ([#75](https://github.com/neul-labs/fast-litellm/issues/75))
- Named keys in `SimpleRateLimiter` now use the instance's limits on first use and after eviction. For example, at 60 requests per minute each key starts with a burst of 6 instead of 20.

### Security
- Upgraded PyO3 from 0.24 to 0.30 to fix RUSTSEC-2026-0176 (out-of-bounds read in `PyList`/`PyTuple` iterator `nth`/`nth_back`) and RUSTSEC-2026-0177 (missing `Sync` bound on `PyCFunction::new_closure`)

### Fixed
- `AdvancedRouter` strategies other than `simple_shuffle` now have an effect; every strategy picked a random deployment ([#75](https://github.com/neul-labs/fast-litellm/issues/75))
- `reset_errors()` re-enables a feature that was disabled by its errors, with the state it had before. Features disabled by configuration or by poor performance stay disabled ([#85](https://github.com/neul-labs/fast-litellm/issues/85)).
- Concurrent requests for the same key can no longer claim the same remaining slot in a minute or hour window ([#97](https://github.com/neul-labs/fast-litellm/issues/97)).
- Fixed request-ID rollout checks without a configured rollout secret raising an exception (#120).
- Existing sync and async performance wrappers now honor feature state changes, including automatic rollback and temporary disables (#100).
- `litellm.token_counter` is no longer replaced, even with `FAST_LITELLM_RUST_TOKEN_COUNTING=true`. The Rust replacement returned different counts from LiteLLM for messages, tools, images, long texts and `litellm.disable_token_counter` ([#56](https://github.com/neul-labs/fast-litellm/issues/56)). The flag now only logs a warning; count plain text with `fast_litellm.SimpleTokenCounter` directly.
- Requests rejected by the per-minute or per-hour limit no longer use up burst tokens, and requests rejected by the per-hour limit no longer count towards the per-minute limit ([#98](https://github.com/neul-labs/fast-litellm/issues/98))
- `check_rate_limit` now computes `retry_after_ms` from the token bucket refill time (keeping the 1 s fallback when `requests_per_second` is 0) and remaining window duration instead of returning fixed 1 s, 60 s, or 1 h values ([#112](https://github.com/neul-labs/fast-litellm/issues/112))
- `get_connection` with an endpoint that has no scheme, such as `api.openai.com`, no longer makes the connection pool refuse every later request ([#92](https://github.com/neul-labs/fast-litellm/issues/92))
- `estimate_cost`, `get_model_limits` and `validate_input` no longer panic the second time they are called with a model name that only matches the pricing table after normalization, such as `my-gateway/gpt-4o` ([#64](https://github.com/neul-labs/fast-litellm/issues/64))
- An installed wheel now prices models. The table was read from Cargo's `OUT_DIR` at runtime, which does not exist after `pip install`, so every model fell back to the built-in defaults; it is embedded at build time now, and the working-directory fallback is opt-in through `FAST_LITELLM_PRICING_FILE`.

### Changed
- Rust token counting and routing are now opt-in. The wrappers default to LiteLLM because Rust token counts can omit message overhead, tools and images, and routing can be slower ([#11](https://github.com/neul-labs/fast-litellm/issues/11)). To restore either Rust implementation, set `FAST_LITELLM_RUST_TOKEN_COUNTING=true` or `FAST_LITELLM_RUST_ROUTING=true` before importing `fast_litellm`.
- `FAST_LITELLM_RUST_ROUTING` no longer replaces LiteLLM's `Router`; `AdvancedRouter` is a standalone API ([#101](https://github.com/neul-labs/fast-litellm/issues/101)).
- Minimum Rust toolchain for source builds is now 1.85 (required by PyO3 0.30)

## [0.1.10] - 2026-05-07

### Fixed
- Fixed PyPI publish workflow: moved checksums out of `dist/` to prevent `InvalidDistribution` error

## [0.1.9] - 2026-05-07

### Fixed
- Fixed publish workflow by pinning `PyO3/maturin-action` to `v1.51.0` (`latest` tag does not exist)

## [0.1.8] - 2026-05-07

### Security
- Updated `aiohttp` to `>=3.13.4` to resolve multiple CVEs (CVE-2026-34513, CVE-2026-34515, CVE-2026-34516, CVE-2026-34517)

### Changed
- Updated Rust dependencies via `cargo update` including `rand` 0.8.6, `bytes` 1.11.1, `tokio` 1.52.2, and other transitive updates

## [0.1.7] - 2026-01-09

### Changed
- Updated acceleration of LiteLLM proxy
- Documentation improvements

## [0.1.0] - 2024-12-10

### Added
- Initial release of Fast LiteLLM - high-performance Rust acceleration for LiteLLM
- Advanced routing with multiple strategies (simple_shuffle, least_busy, latency_based, cost_based)
- Token counting using tiktoken-rs with model-specific encodings (cl100k, o200k, p50k, r50k)
- Thread-safe rate limiting with token bucket and sliding window algorithms
- Connection pooling with health tracking and lifecycle management
- Feature flag system for gradual rollout and canary deployments
- Comprehensive performance monitoring with real-time metrics
- Automatic fallback to Python implementations on errors
- Lock-free data structures using DashMap for concurrent operations
- Zero-configuration automatic acceleration on import
- Complete type hints and type stubs
- Comprehensive documentation and examples
- Memory pressure benchmarks for high-cardinality workloads

### Performance (vs production-grade Python with thread-safety)
- **3.2x faster** connection pooling (DashMap lock-free)
- **1.6x faster** rate limiting (atomic operations)
- **1.5-1.7x faster** large text tokenization
- **42x more memory efficient** for high-cardinality rate limiting (1000+ keys)
- **1.2x faster** concurrent connection pool operations
