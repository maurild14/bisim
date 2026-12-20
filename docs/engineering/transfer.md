# Rehearse the transfer of four loans

Copy 17 belongs to a different borrower in each branch. A faulty transfer keeps every loan but exchanges the borrowers. The first difference should show `north/17`, expected `S-08`, observed `S-32`. A second exercise loses the last event after the copy. Matching the original snapshot is insufficient to recover that write.

## Run without a provider

From a trusted copy with Python 3.10+ and SQLite 3.37+, run the following commands. No server, credentials or Git history are required for the basic demo.

```sh
python -m bisim transfer demo
python -m bisim transfer demo --interrupt before --recovery forward
python -m bisim transfer demo --mode data --recovery gap --json
```

The first two commands return 0 when they detect the error and verify the correction. The last returns 2 with `log_gap`. Only one of two required operations can be replayed. A data-only check excludes application behavior. An unavailable or lossy reverse path must stay on hold until a separately reviewed forward recovery succeeds.

To check a single proposal, keep the same plan options on both commands. A pass returns 0, a regression returns 1 and missing evidence returns 2. Invalid input returns 3. None of these commands approves or exports a change.

```sh
python -m bisim transfer plan --json
python -m bisim transfer recipe --case swap --json | python -m bisim transfer check --json
python -m bisim transfer recipe --json | python -m bisim transfer check --json
```

## Review a transfer

Use a trusted local Git directory. In a freshly extracted source kit run `git init` once. No commit, account or remote is needed. The kit includes a built viewer. In a full source clone, build it first with Node.js 24 using `npm ci --prefix viewer --ignore-scripts --no-fund --no-audit` and `npm run build --prefix viewer`.

1. Run `python -m bisim view`. Choose **Open project → Rehearse transfer**. Select a target, scope, interruption point and recovery method. Set the maximum write pause and recovery time in milliseconds. The synthetic owner permits zero lost operations.
2. Choose **Preview plan**. Check every object disposition, the approved conversions, exclusions and the exact author context. **Approve task** grants permission to read that context and submit one proposal. The operator fills the owner and reviewer roles locally. The author interface has neither authority.
3. Submit **Swap the branches**. Review the exact bundle and choose **Run rehearsal**. A wrong borrower stops modifying controls on that generation. Review the first key and remaining gaps.
4. Choose **Approve retry**. Submit **Preserve each branch**. Run again. Every change gets a fresh generation. Review the ordered chunk receipts, two source runs per case, both target controls and both recovery branches.
5. Choose **Accept rehearsal** and **Save transfer kit**. Each step independently reruns the exact proposal under the pinned plan. The JSON kit contains the plan, digest, bundle, reviewed evidence, operator checklist, limitations and a unified application patch for the combined mode. The approval digest is a local integrity check. It does not authenticate an external reviewer.
6. Pipe the downloaded JSON into `python -m bisim transfer replay --json` on another trusted copy of the same verifier. In PowerShell use `Get-Content -Raw bisim-transfer.json | python -m bisim transfer replay --json`. For PostgreSQL 17 explicitly add `--confirm`. The verifier regenerates the patch and repeats the checks with new timing and generation values. A successful replay remains unreviewed.
7. To inspect the patch, extract the JSON `patch` string as UTF-8 with LF. Apply it only to an empty disposable folder using `git -c core.autocrlf=false apply`. The two files are statements for the restricted adapter's named parameters. The kit grants no production permission.

## Give a task to an author

Under **Private CLI or MCP handoff**, copy the private command. Keep the token out of shared history and logs. Use the same installed verifier and private state directory. Replace TOKEN locally in these examples.

```sh
python -m bisim transfer read TOKEN --json
python -m bisim transfer recipe --json | python -m bisim transfer submit TOKEN --json
```

For edited plans, submit the returned `template` object with the reviewed base. Only the versioned library transform, fixed DDL, ordered backfill, recovery choice and bounded SQL grammar are supported. The verifier checks the entire bundle against the approved plan. Unknown fields, deletes, reader changes, hooks, external locations and additional SQL are refused. The author can choose a branch mapping or change the application statements. The held-out inputs stay out of the handoff. The public source reveals the fixture design.

