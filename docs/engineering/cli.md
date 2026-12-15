# CLI and automation

The local [CLI](../../bisim/cli.py) works without an AI account or global integrations. Run `python -m bisim` from a trusted clone or use the installed `bisim` command. Start with the [checkout quickstart](../quickstart.md). The operations below define P0. The project connections implement C3. The [local viewer](../design/viewer.md) retrieves numbered events. The CLI returns snapshots.

## Operations

| ID | Operation | Required behavior |
| --- | --- | --- |
| C1 | Diagnose | Report versions, permissions, browser, available isolation, free space, connectors, and network policy. Explain missing prerequisites and remedies without exposing secrets. |
| C2 | Initialize | Identify the project root and inspect each version's environment and evidence readers separately. Review preparation, startup, readiness checks, data reset, and shutdown for each side. Discovery must never execute repository code. Preview changes before saving. |
| C3 | Connect | Detect available clients. Install or remove a skill and register or remove MCP independently per project. Show affected files, preserve existing settings, and [test the connection](../agents/connection.md). |
| C4 | Capture | Record a guided flow or import a compatible test. Propose checkpoints, verify reference stability, and leave approval to an independent reviewer. |
| C5 | Compare | Accept revisions and a selection of flows. Support synchronous and deferred runs. Include uncommitted local work only on explicit request, using a private snapshot with its own fingerprint. |
| C6 | Inspect | Retrieve status and the report, open the viewer, export a sanitized reproduction, or repeat a case on the same revision or a new candidate. |
| C7 | Interrupt | Cancel a run the caller owns, release resources, and record incomplete steps. Allow deletion of local evidence under the retention policy. |

## Available commands

Use [`bisim data`](data-evidence.md) to rehearse a relationship mismatch or compare reviewed, frozen synthetic snapshots.

For the migration preview, use [`bisim flow`](discovery.md) for discovery and [`bisim project`](rehearsal.md) for trusted cross-language examples. Both use v2 records.

Set `--project PATH` before the command to select another compatible Git checkout. The default is the current project. Use `--help` on each command for its arguments.

