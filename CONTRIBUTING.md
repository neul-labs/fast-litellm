# Contributing

Thanks for your interest in contributing. This project is part of an active development portfolio; APIs and behavior may change between releases. Issues and PRs are welcome.

## Reporting issues

When opening an issue, please include:

- The version (or commit) you're on
- Your platform / language runtime version
- A minimal reproduction
- What you expected vs. what happened

If you have a fix or workaround, mention it — even partial information helps.

## Pull requests

1. **Fork** the repository and create a feature branch from `main`.
2. **Make focused changes**: keep each PR scoped to one logical change.
3. **Add tests** for new behavior or bug fixes when there's a reasonable place to put them.
4. **Run existing tests** locally and ensure they pass.
5. **Write a clear commit message** that explains *why* the change is needed, not just *what* changed.
6. **Open a PR** with a description that covers motivation, approach, and any tradeoffs.

Smaller, well-described PRs are merged faster than large multi-purpose ones.

## Code style

- Match the existing style in the file you're editing.
- If the repo has a formatter or linter configured (`rustfmt`, `black`, `prettier`, etc.), run it before pushing.
- Add type annotations where the language supports them.
- Avoid drive-by reformatting unrelated code in the same PR.

## Tests

- Add tests for new behavior when there's a reasonable place to put them.
- Update tests that the change breaks rather than deleting them; if behavior is genuinely deprecated, document why in the PR.

## Documentation

- Update the README or docs site (`documentation/`) when public behavior changes.
- New features that are reachable from the public API need at least a one-paragraph note.

## Areas that need help

- Documentation polish and missing examples
- Test coverage on edge cases
- Platform-specific bug reports
- Real-world usage notes

## Code of conduct

- Be respectful and constructive.
- Focus on technical merit.
- Help others learn and improve.
- Don't tolerate harassment.

## Questions

Open an issue tagged `question` if you're unsure about:

- Whether a contribution is in scope
- How to set up the development environment
- Architecture or design decisions
- Whether a feature is planned

For anything else, open an issue or start a thread in [Discussions](https://github.com/neul-labs/fast-litellm/discussions). Security reports go through [private vulnerability reporting](https://github.com/neul-labs/fast-litellm/security/advisories/new) (see `SECURITY.md`).

## Releasing

1. Add a `## [X.Y.Z] - YYYY-MM-DD` section to `CHANGELOG.md` (move the `[Unreleased]` entries into it) and bump the version in `Cargo.toml`.
2. Merge to `main`. CI tags `vX.Y.Z` when the `Cargo.toml` version changes and starts the publish workflow; you can also tag `vX.Y.Z` and push the tag yourself.
3. The publish workflow uses that `CHANGELOG.md` section as the GitHub Release notes. If the section is missing, the release job fails before anything is uploaded to PyPI.

Also copy the section into `documentation/docs/release-notes/changelog.md`.

## Finding work and getting help

- Start with the [good first issues](https://github.com/neul-labs/fast-litellm/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) and [help wanted](https://github.com/neul-labs/fast-litellm/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22) lists. Each issue says where to look and has a "Done when" section.
- `good first issue` marks small, self-contained work. `help wanted` means the maintainers would welcome a contribution and it may need more context. `agent-ready` issues name the files involved and have "Done when" criteria, so they suit a coding agent.
- Track labels group related work: `track: agent-frameworks` (LiteLLM, LangChain, LangGraph, CrewAI, PydanticAI integrations), `track: rust-performance` (the PyO3 extension in `src/`), `track: docs-and-content`.
- **Claiming work:** comment "I'd like to take this" on the issue. It is yours for 7 days; if there is no pull request or update by then, it is released and someone else may pick it up. One issue per pull request, linked with `Fixes #N`.
- Small pull requests are reviewed quickly. Expect a first review within a few days.
- Build, test and lint commands are in `CLAUDE.md` and in the pull request template.
- Ask questions in the Q&A category of this repository's [Discussions](https://github.com/neul-labs/fast-litellm/discussions).
- All open work across the organization is on the roadmap board: https://github.com/orgs/neul-labs/projects/1.
- The organization-wide [contributing guide](https://github.com/neul-labs/.github/blob/main/CONTRIBUTING.md) and [code of conduct](CODE_OF_CONDUCT.md) also apply.
- Merged contributions are credited in release notes, and contributors can be listed on [Neul Labs talent](https://github.com/neul-labs/talent) with links to their merged pull requests.
- If you'd like ongoing guidance while you contribute, see the [Open Source Mentorship Programme](https://github.com/orgs/neul-labs/discussions/1).
