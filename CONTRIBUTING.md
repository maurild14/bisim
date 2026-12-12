# Contributing to Bisim

The [checkout pilot](docs/quickstart.md) is runnable from source. The [implementation plan](docs/implementation.md) separates current behavior from future requirements.

## Start with one observable outcome

1. Find the [requirement](docs/README.md) and [acceptance test](docs/product/acceptance.md). Check existing issues and pull requests. Discuss changes to the contract before building them.
2. Fork the repository and branch from current `main`. Use English for filenames, code, comments, interface copy, documentation, issues, PRs, and commits.
3. Reproduce the behavior through a public interface. Add a failing case and its control. For example, a wholesale discount fix must preserve the retail price.
4. Keep browser and storage details in adapters. Keep the comparator independent of the application. Update the relevant guide and link new pages from the documentation index. Follow the [context guide](docs/context.md) for shared agent instructions.

## Local checks

From a full clone of the repository, use Python 3.10+ and Git. These checks run offline with the Python standard library.

```sh
python -I scripts/context.py
python -m unittest discover -s tests -v
git diff --check
git diff --cached --check
```

Docker tests skip by default. Windows may skip two symbolic link tests when the account lacks permission. Linux CI runs them. To match CI linting and test the installed entry point, activate a fresh virtual environment and run the following commands.

```sh
python -m pip install --only-binary=:all: ruff==0.17.7
ruff check
ruff format --check
python -m pip install --no-deps .
bisim --help
```

For runtime or behavior changes, rebuild the trusted image and run the [acceptance suite](docs/quickstart.md#run-the-acceptance-suite). The build tests the SQLite reader. For changes to dependencies, review the Dockerfile, package manifest, lockfile, and installation scripts together. Check the production dependency tree with `npm audit --prefix runtime --omit=dev`.

## Submit for review

Use a public Git identity and a GitHub-provided private email address. Review every commit and attachment against the [security policy](SECURITY.md). Include only synthetic data. State the checks you ran, their outcomes and any coverage gaps. Link the requirement and identify compatibility implications.

Keep the historical pilot commits reachable. A shallow clone or a rewrite that drops those revisions prevents reproduction. Changes to the pilot should add a new revision and a test that pins its full commit ID.

Respect the [code of conduct](CODE_OF_CONDUCT.md). Contributions are made under the repository's [MIT license](LICENSE).
