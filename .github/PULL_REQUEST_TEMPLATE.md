## What and why

<!-- One or two sentences. Link the issue (Fixes #123). -->

## How it was tested

<!-- Commands you ran and what they showed. For bug fixes, a test that failed before the fix. -->

## Checklist

- [ ] `uv run maturin develop` and `uv run pytest tests/` pass
- [ ] `uv run ruff format --check fast_litellm/ tests/ scripts/ examples/` and `uv run ruff check fast_litellm/ tests/` pass
- [ ] If Rust changed: `cargo fmt --all -- --check`, `cargo clippy --all-targets --all-features -- -D warnings` and `cargo test` pass
- [ ] No real provider calls or API keys in tests (use mocks or `mock_response=`)
- [ ] Any speed or memory figure in docs comes from a benchmark in this repo, with versions and date
- [ ] `CHANGELOG.md` updated under `[Unreleased]` for user-visible changes
- [ ] If a coding agent helped, it is mentioned here
