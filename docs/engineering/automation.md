# Generate repository checks

For the two-field start and private exports, use [automatic jobs](autonomous.md). To reproduce the earlier viewer steps on this page, choose **Guided mode**.

Use **Compare** for two implementations. Use **Migrate** for a reviewed author to create or change a target. Both paths pin the input, infer runnable settings and propose examples before any application code runs. Read [the measured results](../product/automation-results.md) and [worker requirements](repository-driver.md) first. Use synthetic inputs and an isolated state directory outside both projects. Keep reports, drafts, tokens and receipts private.

## Prepare a trusted host

Install the CLI and built viewer from this checkout using [the installation guide](repositories.md). Run the launcher in the trusted checkout with that Python environment. Prefer a dedicated Linux worker with runsc. The explicit `--desktop` option is for reviewed low-risk workloads in the local Docker Desktop Linux VM. Do not use it to evaluate arbitrary untrusted code.

```sh
python -I scripts/workbench.py --install js,python,c view
python -I scripts/workbench.py --catalog view
```

The first command authorizes network downloads of selected published manifests and the Python observer from the [pinned catalog](../../bisim/repo_images.py). Use the second command with previously installed images. Neither option lets an input select a remote image. Review pins, platform availability, licenses and image contents before installation. Override a local toolchain with `--toolchain kotlin=bisim-kotlin:2.2.21` or select `--source-image` and `--target-image` explicitly. Keep the same settings through verification. Browser and database projects need [additional images](toolchains.md). Build offline caches separately for missing dependencies.

In the viewer choose folders or GitHub URLs and allow public fetch if needed. Inspect each tree and its omissions. Use **Generate checks** on a fresh draft. For an application and data move, rehearse the transfer first. Inspect the startup, inputs, permitted files and sharing settings. **Capture source** runs two fresh copies. Inspect the resulting rules before approving. A stable source bug can become a stable expectation. Use the run option with approval to continue through authorized jobs. Review differences, gaps and any proposal before accepting. Export to a new directory and verify the delivery.

## CLI example

Use the following commands one at a time. Replace uppercase placeholders with the IDs, reviewed digests and new absolute directory returned or selected at each step. A local directory replaces a URL without `--fetch`. For two existing projects use `--mode compare --source SOURCE --target TARGET --auto` instead of the migration arguments.

```sh
python -I scripts/workbench.py --catalog open --mode migrate --source https://github.com/sindresorhus/is-absolute-url/commit/5fc796fd8b7d320d7304e15e8151120b6b987e16 --language python --fetch --auto --json
python -I scripts/workbench.py --catalog capture ID --confirm --json
python -I scripts/workbench.py --catalog plan ID --json
python -I scripts/workbench.py --catalog approve ID --digest CAPTURE_DIGEST --confirm --run --json
```

Compare can now return a decision. A new migration defaults to the [local task handoff](repositories.md). Submit the independent proposal through that interface, then run `python -I scripts/workbench.py --catalog resume ID --confirm --json`. To opt into a native author instead, omit `--auto` when opening, then run `python -I scripts/workbench.py --catalog auto ID --client codex --share-context` before capture. Claude is also available. Review the actual disclosure, allowed paths and three-start limit. Approving and running that scope can launch a signed-in client and incur charges. The author cannot accept the result. The operator must keep signing credentials and private project contents outside the author context.

```sh
python -I scripts/workbench.py --catalog accept RUN --digest REVIEWED_RESULT_DIGEST --confirm --deliver NEW_DIRECTORY --json
python -I scripts/workbench.py --catalog ci RUN --project --json
```

Inspect the **delivery** result. A failed recheck invalidates acceptance even if bytes match. The project gate returns 2 on generated partial coverage, including the example above. Compare a whole run for CI. A single-case replay is diagnostic. Changing pins, the worker or verifier, the scope or learned evidence can require another capture and approval.

## What the draft covers

The [detector](toolchains.md) separates discovery from build, following the separation in [Buildpacks detection](https://buildpacks.io/docs/for-platform-operators/concepts/lifecycle/detect/). The controller supplies commands and resolves trusted images. The worker enforces [Docker execution constraints](https://docs.docker.com/reference/cli/docker/container/run/). It cannot install arbitrary missing dependencies from the internet.

- Single-argument commands use integer neighbors where a boundary can be inferred. A single option or line input can be inferred. An uninformative argument probe can propose one standard-input retry. Review and authorize a fresh capture.
- Supported JavaScript, TypeScript and Python library shapes use synthetic strings. The author can receive bounded scalar examples. The final batch stays out of the task. The probes are public and finite, so also review the code for special casing.
- HTTP generation considers up to four routes and simple bodies. Mutations need independent storage evidence. Public task examples can include the method, path, response status, presence of a body and an affected key composed entirely of public synthetic probe numbers. They omit raw bodies, rows and held-out inputs. Review the schema and examples before sharing. The [transfer guide](repo-transfer.md) covers SQLite snapshots, PostgreSQL installation and approved recovery. A browser probe needs an observable flow and a prepared browser image.
- Repeated candidate build or schema failures can request a bounded repair. An interrupted observer, unstable reference or ambiguous error needs reconciliation before another attempt. A blocked draft returns a reason. Keep its workspace ID and supply a reviewed profile or operation if inference is insufficient.

Large archives, monorepos, authentication, arbitrary protocols, complex user journeys, business policies, distributed writes and unrecognized schemas can all leave gaps. Inspect each omission and add independent evidence before making a broader claim. Generated scopes leave the inventory unreviewed by design.
