# Contributing to Bisim

The [checkout pilot](docs/quickstart.md) is runnable from source. The [implementation plan](docs/implementation.md) separates current behavior from future requirements.

## Start with one observable outcome

1. Find the [requirement](docs/README.md) and [acceptance test](docs/product/acceptance.md). Check existing issues and pull requests. Discuss changes to the contract before building them.
2. Fork the repository and branch from current `main`. Use English for filenames, code, comments, interface copy, documentation, issues, PRs, and commits.
3. Reproduce the behavior through a public interface. Add a failing case and its control. For example, a wholesale discount fix must preserve the retail price.
4. Keep browser and storage details in adapters. Keep the comparator independent of the application. Update the relevant guide and link new pages from the documentation index. Follow the [context guide](docs/context.md) for shared agent instructions.

## Local checks

Use a full Git clone and activate a fresh Python 3.10+ virtual environment. The documentation check and standalone CLI use the standard library. Install the agents extra to test the pinned MCP schemas.

```sh
python -I scripts/context.py
python -m pip install ".[agents,shared]"
python -m unittest discover -s tests -v
git diff --check
git diff --cached --check
```

Docker and native client tests skip by default. Windows may skip three symbolic link tests when the account lacks permission. Linux CI runs them. To match CI linting and check the CLI entry point, run the following commands.

```sh
python -m pip install --only-binary=:all: ruff==0.17.7
ruff check
ruff format --check
bisim --help
```

