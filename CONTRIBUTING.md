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

- All open work is on the Neul Labs roadmap board: https://github.com/orgs/neul-labs/projects/1. Each item has a priority (P0 is most urgent) and a size (S is under two hours, M about a day, L several days).
- `good first issue` marks small, self-contained work. `help wanted` means the maintainers would welcome a contribution. `agent-ready` issues name the files involved and have "Done when" criteria, so they suit a coding agent.
- Comment on an issue to claim it before you start, and link it from your pull request.
- Build, test and lint commands for this repository are in `CLAUDE.md`.
- Ask questions in the Q&A category of this repository's [Discussions](https://github.com/neul-labs/fast-litellm/discussions).
- The organization-wide [contributing guide](https://github.com/neul-labs/.github/blob/main/CONTRIBUTING.md) and [code of conduct](https://github.com/neul-labs/.github/blob/main/CODE_OF_CONDUCT.md) also apply.
- If you'd like ongoing guidance while you contribute, see the [Open Source Mentorship Programme](https://github.com/orgs/neul-labs/discussions/1).
