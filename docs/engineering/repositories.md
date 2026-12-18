# Compare and Migrate

In 0.7 the viewer opens [automatic jobs](autonomous.md). Choose **Guided mode** for the workspace operations described here.

Use this preview for authorized local rehearsals with synthetic data. Keep Bisim and its private state outside both input trees. [Check current evidence and open gates](../product/repository-results.md) before interpreting any verdict.

## Install from the trusted checkout

Use a full clone containing the changes based on `04f13f2`, Python 3.12, Git and Node 24. In a new virtual environment run these commands from the Bisim root.

```sh
npm ci --prefix viewer --ignore-scripts --no-fund --no-audit
npm run build --prefix viewer
python -m pip install ".[repo,agents,readers,shared]"
bisim repo --help
bisim repo view
```

The viewer opens on loopback with a private tab capability. Do not share its URL. Select **Compare** or **Migrate**. The folder picker returns a temporary handle. GitHub intake requires explicit fetch consent. CLI and viewer use the same workspace IDs. Open an existing workspace or run with `bisim repo view ID`. The historical checkout and examples remain accessible through `bisim view` from a trusted pilot clone.

## Quickstart 1 · Compare two public services

This PowerShell example runs outside the Bisim checkout after installation. It acquires the public revisions, inventories their components and proposes behavior. No provider, dependency installation or execution of either project is involved.

```powershell
$work = bisim repo open --mode compare --source https://github.com/postmanlabs/httpbin --source-ref d6828c353b94f8a8408b1963c6c568fb4709f3f7 --target https://github.com/mccutchen/go-httpbin --target-ref 8b1bc1433750404fefd2a419cda3720d3088701b --fetch --json | ConvertFrom-Json
bisim repo inspect $work.id --page 0
bisim repo discover $work.id
bisim repo profile $work.id --out service-profile.json
bisim repo doctor $work.id
bisim repo view $work.id
```

A missing worker gives exit 2. For local trees use `--source DIR --target OTHER_DIR`. Specify a full commit for a committed local snapshot or omit the ref to include local edits. Use `--source-component` and `--target-component` for subtrees. Inspect pages contain up to 100 files. Resume a page with `inspect ID --side source --cursor CURSOR` using the returned page cursor. A different manifest rejects the cursor. Missing archives, omitted keys, links, dependency pointers and scan limits require review. Open a new workspace after editing an original.

## Quickstart 2 · Plan a blank rewrite

```powershell
$work = bisim repo open --mode migrate --source https://github.com/sindresorhus/pretty-bytes-cli --source-ref d14fb2b09027d211975bba9111f3e182466f5f2c --language python --runtime 3.12 --fetch --json | ConvertFrom-Json
bisim repo discover $work.id
bisim repo plan $work.id
bisim repo view $work.id
```

The initial `draft_scope` suggests files using the [language registry](toolchains.md). For [generated checks](automation.md), use `open --auto` or `auto ID` on a fresh draft. Inspect the files, adjust dependency order and replace remaining hints with executable obligations. No suggestion grants access. Unknown components remain blocked. A retirement needs an entry in `retirement_reasons`, an inventory review and explicit approval of the resulting digest. This records a local review, without authenticating a second owner.

To repair an existing rewrite add `--target DIR`. A failed comparison can begin review with `bisim repo fix RUN --case CASE`. Choose the target contract with `--framework`, `--runtime`, `--platform`, `--store` and `--data retain|move|only`. For a runnable data-only exercise without the application worker, follow [the offline rehearsal](repo-transfer.md). A database verdict cannot establish application behavior.

## Capture and review

[Configure the isolated worker](repository-driver.md) before any application run. Its separately installed script and the operator-supplied image IDs need independent review. Prepare dependencies offline. Project hooks and commands are untrusted. Never put credentials in runner profiles. Check lock hashes against the input pin and supply only synthetic parameters. Absent or placeholder identities leave execution unavailable.

