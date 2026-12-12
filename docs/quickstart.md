# Run the Field Paper checkout

The example store, Field Paper Supply, has a Pages Router reference, six App Router revisions and a [Python / Flask rewrite](#compare-the-flask-rewrite). Each is executable source in Git. The orders and customers are synthetic. The [checkout contract](engineering/comparison.md#wholesale-checkout) supplies the expected outcome. The examples exercise the local verifier without changing your branch or contacting a model.

## Start from a trusted clone

Use Python 3.10+, Git, and local Docker with Linux containers. A normal clone includes the historical commits. Source archives and single-commit checkouts lack them. The app has a 2 GiB memory limit and the observer a 1 GiB limit. Allow additional space for the engine, build, and image.

```sh
git clone https://github.com/maurild14/bisim.git
cd bisim
docker build -t bisim-checkout:1 runtime
python -m bisim doctor
```

The build downloads dependencies. It tests the [SQLite reader](../runtime/reader.cjs) before completing. Rebuild when the runtime changes, including when upgrading from the Next.js-only image. Verification uses the local image ID and private loopback. `doctor` probes the container restrictions and reports Node, Chromium, Python, Flask, the image ID, available disk space, and adapters. If it fails, check the local Docker context, Linux container support, and image tag. There is no host fallback.

The examples use `python -m bisim` from this trusted root. You can also install the CLI in an activated virtual environment with `python -m pip install --no-deps .` and use `bisim`. The installation does not include the Git history or Docker image. For a separate compatible checkout, run the installed verifier from a trusted location with `bisim --project PATH` before the command. Keep the verifier and image under your control.

## Reproduce a hidden change

```sh
python -m bisim init --reference 4968138 --candidate 1c9ef49
python -m bisim compare --reference 4968138 --candidate 1c9ef49 --flow wholesale
```

The preview reads both Git trees and describes each lifecycle, save action, fingerprint, and reader. It does not run store code. The comparison runs the reference twice from clean data. Each observation selects the customer, reviews the order, goes back, reviews again, and saves. **Save** in Pages maps to **Confirm purchase** in App.

The first command previews the plan. The second should finish with exit **1** and the following line.

```text
wholesale · regression · Save · amount · expected USD 90 · stored USD 100
```

Replace `RUN_ID` with the printed ID. Inspect the evidence and check the true fix in a new, linked attempt. A repeat keeps the original flow selection. Run a fresh comparison without `--flow` to include the retail control.

```sh
python -m bisim inspect RUN_ID --json
python -m bisim repeat RUN_ID --candidate 9944233
python -m bisim compare --reference 4968138 --candidate 9944233
```

For the failure, `result.cases[0].screenshots_match` is true. Compare the candidate's `confirmation` of 9000 with `orders[0].amount` of 10000. Values are integer cents. Only the normalized data and screenshot hashes enter the report. Check `coverage.omitted` as well as `coverage.complete`. A wholesale-only pass leaves retail untested.

## A3 and A4 results

The [acceptance tests](../tests/test_pilot.py) pin the full hashes. The table records the expected and locally observed outcomes with [Pages `4968138`](https://github.com/maurild14/bisim/commit/4968138589ce6ce2147d1168fc5ed8fe22587bc8) as reference. Substitute a candidate in the comparison above to repeat a case.

| Test | Candidate | Observation | Exit |
| --- | --- | --- | ---: |
| A3 · Lost discount | `1c9ef49` | Matching confirmation screenshots. One order for USD 100 instead of USD 90. | 1 |
| A3 · Display-only patch | `6e4c39e` | Matching screenshots. The stored amount is still USD 100. | 1 |
| A3 · Duplicate | `bf82756` | Matching screenshots. Two USD 90 orders instead of one. | 1 |
| A3 · Fix and control | `9944233` | One USD 90 wholesale order and one USD 100 retail order in separate runs of the flow. | 0 |
| A4 · Allowed DOM change | `340d823` | The named summary section preserves the wholesale result. | 0 |
| A4 · Ambiguous action | `fcccaeb` | Two matching purchase controls. The controller stops without choosing one. | 2 |
| A4 · Reference reader absent | `9944233` with `--without-reader reference` | Persistence unverified. Candidate skipped. | 2 |
| A4 · Candidate reader absent | `9944233` with `--without-reader candidate` | Confirmation observed. Persistence unverified. | 2 |

The local run used Windows with Linux containers, Python 3.12.10, Node 24.24.0, Chromium 158.0.8127.107, and the [locked runtime](../runtime/package-lock.json). Chromium comes from Alpine at build time and can change on rebuild. Each plan records the actual runtime. These cases cover the bundled store. A production rule owner must still approve any external contract and its readers. Separate [measurements](product/measurements.md) and [recovery tests](engineering/state.md#recover-after-an-interruption) cover warm performance and interruption during Save.

## Compare the Flask rewrite

Use a full checkout containing `224eceb` and the rebuilt image. The first command previews the pinned sources and the second exercises both flows.

```sh
python -m bisim init --reference 4968138 --candidate 224eceb --target flask
python -m bisim compare --reference 4968138 --candidate 224eceb --target flask
```

`--target flask` keeps the Next.js reference in `examples/store` and selects `examples/python-store` for the candidate. **Place order** performs the same operation as **Save**. Expect exit **0** with one USD 90 wholesale order and one USD 100 retail order in separate databases. To try local edits, replace `--candidate 224eceb` in the comparison with `--worktree`. Bisim fingerprints the two candidate files and runs a private copy in Docker.

Check the effect of a missing reader with a second comparison.

```sh
python -m bisim compare --reference 4968138 --candidate 224eceb --target flask --flow wholesale --without-reader candidate
```

Expect exit **2** and incomplete coverage even though the store confirms USD 90. The [Field Paper results](product/compatibility.md#field-paper-rewrite) include the two hidden write defects and the tested versions. This combination remains under evaluation outside the bundled store.

## Run the acceptance suite

Use a trusted checkout after building the image. The suite creates a temporary private state directory. It also checks duplicate requests, deferred work, cancellation, repeat, export, deletion, and reference capture.

On Linux, run the following command.

```sh
BISIM_E2E=1 python -m unittest discover -s tests -p test_pilot.py -v
```

In PowerShell, enable the tests for one command.

```powershell
$env:BISIM_E2E = "1"
try { python -m unittest discover -s tests -p test_pilot.py -v }
finally { Remove-Item Env:BISIM_E2E }
```

For the [cross-language cases](../tests/test_python_store.py), replace `test_pilot.py` with `test_python_store.py` in either command. The suite injects both faults in memory and leaves the committed checkout intact.

The [CI workflow](../.github/workflows/ci.yml) repeats the pilot after pushes to `main`. This workflow tests Bisim itself. The separate [checkout advisory](engineering/github.md) verifies reviewed store trees on pull requests.

## Inspect and clean up

Use `python -m bisim list` to recover a run ID. After [building the viewer](../README.md#open-the-viewer), open a saved run with `bisim view RUN_ID`. `inspect RUN_ID --export PATH.json` requires a new file outside the project. Review the export before sharing it. Use `cancel RUN_ID` to request a stop, then inspect until the run is terminal. `purge RUN_ID --confirm` deletes the stored result and invalidates its exit code. It retains the plan and request history. Exported copies remain under your control.

See the [CLI reference](engineering/cli.md) for profile settings, capture, deferred work, and errors. Read [storage and retention](engineering/state.md) and the [security limits](security.md) before changing the fixture or isolation profile.
