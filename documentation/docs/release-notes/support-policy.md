# Support Policy

Fast LiteLLM accelerates LiteLLM both through standalone Rust components (`SimpleRateLimiter`, `SimpleConnectionPool`, `SimpleTokenCounter`, `AdvancedRouter`) and by monkey-patching LiteLLM internals (`litellm.utils.token_counter` and `litellm.router.Router`). Because internal LiteLLM APIs evolve frequently, this policy defines which `fast-litellm`, LiteLLM, and Python versions are supported, how long releases are maintained, and how deprecations are communicated.

For the automated CI test report from the latest run, see [`COMPATIBILITY.md`](https://github.com/neul-labs/fast-litellm/blob/main/COMPATIBILITY.md) and the [Compatibility](compatibility.md) page.

## Supported Versions

| fast-litellm Version | LiteLLM Range | Python Range | Status |
|----------------------|---------------|--------------|--------|
| `0.1.9` – `0.1.10` (latest `0.1.x`) | `>=1.83.7` | `>=3.9` (wheels: 3.9–3.13) | **Supported** |
| `0.1.7` – `0.1.8` | `>=1.80.0` | `>=3.9` | **Unsupported** |
| `0.1.0` – `0.1.6` | `>=1.80.0` (unbounded in package metadata) | `>=3.8` (`>=3.8.1` for `0.1.2`–`0.1.6`) | **Unsupported** |

> **Note on Python 3.9 and `pyproject.toml`:** `pyproject.toml` declares `requires-python = ">=3.9"` and `litellm>=1.83.7`, matching the `0.1.9`–`0.1.10` row above, and prebuilt wheels are published for Python 3.9–3.13. Because Python 3.9 reached upstream end of life in October 2025 and LiteLLM itself requires Python `>=3.10` starting with `1.83.10` (capping Python 3.9 installs at LiteLLM `1.83.x`), Python 3.9 support is deprecated and scheduled for removal in `0.2.0` (tracked in [#13](https://github.com/neul-labs/fast-litellm/issues/13)).

### Status Definitions

- **Supported**: Receives bug fixes, LiteLLM compatibility updates, security fixes, and prebuilt wheels for supported platforms.
- **Security fixes only**: Receives critical security patches only; no new features or upstream LiteLLM compatibility updates.
- **Unsupported**: No longer maintained. Users should upgrade to the latest supported release.

## Semantic Versioning (`0.x` Releases)

Fast LiteLLM follows [Semantic Versioning 2.0.0](https://semver.org/). While the package is in `0.x` (pre-`1.0.0`):

- **Patch releases (`0.x.y`)**: Contain bug fixes, security updates, performance improvements, and compatibility updates for new LiteLLM releases. Patch releases do not intentionally break the public `fast_litellm` Python API, environment variables, or minimum Python version.
- **Minor releases (`0.x.0`)**: May introduce breaking changes to the public `fast_litellm` API or configuration, raise the minimum supported `litellm` version, or drop end-of-life Python versions after the deprecation notice period.
- **Maintenance window**: Only the latest patch release of the current minor line (`0.1.x`) is actively supported. When a new minor line (for example, `0.2.0`) is released, the previous minor line moves to **Security fixes only** for **90 days**, after which it becomes **Unsupported**.
- **Post-`1.0.0`**: Once `1.0.0` is released, breaking changes will only occur in major releases (`X.0.0`).

## LiteLLM Version Support

- **Supported range**: Each minor release of `fast-litellm` declares its minimum supported `litellm` version in `pyproject.toml` (currently `litellm>=1.83.7` for `0.1.9`–`0.1.10`) and targets compatibility with the latest stable LiteLLM `1.x` release.
- **Target lag for new LiteLLM releases**:
  - Compatibility against the latest stable LiteLLM release is checked weekly in CI.
  - When a new LiteLLM release changes internal APIs patched by `fast-litellm`, the target is to ship a compatibility patch within **5 business days**.
  - For regressions that break `import fast_litellm` or default LiteLLM proxy startup, the target is **2 business days**.
  - If an upstream change breaks a specific patch before a release is out, `fast-litellm`'s automatic fallback disables the affected patch and falls back to LiteLLM's Python implementation.
- **Pinned / older LiteLLM versions**: Standalone Rust APIs (`SimpleRateLimiter`, `SimpleConnectionPool`, `SimpleTokenCounter`, `AdvancedRouter`) do not rely on LiteLLM internals and continue to work independently. Monkey-patching of `litellm.*` is only supported on LiteLLM versions within the table above.

## Python Version Support

Fast LiteLLM follows the upstream [Python release cycle](https://devguide.python.org/versions/):

- **Supported versions**: All non-EOL CPython `3.x` minor versions supported by both PyO3/maturin and LiteLLM.
- **Dropping EOL versions**: Once a CPython minor version reaches upstream end of life, support is deprecated and removed in the next `fast-litellm` minor release (never in a patch release).
  - Python 3.8 (EOL October 2024) was dropped from `requires-python` in `0.1.7`.
  - Python 3.9 (EOL October 2025) remains buildable and has prebuilt wheels throughout `0.1.x`, and is scheduled to be dropped in `0.2.0`.
- **Adding new Python versions**: Prebuilt wheels for a new CPython minor version are added within **30 days** of upstream PyO3 and maturin support becoming available.

## Deprecation Notice Period

Before dropping a Python version, raising the minimum `litellm` version, or removing/changing a public API or environment variable, Fast LiteLLM provides at least **30 days** and **one minor release** of advance notice via:

1. A `Deprecated` entry in [`CHANGELOG.md`](https://github.com/neul-labs/fast-litellm/blob/main/CHANGELOG.md) and the GitHub Release notes.
2. An update to this Support Policy page.
3. Runtime `DeprecationWarning` emissions for deprecated Python APIs where practical.

Urgent security fixes or upstream LiteLLM breaking changes that cannot be safely shimmed may require a shorter window; any such exception is documented prominently in `CHANGELOG.md` and the release notes.
