# CLAUDE.md

See [AGENTS.md](AGENTS.md) for the authoritative project guide, including build, test, lint/format commands, architecture (`src/` vs `fast_litellm/`), and development conventions.

## Quick Reference

- **Import order**: Always `import fast_litellm` before `import litellm`.
- **Setup & build**: `uv sync --all-extras && uv run maturin develop`
- **Python tests**: `uv run pytest tests/`
- **Rust tests**: `cargo test`
- **Lint & format (matches `.github/workflows/ci.yml`)**:
  - `uv run ruff format --check fast_litellm/ tests/ scripts/ examples/`
  - `uv run ruff check fast_litellm/ tests/`
  - `uv run mypy fast_litellm/`
  - `cargo fmt --all -- --check`
  - `cargo clippy --all-targets --all-features -- -D warnings`
  - *(Legacy `black`/`isort`/`flake8` cleanup in `Makefile`/`pyproject.toml`/`.flake8` is tracked in [#18](https://github.com/neul-labs/fast-litellm/issues/18).)*