| Operation | Example after `python -m bisim` | Effect |
| --- | --- | --- |
| C1 | `doctor` | Check the Git root, probe container restrictions and browser, and report versions, space, and adapters. |
| C2 | `init --reference 4968138 --candidate 9944233` | Preview each lifecycle. Add `--write` to save full commit IDs in a private profile. Repeating the same write preserves the file. |
| C3 | `connect codex skill` or `connect claude mcp` | Preview one project integration. Use `--confirm` to install. Follow the [connection guide](../agents/connection.md) for scope and access restrictions. |
| C3 | `worker codex` or `worker claude` | Keep this client’s authorized comparison queue active in another terminal. Ctrl+C stops it. |
| C3 | `doctor --client codex` | Check the skill, server registration, stdio tool discovery, test call, and worker readiness separately. |
| C3 | `revoke claude` or `disconnect codex mcp` | Preview denial of access or removal of one integration. Use `--confirm` to apply. |
| C4 | `capture --reference 4968138 --import-flow examples/wholesale.json` | Import the exact [checkout/v1 steps](../../examples/wholesale.json) or choose built-in flows with `--flow`. A stable capture returns `pending_review` with a null verdict. |
| C5 | `compare --reference 4968138 --candidate 1c9ef49 --flow wholesale` | Repeat `--flow` to select additional flows. Omitting the flag selects wholesale and retail. |
| C5 | `compare --reference 4968138 --worktree` | Include the local store with uncommitted changes. Its fingerprint replaces the candidate commit. Do not combine with `--candidate`. |
| C5 | `compare --reference 4968138 --candidate 224eceb --target flask` | Resolve the Flask candidate separately. Use the same arguments with `init --write` to pin this pair for the project and future grants. |
| P2 | `migration PLAN_ID --json` | Read the [approved candidate task](../agents/migration.md). Pipe one UTF-8 replacement with `--submit` to start both checks. The viewer owns approval, rejection and acceptance. |
| C6 | `list` or `inspect RUN_ID --json` | Retrieve this project's queue or a single record. Use `inspect RUN_ID --export PATH.json` to create a new report outside the project. |
| C6 | `view` or `view RUN_ID --flow wholesale` | Open the latest run or one case in the default browser. [Build the viewer](../../README.md#open-the-viewer) first. Ctrl+C stops the local server. |
| R1 | `view --session codex --session claude` | Allow both signed-in clients for this viewer. Use either flag on its own to offer only that client. Each repair still requires explicit authorization. |
| R2–R3 | `proposal RUN_ID wholesale ATTEMPT_ID --json` | Retrieve the [authorized client task](../agents/repair.md#client-handoff). Add `--submit` and pipe the complete replacement file through standard input to propose a change. |
| R2–R3 | `proposal RUN_ID wholesale ATTEMPT_ID --mcp` | Internal stdio transport for [two session tools](../agents/mcp.md#repair-tools). Requires the agents extra and an already authorized Codex launch. |
| C6 | `repeat RUN_ID --candidate 9944233` | Start a linked attempt with the original flows and reader settings. Omit the candidate to repeat the original input. Changed worktree content requires a new plan. |
| C7 | `cancel RUN_ID` | Request cancellation. Inspect until the worker releases its slot. Repeated requests are safe. |
| C7 | `purge RUN_ID --confirm` | Remove a terminal result and retain its plan for [safe retries](state.md#safe-retries). |

Without a profile, supply `--reference`. The default candidate is `HEAD`. The store defaults to `examples/store`. The `--store` option selects a relative directory with the same [supported source layout](../../bisim/source.py). Use `--without-reader reference` or `--without-reader candidate` to test incomplete evidence.

The Flask target resolves the candidate in `examples/python-store`. Use `--target same-store` to compare both sides in the reference folder again. An explicit `--store` also selects that folder on both sides unless combined with `--target flask`. A repeat uses the original paths even if the profile changed. A migration check requires a new plan to rerun.

Capture, compare, and repeat accept `--defer` and `--request-id KEY`. Pick a non-sensitive key per intended request. An identical retry returns the registered ID. Changing the plan or parent with the same key is an error. A deferred request starts a separate local worker and returns a receipt.

## Output

**Terminal output** shows progress, the first confirmed difference, and the next action. Support a color-free mode. A wholesale checkout failure might read “Save · Expected USD 90 · Stored USD 100 · View evidence”.

**Machine output** reserves standard output for a versioned JSON result or an explicitly requested event stream. Write diagnostics to standard error. Omit decorative formatting. Include the contract version, run ID, effective revisions, operational state, verdict, coverage, reason, first difference, and authorized evidence references.

**Deferred mode** returns a receipt with the run ID for later queries. The receipt confirms registration only. A verdict becomes available after evaluation.

Use `--json` for a single object with `schema_version: 1`. Completed runs include `plan`, `state`, `stage`, `exit_code`, and `result`. Inspect `result.first_difference` for the checkpoint and values, `result.coverage` for omitted and unfinished flows, and `result.cases` for per-side gaps and normalized evidence. Before evaluation, the result can be null or absent. Errors use a sanitized `error` field. Human output is color-free and accepts `--no-color`.

## Synchronous comparison exit codes

| Code | Meaning |
| ---: | --- |
| 0 | Complete pass |
| 1 | Confirmed regression |
| 2 | Inconclusive result |
| 3 | Insufficient configuration or denied permission |
| 4 | Internal error |
| 5 | Cancellation |

Successful registration, capture pending review, and retrieval return 0 for the operation. Read the stored comparison's exit code and coverage before interpreting its outcome.

Keep [operational state and verdict](state.md) separate. For a subset of flows, report which checks fell outside the executed plan. The [CI gate](github.md) requires the full mandatory suite.
