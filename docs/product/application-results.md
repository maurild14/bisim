# Bisim 0.8 phase records

[Phase 1](#phase-1) · [Phase 2](#phase-2) · [Phase 3](#phase-3)

## Phase 1

**Phase 1 engineering record · 18 December 2026.** This record covers [V01–V17](application-migration-prd.md#phase-1--trustworthy-comparison-and-automatic-intake) in a local laboratory with synthetic data. No provider was called and no model request was made. Automatic app authorship was disabled at that point. The [0.7 record](autonomous-results.md) keeps its original scope.

| Evidence level | Outcome |
| --- | --- |
| Implemented | Sealed challenges and witnesses, an observation journal with an outbox, one eligibility decision, authority checks before every effect, clean workload environments, reservation lifecycle, device revocation, scoped handoff, guided fixes, mined probes, discovered test commands, effective actions and custom cases, pinned multi-component intake, bounded service graphs, pilot journeys and coverage |
| Exercised in the lab | Unit and integration controls listed below, a real Docker cold start and port fault for V15, PostgreSQL relay controls for V08, Chromium viewer controls for V13 and the pilot journeys for V16 and V17 |
| Independently validated | None. No outside operator, gVisor host or hosted deployment |

### Phase 1 requirements

Each row names the positive control, the targeted failure and the disable path. `BISIM_AUTONOMOUS=0` stops new automatic Compare and Migrate work for every row and keeps inspection, guided mode and historical receipts.

| ID | Status | Controls and boundary |
| --- | --- | --- |
| V01 | Passed | [Sealed challenges](../../tests/test_phase1_evidence.py) persist the fresh seed, generator, runner and reference before installation. The candidate returns a wrong value only for the first seed. Restart replays that witness, and the unchanged bytes stay in `difference`. A fixed candidate passes the same challenge. A tampered or empty challenge set is refused. A receipt without its challenge digest needs fresh proof. |
| V02 | Passed | The [journal controls](../../tests/test_phase1_evidence.py) interrupt at the first divergence and at the last return. Eligible facts remain, and the late write is quarantined. Duplicate facts are deduplicated. A conflicting payload blocks release. A stale second worker never writes eligible evidence. |
| V03 | Passed | The [eligibility control](../../tests/test_phase1_evidence.py) edits and restores the ZIP, accepts another run and then replays a contradiction. Both receipts stay revoked. Download, CLI, MCP and CI read the same decision. |
| V04 | Passed | [Authority controls](../../tests/test_phase1_evidence.py) tighten isolation, withdraw a reviewed pin and withdraw a commit from the paired runner policy after capture. No worker call or agent start follows, and resume is refused. |
| V05 | Passed | [Canary controls](../../tests/test_canaries_v05.py) pass proxy, token, secret, Docker configuration and instruction canaries. Workload processes, role views, the [public report and another tenant](../../tests/test_phase1_evidence.py) never receive them. Provider sign-in variables still reach only their provider. No disable path weakens this. |
| V06 | Passed | [Dispatch controls](../../tests/test_phase1_evidence.py) allow two repairs and deny the third distinct repair. A lost acknowledgment leaves one `dispatched` attempt, and a duplicate delivery starts nothing. |
| V07 | Passed | A model catalog change before launch releases the reservation that was never dispatched. Resume then completes. A `dispatched` attempt cannot be released. |
| V08 | Passed | [Relay controls](../../tests/test_auto_relay.py) revoke an offline device and pair its replacement before expiry. The old device cannot poll, complete, re-enroll or return a reply. Run with `BISIM_TRANSFER_E2E=1` for PostgreSQL. Revoking all devices still works. |
| V09 | Passed | [Handoff controls](../../tests/test_handoff_v09_v10.py) let fresh CLI and MCP authors read and submit only their own task. Approval, unrelated reads, the wrong transport and expired grants fail. The client still reads the local state store with a task token. |
| V10 | Passed | Omitted and blank targets yield identical drafts. Reimport preserves nine checks in any order. An unstable reference blocks further authorship. Ambiguous feedback is refused. |
| V11 | Passed | [Probe controls](../../tests/test_library_v11_v12.py) catch the threshold at 12, the hyphen-only rewrite and identity. Correct controls pass with Unicode, bytes and options. Rows keep their provenance, and omissions are counted. |
| V12 | Passed | The published test command comes from the discovered root, nested or mixed tests. The worker runs that command, and an empty, skipped or failing suite is rejected. |
| V13 | Passed | [Interface controls](../../tests/test_phase1_evidence.py) run inspection and comparison without a provider and block unsupported targets before any start. Added cases create a revision that keeps failures and supersedes a receipt. [Browser controls](../../viewer/tests/auto.spec.mjs) cover the 500 ms public lookup, stale answers and the opt-out. |
| V14 | Passed | [Intake controls](../../tests/test_intake_v14.py) cover root, commit, subtree, monorepo, docs-only, large and moving inputs, LFS pointers and submodules, redirects and traversal. A patched process and socket layer prove that passive inspection never executes input code. |
| V15 | Passed | [Graph controls](../../tests/test_service_graph_v15.py) start nodes in order, then seed and reset twice. Two cold starts agree. Late readiness, missing dependency, incorrect port and unbootable are separate diagnoses. `BISIM_GRAPH_E2E=1` repeats the agreement and the port fault with Docker. The repository driver still starts single environments. |
| V16 | Passed | [Pilot journeys](../../tests/test_pilot_journeys.py) run an Express reference and a Flask candidate in `examples/bookmarks` from one synthetic history, with one Chromium context per actor, the JSON API, reloads, restarts and an independent SQLite reader. All ten journeys match on clean controls, including the reference against itself. Each seeded fault in the candidate fails for its intended rule. A missing reader prevents approval. Run with `BISIM_PILOT_E2E=1` after `npm ci` in the Express example and installing the `pilot` extra. |
| V17 | Passed | All 49 frozen obligations are exercised and matched. 83 inputs count as 57 stimuli because reads do not create new stimuli. A mutant counts as killed only when its intended rule fails first. A startup failure is uncertain. Without the pagination journey the J06 mutant survives, and full coverage is blocked. Each difference keeps its original witness and a minimized reproducer. The evidence journal reloads to the same verdict and never replaces an earlier difference. |

### Phase 1 limits

- gVisor was not available on the laboratory host. Docker controls used the default runtime with the same restricted flags.
- Live providers, billing reconciliation and hosted deployment were not exercised.
- The J05 fault is detected by the reader before the restart step runs. The restart itself is exercised only on clean runs.
- The pilot driver and example applications run from a checkout, not from an installed wheel.
- The V15 graph runtime is a controller library. The repository driver does not use it yet.

## Phase 2

**Phase 2 engineering record · 19 December 2026.** This record covers [M01–M10](application-migration-prd.md#phase-2--autonomous-authoring-through-cold-installation) with live Codex and Claude sessions on one Windows laboratory host. All data was synthetic.

**Exit decision: not fully met.** Both providers completed a live journey from the browser through repair and download, a job shared between providers was verified, and a second repository was verified without a hand-written recipe. The hosted journeys used the [real handler, viewer, relay and paired runner on loopback](../../tests/live_hosted.py) with an ephemeral PostgreSQL. No public deployment was exercised, so the hosted condition stays open. Keep automatic authorship a private, opt-in preview.

### Verified journeys

| Journey | Agents | Checks | Starts | Repairs | Reported usage | Artifact SHA-256 |
| --- | --- | --- | --- | --- | --- | --- |
| Hosted stand-in, bookmarks | Codex `gpt-6.3-astra`, low and medium for the author | 10 of 10 | 15 | 1 | 2.43M input and 26k output tokens, cost unknown | `bc77e2c4…` |
| Hosted stand-in, bookmarks | Claude `claude-sonnet-5-5`, low and high for the author | 10 of 10 | 17 | 2 | $2.60 client estimate | `fd3fbeb0…` |
| Local, Reference Manager | Codex writes, Claude reviews | 13 of 13 | 11 | 0 | 1.23M input and 17k output Codex tokens, $0.36 Claude estimate | `35db02cf…` |
| Local, bookmarks | Codex writes, Claude reviews | 10 of 10 | 17 | 2 | 1.91M input and 24k output Codex tokens, $0.63 Claude estimate | `40f596a2…` |
| Local, bookmarks | Claude, low and high for the author | 10 of 10 | 15 | 1 | $2.22 client estimate | `a89a6b06…` |
| Local, bookmarks | Codex, low and medium for the author | 10 of 10 | 17 | 2 | 3.17M input and 31k output tokens, cost unknown | `52afeff9…` |

The last job needed one manual resume. The others needed none. Claude ran on a subscription, so its figures are client estimates and not charges. Codex reports no cost. In both hosted journeys the page was reloaded after Start, one migration existed at the end, and the downloaded bytes matched the receipt. The viewer, local handler, CLI, MCP and CI returned the same receipt from the runner's store. CLI and MCP have no option to select a paired runner's store, so the [harness](../../tests/live_hosted.py) pointed them at it.

The first local Codex receipt is now `disputed`, because Bisim changed afterwards. Any controller change has that effect. These journeys therefore ran on successive Bisim revisions, not on one frozen release.

### Every live attempt

Thirty-three jobs used 274 recorded agent starts. Reported totals are 19.8M input and 244k output tokens for Codex and about $18 in Claude estimates. Interrupted sessions did not always report usage.

| Series | Jobs | Starts | Outcome of the jobs that were not delivered |
| --- | --- | --- | --- |
| Codex, local | 7 | 51 | Out-of-scope README, host memory exhaustion, refused cache files, misread seed format, unusable review probes. One delivery was revoked after cache files changed its tree |
| Claude, local | 17 | 115 | Eight submissions refused: four for password-like test literals, two by an overbroad filter and two for out-of-scope files. Three workers lost, two to low memory. One genuine difference at 9 of 10. One session failure with unconfirmed cause. One timeout. One cost-record error. One packaging error |
| Codex with Claude, local | 2 | 28 | Host memory exhaustion at 11 starts |
| Reference Manager | 3 | 26 | Stopped at no starts because two server files in one package counted as two products. Then 14 of 15 checks |
| Hosted stand-in | 4 | 54 | Codex stopped at 17 starts on a counter difference that its repair agent was never told about. Codex stopped at 5 starts when the model catalog changed |

Between attempts the maintainer corrected Bisim itself. These corrections count as development help, even where a job records no manual action. The success rate of one frozen release was not measured.

Three corrections followed directly from observed failures:

- **Crash pages.** The 14 of 15 result came from an original page that crashes and prints internal file paths. Such pages now return to the analyst as unusable checks. This rule was added after the failure was seen, and the next run used a new proposal.
- **Data differences.** Repairs now receive the location of the first difference, and its values when they derive from the public seed. Claude then repaired the same counter difference that had stopped Codex.
- **Model catalog.** A change now stops a job only when it affects an approved provider, model, effort, client version, connection or billing route. Before, any entry of any provider stopped it. The entry that changed in the stopped run was not recorded.

### Selection of the second repository

The rules were fixed before the search: a small public Express application with server-rendered HTML, SQLite, npm, one application per repository, a permissive license and no login. [Reference Manager](https://github.com/john-guerra/nodeExpressSqliteEJS_ReferenceManager/tree/22cf90b085b81241176c9f8c983b43e1f1d6691a) was chosen after four candidates failed the rules. Judgment settled a final tie. Its server code was read before use. Its third-party packages were not reviewed. Its committed database stayed out of every model request, and only table definitions were read.

### Phase 2 requirements

`BISIM_AUTONOMOUS=0` stops new automatic work for every row. Removing a provider's connection variable disables that provider alone.

| ID | Status | Controls and boundary |
| --- | --- | --- |
| M01 | Passed | [Dispatch controls](../../tests/test_auto_app.py) reach authorship from a buildable scaffold, keep existing files and leave the library profile unchanged. A mismatched profile pauses before spend. |
| M02 | Passed | [Patch controls](../../tests/test_auto_patch.py) allow scoped markup, style, service and schema edits. Hidden evidence, aliases, unapproved deletions and stale patches are denied. |
| M03 | Passed on loopback | Live journey with two efforts, one repair, download and recorded usage. Public hosting not exercised. |
| M04 | Passed on loopback | The same journey with Claude and two repairs. [Live and scripted controls](../../tests/test_auto_providers.py) deny unrelated tools and hand over files only. |
| M05 | Passed | Reviewers challenge green slices. Separate scripted trials repair a behavior fault, a migrated-data fault and a [startup crash](../../tests/test_app_proposal.py) without weakening earlier checks. |
| M06 | Passed in the simulator | [Effect controls](../../tests/test_effects_sim.py) duplicate, delay and reorder events and restart the app. One order, stock change and confirmation result. Seeded faults fail. The web application profile does not connect this simulator to migrated applications. |
| M07 | Passed | [Schema controls](../../tests/test_app_data.py) install on blank SQLite and PostgreSQL 17 storage and separate target, shared and infrastructure faults. |
| M08 | Passed | Four-way controls catch wrong-owner deletion with an identical response, bad values, duplicate writes and migrated-only faults. Recovery loses no accepted edit. |
| M09 | Partial | [Cold installation](../../tests/test_app_package.py) passes in a clean container without source, and wrappers, missing components and [memorized answers](../../tests/test_app_proposal.py) fail. It shares the laboratory host, so a separate machine remains untested. |
| M10 | Passed on loopback | Identical receipts in five interfaces, no duplicate job after reload and no routine help in the hosted runs. |

### Regression checks

After the last live run, two small changes followed: the effects simulator reads a refused request fully, and the original application moved to another folder inside its container. On that final code the full suite ran 867 tests with no failure and 96 opt-in skips. The opt-in suites for cold installation, the bookmarks export, PostgreSQL, the relay and the unfamiliar application also passed. The browser journeys and four-way data suites passed just before the folder change. The live journeys were not repeated on the final code.

One older discovery test fails intermittently, once in 60 repetitions and once in an earlier full run. It refuses a newly created file, probably because of clock resolution on Windows. The cause is unconfirmed and the code is outside Phase 2.

### Phase 2 limits

- One host, two applications and one profile. The bookmarks application is Bisim's own example. No outside operator took part.
- No gVisor. Desktop isolation needs a reviewed source pin. The bookmarks reference and all candidates run as ordinary runner processes until cold installation. The cold container has outside network access.
- Packages carry a local Ed25519 signature, not a Sigstore identity or independent provenance.
- For an unfamiliar application an agent proposes the checks and no person agrees them. Receipts say `checks_proposed_by_agent`. Receipts also list reviewer concerns such as `missing_test`, which do not block delivery.
- An unfamiliar original must start with `node`, use one SQLite file, install with npm and listen on every interface. Visual appearance and the HTML of direct requests are not compared.
- A killed worker can leave containers and networks labeled `org.bisim.reference=1`. Remove them by label after checking that no job is running.
- A verified scope covers the listed checks only. `project_verified` stays false.

## Phase 3

**Phase 3 engineering record · 20 December 2026.** This record covers [S01–S07](application-migration-prd.md#phase-3--distributed-operation-and-reversible-transition) on one Windows laboratory host with synthetic data. Agent roles were scripted, so no migration spent provider usage.

**Exit decision: not met.** The code exists and its laboratory controls pass. No independent person reviewed the tenant boundary or installed an unseen project, nothing was deployed publicly, and the release portfolio was not run. Keep the managed service and the cutover controller in the laboratory.

### Phase 3 requirements

| ID | Status | Controls and boundary |
| --- | --- | --- |
| S01 | Passed in the lab | [Real processes](../../tests/test_control_worker.py) for the service, coordinator and worker were killed after two settled starts. After restart and redelivery the job finished with three starts, three settled charges and one job. A second trial with the Temporal development server recovered a lost coordinator and lease, replayed the real history without effects and rejected an incompatible workflow. |
| S02 | Implemented, review open | [Two tenants](../../tests/test_control.py) cannot read, start or download across the boundary, also with the application filters removed. Expired grants and lost devices stop running work. Private sources get a token for one repository and never reach a model. The GitHub exchange ran against a local stand-in. Outbound network rules were not tested. |
| S03 | Partial | [Orders example](../engineering/services.md), original and rewrite: the worker is killed after its commit, the message returns, and one order, one stock change and one confirmation remain. An unrelated public project ran with no manual recipe, but failed one of eight journeys because of its own crash defect. It was not migrated. |
| S04 | Passed in the lab | [PostgreSQL 17 controls](../engineering/transfer-stream.md) cover a lost acknowledgement, stale offset, log gap, schema drift and generated keys. Writes open only after a fenced comparison. SQLite uses its backup interface and a final freeze. |
| S05 | Passed in the lab, split across runs | [Rehearsal](../engineering/cutover.md): an order created after the switch was recovered once, after a replay that was interrupted and repeated. Missing synchronization and missing authority each prevent every traffic change. See the runs below. |
| S06 | Passed in the lab | One saturated tenant does not block another. Alerts, cancellation, expiry and erasure have controls. The capacity trial below met its targets. |
| S07 | Open | `bisim control funnel` counts every accepted job and blocker. `BISIM_AUTONOMOUS=0` refuses new jobs and keeps receipts, downloads and guided mode. The independent operator and portfolio are missing. |

### Capacity trial

[The script](../../scripts/qualify_capacity.py) submitted 100 jobs for ten tenants, 80% of them from one, then a burst of 500. Twelve workers did a minimal inspection, so these figures measure the control plane and not a migration. At most twelve jobs ran at once. The other open jobs were queued.

| Measure, worst of six repetitions | Target | Result |
| --- | --- | --- |
| Receipt, p95 | Under 2 s | 0.34 s |
| Cached small inventory, p95 | Under 60 s | 2.7 s |
| Time to first execution, p95 | Under 2 min | 8.3 s |
| Burst accepted and finished | 500 | 500, no duplicates |

Three repetitions opened new database connections and three reused them. The tenant queue limit was raised from 100 to 600 for the burst. With the default, the excess is refused with 429.

### Cutover rehearsal

Three writers kept working while reads moved from the old service to the new one. No single run covered both the default thresholds and the recovery.

| Run | Read ramp | Switch and recovery |
| --- | --- | --- |
| Default thresholds, 600 s and 1,000 reads per step | Reached 100%, ready to switch | Not reached. The test ended on an unexpected pause |
| 60 s and 1,000 reads per step | Reached 100% | 1,042 acknowledged writes, none lost or duplicated. Recovery took 1.1 s at 1,235 rows |

The pause was correct. The host clock moved back 1.3 s during the first step, so the controller counted under 600 s and waited for more data. The test now accepts a pause. Two other attempts at the default thresholds were stopped before finishing: one because its observer of double write authority had died unnoticed, which now fails the test, and one by the host for low memory. To repeat it, set `BISIM_CUTOVER_FULL=1` and `BISIM_STREAM_E2E=1`.

### Review findings

A separate Claude session that had not written the code reviewed the control plane. It is not independent evidence. A Codex session declined the same request and reviewed nothing. The review traced ten defects and found no access across tenants. All ten were reproduced or confirmed in code and corrected, with [regression tests](../../tests/test_control.py):

- Resuming after the original time limit ended the job, and an action the worker could not perform removed a valid download.
- A detected profile or a new provider did not change the budget or the queue.
- A busy service could stop a worker, and replacing a checkpoint could lose both copies if the commit failed.
- An ordinary database owner could not provision tenants, and one retention error stopped the rest.
- Waiting jobs and abandoned working copies could stay forever, and spend alerts never cleared.

### Regression checks of Phase 3

The full suite ran one process per module: 1,061 tests, no failure and 218 skips. Most skips are opt-in suites. Of those, these also passed on the same code: the relay, service graph, pilot journeys, application data, repository transfer, PostgreSQL 18 replay, offline transfer, application authorship, proposals and cold installation. Live provider sessions and the browser viewer suites were not repeated.

### Phase 3 limits

- One host. The service, databases and workers shared its kernel, memory and clock. No gVisor, public network or TLS was exercised.
- No managed job ran with a live Codex or Claude session.
- The hosted viewer handler was tested over HTTP with the managed service, not in a browser.
- Separate services support PostgreSQL queues only, with one worker replica.
- Both cutover databases ran in one server with durable writes disabled. Database crashes, failover and large volumes are untested.
- Production cutover is refused even with both approvals.