The following steps use the ID printed at open. Substitute the actual values for ID, HASH, RUN, CASE, RESULT_HASH and DELIVERY. Keep drafts, proposals and exports outside imported trees. Generate example profiles and scopes with [the qualification pack](../../scripts/qualification_pack.py) or author them against [the profile schema](../../bisim/schemas/runner-profile-v1.json) and [the scope schema](../../bisim/schemas/scope-v1.json). In a private copy, extract the chosen trial's profile and plan as separate JSON objects and complete the review.

```sh
bisim repo profile ID --import profile.json
bisim repo plan ID --import scope.json
bisim repo doctor ID
bisim repo capture ID --confirm
bisim repo plan ID
bisim repo approve ID --digest HASH --confirm
bisim repo run ID --confirm --json
bisim repo status ID
bisim repo show RUN
bisim repo replay RUN --case CASE --confirm
```

Select logical operation IDs and all their dependencies. Every selected case has an actor, entity, stable step identifiers and one binding per side. A step's capture map binds a local name to a response JSON pointer. Subsequent fields can interpolate the side-local value as `{name}`. Check each step with a rule at `before`, `response`, `event` or `commit`. For example, a rule can require integer 204 at `/status`. A write needs a separate initial observation and a committed reader rule. Declare a nonempty control for empty collections. Preserve array order, repetitions and scalar types. A reviewed projection requires a reason and a counterexample. Each rule needs control, counterexample and challenge cases. The owner must independently seal hidden inputs before approaching an author.

The three kinds need distinct source inputs. Renaming a case, changing an output selector or labeling the same request with another actor cannot create a challenge. HTTP rules can distinguish an absent body from JSON `null` with `/has_body`. The worker encodes decimals and large integers with the reserved keys `$decimal` and `$bigint`, preserving the literal. Object keys starting with `$` and non-ASCII keys become `$key:` followed by their UTF-8 bytes in hexadecimal. Use the encoded keys in pointers.

For a write such as `"changes":["tasks.DELETE"]`, name the physical target table and configure the same reader ID on both sides. Compare every projected row with strict rules at `before` on the first step and `commit` on the writing step. Include the previous step's committed rows for later declared changes. Use complete keys and include the owner and records that must stay unchanged. An explicit `"changes":[]` checks that the observed rows did not change. HTTP DELETE, PUT and PATCH require reader evidence. A POST without configured storage requires an explicit `"changes":[]` declaration that the operation is stateless. This declaration cannot establish the absence of side effects. Review external effects separately. SQLite snapshots establish the scoped change in rows. Only the [combined PostgreSQL checks](repo-transfer.md#combined-application-checks) also inspect target row events.

Run [the deletion control](../../tests/test_repo_effects.py) with `python -m unittest discover -s tests -p test_repo_effects.py -v`. Set `BISIM_REPO_SQLITE_E2E=1` to include two disposable HTTP services with the reviewed local `python:3.12-slim` image and a [configured worker](repository-driver.md). The candidate acknowledges deletion with HTTP 204 but leaves one task behind.

Discovery uses passive hints. Add an imported semantic recording with `discover ID --import recordings.json`. For example, this draft describes one browser action. It cannot supply verification evidence.

```json
{"schema":"recordings/v1","source":[{"actor":"operator","reset":"fresh","steps":[{"action":"click","role":"button","name":"Save"}]}],"target":[]}
```

Capture runs the source twice on distinct generations. Changed rules, observations, input pins, profiles and engine bytes invalidate dependent approvals. Run checks the source twice again and invokes the candidate. A reliable mismatch survives an unrelated gap. Review the first observed checkpoint and the full ledger. A single operation pass leaves other surfaces unverified. Select `replay RUN --case CASE --reduce --confirm` to authorize up to four extra trials for a shorter prefix. This keeps prerequisites and refuses a reduction if the failure changes. A replay cannot be accepted as a full run.

A capture binds the engine, driver release, observer, isolation and scope. If these change, `plan` cannot refresh an old capture. Review the environment and run `capture` again. Each finished case is checkpointed privately before the next case starts. After interruption or cancellation inspect the history for confirmed discrepancies and outstanding evidence. A deadline with a proven regression exits 1. A deadline with only incomplete evidence exits 2.

## Author a candidate

