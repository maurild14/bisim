# Rehearse one migration

A library receives the same return twice. The source counts distinct loans and the target applies loan events. Each must make one copy available. The command profile checks the returned count only. The HTTP and browser profiles also require independently observed persistence.

## Start locally

Use a trusted clone and the [installation steps](../../README.md#open-the-viewer). Run from a trusted directory outside any unfamiliar project. Python 3.11+ includes TOML support. On Python 3.10 install the agents extra for TOML. The command example uses Node.js 24. No Docker, API keys or model account are needed for the command, file or HTTP examples.

```sh
bisim project inspect --source . --save --json
bisim project adapter install python --confirm
bisim project adapter install node --confirm
bisim project compare
bisim project compare --confirm
bisim project compare --case changed --confirm --view
```

The first command reads bounded metadata and stores a private [component graph](inventory.md). The next two pin the [trusted programs and runtimes](adapter-protocol.md) in local state. Review the proposed plan without `--confirm`. Each confirmed run creates two fresh reference observations followed by a new target observation. The last command opens a read-only result. Stop the server with Ctrl+C.

| Command after `bisim project compare` | Expected result | Exit |
| --- | --- | --- |
| `--confirm` | One available copy on all three runs | 0 |
| `--case changed --confirm` | Expected one copy, observed two | 1 |
| `--case missing --confirm` | No target observation | 2 |
| `--case reset-failed --confirm` | Reset failed, no verdict | 3 |
| `--channel http --confirm` | Matching responses, missing storage reader | 2 |
| `--channel file --confirm` | CSV and JSON availability calculations agree | 0 |
| `--channel image --confirm` | Two calculation strategies agree inside the pilot image | 0 |
| `--channel browser --confirm` | Matching rendered values, missing storage reader | 2 |

The [harness guide](harness.md) describes the two Docker cases and the optional isolated HTTP write. A real endpoint description is always inert. The trusted example opens its own disposable loopback URLs. Changing the channel changes the operation scope. A command pass grants no credit toward HTTP persistence.

## Compare two independent directories

The following POSIX shell example uses fresh repositories in a temporary directory. Run from the trusted clone after granting both adapters. Use the installed CLI. The comparison checks that both programs exactly match their catalog digests and invokes fresh copies of the reviewed bytes. A changed script blocks execution. Other files are never run. The changed-result exercise uses a built-in fault switch.

```sh
demo=$(mktemp -d)
git init -q "$demo/source"
git init -q "$demo/target"
cp bisim/adapters_data/returns.py "$demo/source/"
cp bisim/adapters_data/returns.cjs "$demo/target/"
printf 'setup(name="library")\n' > "$demo/source/setup.py"
printf '{"main":"returns.cjs"}\n' > "$demo/target/package.json"
bisim project inspect --source "$demo/source" --target "$demo/target" --view
bisim project compare --source "$demo/source" --target "$demo/target" --confirm --json
```

For interactive exploration use **Open project → Inspect project** in the trusted pilot viewer. Expand a component or its proposed lifecycle, then select an independent example. The viewer has no adapter installation or HTTP write action. For other folders, use `project inspect --view` from outside the inspected tree. That session can read only its one record. Keep the private session URL local.

## Records and trust

Use `--json` for a v2 record. Save a descriptor with `--save`. Confirmed comparisons retain completed runs automatically. Reopen either with `bisim project show RECORD_ID --view`. Use `--json` instead of `--view` for machine output. The CLI returns the original verdict code when reopening a run. Use the existing pilot commands for v1 history.

The state namespace is `migration-v2` under the [private state home](../security.md#phase-1-boundary). Keep it on a local account-protected volume outside both projects. Records contain normalized metadata, stable fingerprints and synthetic observations. IDs can link records across sessions. Keep them private. Records remain until manually removed. Repeated descriptor saves reuse identical bytes. Each run carries a fresh attempt identifier. Revocation stops new invocations and leaves local evidence intact.

```sh
bisim project adapter revoke python --confirm
bisim project adapter revoke node --confirm
```

The installed schema in `bisim/schemas/operation.json` covers the bounded operation and observations. The [pure evaluator](../../bisim/evaluator.py) checks exact values, explicit cardinalities, uniqueness, rule order and mandatory observations. Missing evidence is distinct from zero. Decimal strings retain scale. The canonical record format uses the RFC 8785 subset of ASCII field names, exact safe integers, UTF-8 strings, booleans, null, arrays and objects. Duplicate keys and noncanonical saved bytes fail closed. Loading a run checks its content digest, current engine fingerprint and frozen scope and recomputes the decision. A changed v2 engine requires a fresh rehearsal. Local hashes do not authenticate a malicious process with access to the same account.

## Qualification

The [X2 test](../../tests/test_rehearsal.py) uses two synthetic Git repositories and the public CLI. It covers control, duplicate release, missing result, reset failure, revocation, changed bytes, missing required persistence and tampered records. The [adapter suite](../../tests/test_adapters.py) tests each implementation separately. The [browser suite](../../viewer/tests/rehearsal.spec.mjs) checks viewer outcomes and narrow layouts. Run the [local checks](../../CONTRIBUTING.md#local-checks) and [Docker fixtures](harness.md#check-the-boundary).

The [pilot profile](../../bisim/checkout.py) retains its original store allowlist, run history, CLI and MCP behavior. V2 is local and synchronous. There is no v2 MCP execution grant, arbitrary adapter installation, external URL replay or production approval. General execution requires independent isolation review and qualification on independently selected applications.