For local MCP, install `python -m pip install ".[agents]"` and use `bisim transfer mcp TOKEN`. The only tools are `read_transfer` and `submit_transfer`. No model launches automatically. A resubmission of the same bytes returns the reserved receipt. Different content needs a fresh grant. The task stops on a repeated failed digest, after three attempts or after 900 seconds. Revocation prevents late results from being accepted. Reopen the viewer after interruption. A verification abandoned for three minutes requires another explicit run on fresh stores.

## What gets measured

- **Copy.** Fence a new SQLite source and restore its backup before loading anything. Check integrity, foreign keys and the full projection. Enforce constraints during the load and create the borrower index afterwards. Each parent, child and empty-history partition commits with its progress seal. The seal binds the source boundary, transform, proposal and generation. Disconnecting before commit rolls back the open chunk. Disconnecting after commit requires proof of the committed prefix before skipping it. A whole-process failure requires rebuilding the disposable generation.
- **Pause.** Measure the source fence through the generated-key probe, excluding server startup, application trials and recovery. A separately timed restore and both recovery branches must each fit the recovery limit. These measurements describe this small fixture only.
- **Reconciliation.** Read committed branches, every loan's business key, borrower, release count and ordered history through independent connections. A confirmed difference survives unrelated evidence gaps. After reconciliation compare two freshly restored references (R), a separately seeded target (T) and a clone of migrated data (M). Check history, new writes, retry, denied roles and the downstream branch totals query. Compare responses, committed state and availability after each action.
- **Recovery.** Before destination writes, verify the original and reopen it for a rolled-back write probe. After two committed returns, fence the writer and require the entire ordered ledger. Reverse replay targets a restored source copy. Forward recovery rebuilds from the migrated baseline plus those events. Compare every resulting fact against the fenced destination and the independently expected state. The gap control discards the final event. The unavailable control forbids either recovery path.
- **Limits.** Only the synthetic library and named local profiles are supported. No arbitrary databases, projects, code, remote endpoints, production routing or decommissioning. The restricted account, Docker engine and local verifier are trusted. An author with unrestricted access to that account could change the registry. Use a separate principal for untrusted authors. Task evidence expires on registry access after seven days and audit metadata after thirty days. Protect separately downloaded files.

## Disposable PostgreSQL

For SQLite to PostgreSQL 17, install the pinned readers extra and preload the exact image in a trusted local Linux Docker engine. The runner never pulls images. It opens two local psql pipes, with separate loader and observer roles, no published ports, no external network and no host directories. After a hard interruption, inspect only resources labeled `org.bisim.transfer=1` once all rehearsals have stopped.

```sh
python -m pip install ".[readers]"
docker pull postgres:17-alpine@sha256:742f40ea20b9ff2ff31db5458d127452988a2164df9e17441e191f3b72252193
python -m bisim transfer demo --target postgres --confirm
```

PostgreSQL 18 to 18 incremental replay is a separate experiment. Follow the instructions in `docs/engineering/transfer-incremental.md`. Both incremental controls retain a hold pending independent qualification.

## Reproduce the tests

Run `python -m unittest discover -s tests -p "test_transfer*.py"`. Set `BISIM_TRANSFER_E2E=1` for the PostgreSQL 17 direction, `BISIM_INCREMENTAL_E2E=1` for PostgreSQL 18 and `BISIM_TRANSFER_STUDY=1` for the internal SQLite mutation exercise. Use the required images and optional dependencies first.

X9 and X12 have synthetic checks for clean copies, interrupted writes, reconciliation and recovery. The X10 experiment forces a missing offset. It does not exercise natural log expiry.

The internal X11 exercise detected all 30 seeded defects, including all 25 marked critical. Ten mutations affected SQL, ten changed transferred rows and ten added effects only to the migrated database. A detection required the expected checkpoint, rule and location. All 100 clean controls passed across three interruption modes and two recovery methods. These are repetitions on one synthetic fixture. X11 requires an independently authorized adoption. Independent isolation, client and production qualification remain open.