See the [signed-in rewrite walkthrough](rewrite-trials.md) for a one-turn Codex run with reviewed inputs. Use the [guided editor](guided.md) to create tasks and combine cycles. To check an existing service independently of any agent, open Compare and opt into [combined application checks](repo-transfer.md#combined-application-checks).

Add ordered tasks to the scope before approval. Declare exact writable paths, operations, preimage and file budgets, dependency edges and concise synthetic instructions. Supply explicit delete authority for a rename's old path. Review tasks that affect dependencies or startup as executable changes. The default client is local. A manual run returns a task. Set `BISIM_REPO_TASK` privately in the author's environment to the returned task ID. Do not pass it as a command argument. From an empty directory in that session run the following commands with a shell that supports stdin redirection.

```sh
bisim repo task read --json
bisim repo task submit --json < proposal.json
```

The [proposal](../../bisim/schemas/proposal-v1.json) names the supplied base and includes every change with its preimage. New files use null preimages. After submission the reviewer runs `bisim repo resume ID --confirm`. A repeat with identical failing bytes stops. Each task allows at most three submissions. A provisional tree remains private until reviewed.

For native sessions set the reviewed scope client to `codex` or `claude`, inspect exactly the context, filenames and budgets, and explicitly opt into sharing with `share_context` and a positive `max_starts`. Then run `bisim repo run ID --client codex --until review --confirm` or the corresponding Claude command. A sign-in check and empty author directory precede launch. Keep the client under supervision. Operator accounts, shell access, model settings and billing remain outside the verifier's control. Bisim has no cost telemetry or hard spend cap. Do not enable the provider under a mandatory monetary ceiling. Use `cancel ID` to revoke the task and stop the client separately. An ambiguous launch requires reconciliation. A lost worker may require manual [job cleanup](repository-driver.md#cleanup-and-conformance).

For MCP choose `mcp` in the approved scope. Start `bisim repo mcp` with the task environment for negotiated read and submit tools. A separate `bisim repo mcp RUN` exposes only the redacted report. These use the existing [local MCP protocol](../agents/mcp.md) and its frame limits. Use CLI stdin for larger proposals. The OS account is the trust boundary. Run only with trusted local operators.

A controller interruption caught during verification clears its lease and grant. Check job cleanup before importing the reviewed scope again. An abrupt process kill may leave an outstanding receipt. Inspect the job, cancel the workspace and create a fresh draft after reconciliation. Never assume that a missing response means a client did not start.

## Decide and export

```sh
bisim repo ci RUN --junit results.xml --json
bisim repo accept RUN --digest RESULT_HASH --confirm
bisim repo export RUN --out new-project
bisim repo verify DELIVERY --confirm
```

Review the actual diff, dependencies, notices, exclusions and lockfiles. Export creates a new directory. A changed delivery is refused. A fresh verifier job still needs a qualified worker and an approved target image independent of the source. For failed evidence use `export RUN --out report.json --report-only`. The reduced report and CI projection omit raw observations and private identifiers supplied by projects. Use `ci RUN --project` to reject a scoped pass. CI never launches an author.

Replays link to the parent decision and identify the case as a diagnostic. The reduced report hashes its label within the workspace. Even a matching case leaves coverage incomplete and exits 2 in CI. A replayed regression exits 1. Check `coverage.components`, `component_operations` and `retirement_reasons` on the private decision. Retirements stay visible, carry no migrated operations and prevent a full project claim. Stale decisions lose their project badge. A failed delivery verification withdraws acceptance and makes earlier passes stale. Run the full scope again and review a fresh result before exporting another copy.

All operations support structured output with `--json` except the browser launcher and the stdio server. Exit 0 indicates an administrative receipt or passing check. Exit 1 indicates regression, 2 insufficient evidence, 3 invalid configuration or authority, 4 an internal failure and 5 cancellation. An administrative receipt has no verdict.

State lives under the account's private Bisim directory in `repositories-v1`. Set an absolute `BISIM_STATE_HOME` outside the inputs if needed. New evidence expires on access after seven days and audit metadata after thirty. Downloaded files require independent handling. The [security policy](../security.md) applies to the original, copies, worker, authors and output.
