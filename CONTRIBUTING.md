# Contributing to Bisim

Bisim is at the specification stage. You can help by clarifying a contract, finding a gap in a test case, improving an English mockup, or fixing the documentation checks. The [implementation plan](docs/implementation.md) tracks work on the verifier.

## Start with one observable outcome

1. Find the relevant [requirement](docs/README.md) and [acceptance test](docs/product/acceptance.md). Check existing issues and pull requests. Discuss broad contract changes before building them.
2. Fork the repository, create a branch from current `main`, and keep the change focused. Use English for filenames, code, comments, interface copy, documentation, issues, PRs, and commits.
3. Describe what should happen, what would prove it, and what remains unknown. For example, exercise a dropped discount with a synthetic order and include a retail control.
4. Update the owning document and link new pages from the documentation index. Follow the [context guide](docs/context.md) if the change affects both agent entry points.

## Local checks

Use Python 3.10 or newer. These checks use only the standard library and require no model credentials, Docker installation, or network access.

```sh
python -I scripts/context.py
python -I -m unittest discover -s tests -v
git diff --check
git diff --cached --check
```

On Windows, the symbolic link test may skip when the account cannot create links. Linux CI exercises it. If you change the checker, include both a valid example and a failing case.

## Submit for review

Use a public Git identity and a GitHub-provided private email address. Review every commit and attachment against the [security policy](SECURITY.md). Include only synthetic data. Describe the checks you actually ran, their outcome, and any coverage gaps. Link the relevant issue or requirement and state any compatibility implications.

Respect the [code of conduct](CODE_OF_CONDUCT.md). Contributions are made under the repository's [MIT license](LICENSE).