For runtime or behavior changes, rebuild the trusted image and run the [acceptance suite](docs/quickstart.md#run-the-acceptance-suite). The build tests the SQLite reader. For changes to dependencies, review the Dockerfile, package manifest, lockfile, and installation scripts together. Check the production dependency tree with `npm audit --prefix runtime --omit=dev`.

## Test the viewer

With Node.js 24 and npm available, start at the root of a trusted full clone. Activate the virtual environment and rebuild the [local viewer](docs/design/viewer.md) before installing the Python package. The wheel includes the current build. Reinstall it after frontend changes.

```sh
npm ci --prefix viewer --ignore-scripts --no-fund --no-audit
npm run build --prefix viewer
python -m pip install ".[agents]"
cd viewer
npx playwright install --only-shell chromium
npm test
cd ..
```

The [Playwright suite](viewer/tests/review.spec.mjs) serves a disposable clone with private state. It tests agent setup, keyboard navigation, motion preferences, layout, accessibility and offline exports. Install Chromium system libraries with `npx playwright install-deps chromium` on a fresh Linux runner if needed.

For full acceptance, build the [checkout image](docs/quickstart.md#start-from-a-trusted-clone) and run the following from the root. These shell examples use per-command environment variables. In PowerShell use the pattern under [native clients](#test-native-clients).

```sh
BISIM_VIEWER_E2E=1 npm test --prefix viewer -- --grep "live checkout"
BISIM_PARITY_E2E=1 python -m unittest discover -s tests -p test_parity.py -v
BISIM_E2E=1 python -m unittest discover -s tests -p test_recovery.py -v
BISIM_ADVISORY_E2E=1 python -m unittest discover -s tests -p test_advisory.py -k historical -v
```

For benchmark changes, follow the [measurement plan](docs/product/measurements.md). Review the [viewer lockfile](viewer/package-lock.json) with its manifest and build script. Keep screenshots synthetic, remove metadata, and exclude session links, profiles and traces.

## Test flow migration

Use the [built viewer](#test-the-viewer), installed verifier with the agents and shared extras, full Git history and a freshly rebuilt checkout image. Run these commands from the repository root. For PowerShell use the environment variable pattern under [native clients](#test-native-clients).

```sh
BISIM_E2E=1 python -m unittest discover -s tests -p test_python_store.py -v
BISIM_E2E=1 python -m unittest discover -s tests -p test_migration.py -v
BISIM_SHARED_E2E=1 python -m unittest discover -s tests -p test_shared.py -v
BISIM_MIGRATION_E2E=1 BISIM_VIEWER_E2E=1 npm test --prefix viewer
```

The [cross-language suite](tests/test_python_store.py) compares the original Pages checkout to a Flask rewrite. The [migration suite](tests/test_migration.py) exercises the permission boundary, stale plans, expiry, concurrent requests and recovery. The [browser tests](viewer/tests/migration.spec.mjs) submit two scripted edits over the real CLI in disposable clones, inspect the dependent flow, reload, decide and check the downloaded patch. A third run disables a required reader. Neither an AI account nor a provider key is needed. The [shared test](docs/engineering/shared.md) uses simulated sign-in under one OS account. Keep remote execution off.

## Test native clients

Use the installed Codex and Claude Code CLIs and build the [trusted image](docs/quickstart.md#start-from-a-trusted-clone). Start in the full clone with the virtual environment active. No provider account is required. The test suite creates disposable clones and client homes. Each synthetic model endpoint binds only to loopback. Actual client discovery, skill expansion, permissions, worker execution, Chromium, SQLite, and the comparison are exercised end to end.

```sh
BISIM_CLIENT_E2E=1 python -m unittest discover -s tests -p test_clients.py -v
```

In PowerShell, enable the tests for one command.

```powershell
$env:BISIM_CLIENT_E2E = "1"
try { python -m unittest discover -s tests -p test_clients.py -v }
finally { Remove-Item Env:BISIM_CLIENT_E2E }
```

Add `-k codex` or `-k claude` to select one client. Use `-k single_prompt` to run only the display-only patch scenario in both clients. Each conversation must return the displayed amount, stored amount, first difference, and omitted flow from one run. Set `BISIM_DIAGNOSTICS` to a new private directory outside the repository to retain sanitized reports. Existing reports cannot be overwritten. Review the [client lockfile](tests/clients/package-lock.json) when updating CLI versions. The [acceptance procedure](docs/agents/connection.md#first-connection-on-a-clean-machine) explains what to check manually.

## Test supervised repair

Use the [viewer build and Chromium](#test-the-viewer), installed verifier, both [native clients](#test-native-clients) and trusted checkout image. The following tests run without personal accounts. In PowerShell set each named environment variable to `"1"` for the corresponding command and remove it afterwards as shown above.

```sh
BISIM_CLIENT_E2E=1 python -m unittest discover -s tests -p test_repair_providers.py -v
BISIM_REPAIR_BROWSER=1 python -m unittest discover -s tests -p test_repair_e2e.py -k browser_launch -v
BISIM_REPAIR_E2E=1 BISIM_REPAIR_BROWSER=1 python -m unittest discover -s tests -p test_repair_e2e.py -v
BISIM_E2E=1 python -m unittest discover -s tests -p test_reproduction.py -v
```

The browser-only command exercises the launch buttons without Docker. It substitutes the terminal and checkout observations. The full command includes those checks and the [A7 exercise](docs/product/acceptance.md#supervised-repair-results) with real orders. Both use isolated client homes and local scripted replies.

A7 submits an insufficient change, revokes the next attempt and verifies a correct change in a full temporary clone. Browser assertions inspect the diff and cancel the confirmation. The authenticated test then checks both denial and explicit application in that clone. Add `-k codex` or `-k claude` to the full command to run one client. The [reproduction checks](docs/engineering/comparison.md#shortening-a-reproduction-in-p1) use both historical failures and a control.

For a live session, obtain authorization for client usage first. Use a disposable full clone at the matching candidate revision and follow the [repair walkthrough](docs/agents/repair.md#try-a-repair). Keep the client terminal visible. Verify the project, inspect any prompts, check that the proposal was submitted and confirm the two linked results. Compare the working copy before and after cancelling application. Keep account details, prompts and session links out of reports. The [blinded study](docs/product/measurements.md#repair-value) requires separate participants.

## Submit for review

Use a public Git identity and a GitHub-provided private email address. Review every commit and attachment against the [security policy](SECURITY.md). Include only synthetic data. State the checks you ran, their outcomes and any coverage gaps. Link the requirement and identify compatibility implications.

Keep the historical pilot commits reachable. Preserve the Flask rewrite at `224eceb` when merging the migration work. A squash or rebase that drops this commit breaks the pinned comparisons in a fresh clone. Changes to the pilot should add a new revision and a test that pins its full commit ID.

Respect the [code of conduct](CODE_OF_CONDUCT.md). Contributions are made under the repository's [MIT license](LICENSE).
