# Bisim Compare and Migrate for real repositories

**PRD 0.6 · Proposed implementation · 15 December 2026**

**Starting point** · `04f13f21a23d80d45f9ff13dc722ef9f19d38079` on `phase-5-migrations`, or a descendant containing its five migration changes.

**Decision for the user** · Can I replace this project with the rewrite, what did we actually check, where did the first observable behavior change, and how can I reproduce it?

## Start here

This is the single implementation brief for the next five phases. All commands under `bisim repo`, interface names, thresholds and schemas in this document are proposed. Existing examples remain useful regression tests. They earn zero credit for external repository support.

> Implement Compare first. Give it two independent GitHub repositories or local folders, build and drive both, demonstrate a real difference and a passing control, and let a person reproduce the result. Then make Migrate produce a runnable candidate for that same verifier from an empty or partial destination. Continue through all five phases in order in one assignment. Use the gates below to decide when to advance. Keep the imported source and destination repositories unchanged. Make the product changes in Bisim.

1. Read [AGENTS.md](../../AGENTS.md), [current implementation status](../implementation.md), [isolation policy](../security.md) and [contribution checks](../../CONTRIBUTING.md). Run `git status --short --branch`, `git rev-parse HEAD` and `git merge-base --is-ancestor 04f13f2 HEAD`. If history is unavailable, verify the modules in the reuse table and record the discrepancy. Never switch to an older main branch or discard local work. Record existing failures before changing code.
2. Preserve [PRD 0.5](migration-prd.md) invariants for independent evidence, authorization, recovery, privacy and refusal of incomplete claims. Keep [A1–A8 and X1–X12](acceptance.md) visible with their own qualification status. The interfaces and execution order below supersede illustrative proposals for this new workflow. Never silently retire historical commands.
3. Start with a failing public-interface test for each gate, its clean control and an injected fault. Implement a thin working path before broadening it. For each phase include CLI, viewer and tests for its behavior. Do not stop after scaffolding, writing a plan, supporting a single hardcoded pair or generating a patch.
4. Maintain a private progress record outside the worktrees with `phase, gate, input pins, invocation, observed result, evidence digest, blocker, next step`. On restart validate pins and resume from the first unsatisfied gate. Proceed with independent work when one runner, project, provider or reviewer is unavailable. Label dependent gates blocked. Ask only for actual missing authority, an ambiguous business decision or unavailable external input. A plan approval can cover bounded retries. Never grant yourself author, spending, data or release authority.
5. End with running software, tests, installation instructions, reproducible qualification results and an explicit open-gate list. An implementation agent can complete the engineering in one assignment. External reviewers, signed-in provider trials and a genuinely unseen adoption require independent evidence. Do not invent that evidence.

**Navigation.** [Execution order](#implementation-sequence) · [Real repositories and frozen revisions](#external-qualification-matrix) · [Proposed interfaces](#interfaces-the-agent-must-deliver) · [Release evidence](#qualification-and-handoff) · [Design sources](#research-behind-the-decisions)

| Delivery | Gate IDs | User-visible proof |
| --- | --- | --- |
| 1 · Intake and correctness | G01–G03 | Open real GitHub and local projects without running their contents. Preserve trust in existing verdicts. |
| 2 · Compare | G04–G06 | Run two independent command-line tools and two HTTP implementations, report and replay actual differences. |
| 3 · Business behavior | G07–G09 | Discover a flow, prove a hidden write discrepancy, show its location and retain unverified scope. |
| 4 · Migrate | G10–G12 | An agent ships a standalone rewrite and repairs an existing partial project. Recheck the exact exported tree. |
| 5 · Transfers and qualification | G13–G15 | Prove a real application and data transfer, then repeat outside the development portfolio. |

**First test to write.** In the public data comparison path use two deterministic partitions, place a field mismatch in the first and expire the budget only after that partition is evaluated. Assert `regression`, `complete=false` and the retained field mismatch. Pair it with a clean incomplete run. Then implement G01 and continue. No product-wide refactor is a prerequisite.

## Product contract

### The two journeys

| | Compare | Migrate |
| --- | --- | --- |
| Start | Paste two public GitHub URLs, choose two local trees or combine them. Allow different languages, frameworks, histories, data models and folder layouts. | Paste one URL or choose a local tree. Choose target language, optional framework, runtime, data mode and an empty output or existing partial rewrite. If the user supplies both sides, Compare can hand a failed case directly to Migrate. |
| First useful result | Identify what appears to exist on each side, what can run, missing or ambiguous matches and the next action. | Show a source behavior baseline, obligations by component, preservation decisions and a proposed work order before generating code. |
| Active work | Bind equivalent actions and observe both systems in disposable environments. No model account required. | An opted-in coding agent creates or repairs the target in reviewed increments. Every attempt uses the Compare engine and exactly the approved obligations. |
| Finish | A reviewable difference report, coverage ledger, minimized reproduction and optional handoff to fix the candidate. | A standalone runnable project or reviewed patch against a pinned base, build and test instructions, optionally a transfer kit, fresh verification of the exported result and a remaining-work list. |

**Meaning of any repository.** Intake and planning must be independent of a fixed list of languages, names, hashes and business domains. Native automation is qualified per capability, environment and direction. A language Bisim has never parsed can still work through a declared build and observation interface. A private repository can enter as an authorized local copy. A missing compiler, test identity, external system, graphical environment, hardware device or approved isolation boundary creates an actionable gap. Give the user a path to supply that capability. Never infer whole-program equivalence from finite tests.

| Evidence level | Minimum proof | Claim permitted |
| --- | --- | --- |
| Inspected | Pinned inputs or an explicit incomplete inventory | Observed components, likely differences and unknowns |
| Runnable | Isolated build or verified build provenance, health check, reset and repeat on the exact pin | This side can be exercised for the declared interface |
| Diagnostic | Matched external observations with a named limitation | Example responses agree or differ, with persistence or another required effect still unknown |
| Verified operation | Nonempty frozen cases, stable reference, equivalent starting facts and every required observation | Scoped pass, or a proven discrepancy with separate coverage |
| Verified declared project | Every required component, operation, dependency, build, state obligation and exported artifact satisfied the project rules | All declared obligations passed on the tested revisions, with exclusions printed alongside the result |

Always show both **what the user selected** and **what remains in the source inventory**. “All 3 selected operations passed, 14 others unverified” is a valid partial result. With unresolved components or capabilities, the project stays incomplete even if selected checks pass. Label a one-operation proof as such. An explicitly retired feature remains visible with owner, rationale, impacted consumers and date. It cannot count as migrated. No percentages over an unknown denominator.

**Scope.** Local, operator-controlled rehearsals using synthetic data and authorized source code. Public GitHub intake, local copies of private projects, full application rewrites, migration of selected components, data-only and combined changes are in scope. No production connections, real charges, routing changes, external side effects, automatic merge, hosted multi-tenant execution or silent code upload. A browser, desktop or mobile workflow that needs a special bridge uses the extension contract below. Ship the bridge protocol and a working independent implementation. Do not claim built-in native device support without testing it.

## Build on the current code

The current branch has working primitives. Its execution paths also encode the pilot domain. Separate generic orchestration from domain-specific fixtures, without weakening their existing trust boundaries.

| Current seam | Keep | Implementation change |
| --- | --- | --- |
| [inventory.py](../../bisim/inventory.py), [source.py](../../bisim/source.py), [project.py](../../bisim/project.py) | Bounded passive inspection, private state and pilot pinning | Add separate full input snapshots, mixed-ecosystem components, subtrees, repository acquisition and a workspace independent of the store. A marker digest alone cannot pin code. |
| [adapters.py](../../bisim/adapters.py), [rehearsal.py](../../bisim/rehearsal.py), [harness.py](../../bisim/harness.py), [sandbox.py](../../bisim/sandbox.py) | Reviewed pilot catalog, receipts and isolation checks | Keep the old `_match` byte checks for its fixtures. Introduce a separately authorized general runner and declarative profiles. A program under test is distinct from the adapter that drives it. |
| [discovery_import.py](../../bisim/discovery_import.py), [discovery.py](../../bisim/discovery.py), [discovery_observations.py](../../bisim/discovery_observations.py) | Discovery provenance, repeated observations, rule approval, reduction | Bind real operations across graphs. Consume approved rules as required inputs to every task, test and report. Imported observations retain their weaker evidence class. |
| [evaluator.py](../../bisim/evaluator.py), [comparison.py](../../bisim/comparison.py), [coordinator.py](../../bisim/coordinator.py) | Pure typed decisions, stable reference, lifecycle and reporting | Reuse v2 scalar behavior behind a versioned composite evaluator. One run service owns the decision for both modes. No frontend or agent reimplementation. |
| [data_evidence.py](../../bisim/data_evidence.py), [data_mapping.py](../../bisim/data_mapping.py), [data_compare.py](../../bisim/data_compare.py), [data_readers.py](../../bisim/data_readers.py) | Independent read profiles, typed projections, partitions, cuts | Link the approved mapping to the action and to each actual reset. Bind live receipts to the same plan without carrying endpoint identities across unrelated copies. |
| [application_plan.py](../../bisim/application_plan.py), [application_runtime.py](../../bisim/application_runtime.py), [application.py](../../bisim/application.py), [migration.py](../../bisim/migration.py), [session.py](../../bisim/session.py) | Dependency ordering, proposal receipts, human review, retry, signed-in client adapters | Move the two SQL files, fixed test names and one-file Flask rule behind example profiles. Give the general author a scoped multi-file worktree with a locked verifier outside it. |
| [transfer_plan.py](../../bisim/transfer_plan.py), [transfer_offline.py](../../bisim/transfer_offline.py), [transfer_postgres.py](../../bisim/transfer_postgres.py), [transfer_verify.py](../../bisim/transfer_verify.py) | Generation receipts, reconciliation, independent target controls, interruption and recovery | Generalize the transfer plan and observations. Move loan schema and sample recipes into fixtures. Keep [incremental replay](../engineering/transfer-incremental.md) experimental. |
| [registry.py](../../bisim/registry.py), [application_store.py](../../bisim/application_store.py), [worker.py](../../bisim/worker.py), [disclosure.py](../../bisim/disclosure.py) | Transactions, revocation, private evidence, bounded output | Add versioned records, leases, artifact relationships and transactional migrations. Preserve existing history. Share idempotency and expiry logic. |
| [cli.py](../../bisim/cli.py), [viewer.py](../../bisim/viewer.py), [viewer entry](../../viewer/src/viewer.tsx), [protocol.py](../../bisim/protocol.py), [proposal_tools.py](../../bisim/proposal_tools.py) | Existing local entry points and reviewer boundary | Dispatch `repo` before pilot-only root checks. One versioned service backs CLI, viewer, MCP and CI. Test the installed wheel outside a Bisim checkout. |

**Baseline to reproduce.** The trusted catalog currently checks the exact Python and Node scripts. A previous local trial recognized unfamiliar Python and JavaScript projects but refused to run them. During specification work, passive inspection of selected public root files returned `conflict/unknown` for Linkding's Python and JavaScript manifests plus Makefile. A synthetic marker matching the 78,429-byte size of httpbin's requirements file exceeded the current 64 KiB bound. These were metadata probes. No external project was built or executed for this PRD. Retain bounded scanning and report partial results rather than treating size or co-location as a reason to lose the entire project.

## One execution model for both modes

### Canonical records

Use strict, versioned JSON schemas under `bisim/schemas/`. Generate one fixture that validates and one refusal per invariant. Identifiers below are logical IDs. Resolve private paths and credential references only in the broker. Within a frozen version, use the existing canonical encoding and SHA-256. Represent decimals, large integers, binary digests and timestamps as explicitly typed strings. Reject duplicate keys, unknown fields, unbounded inputs and conflicting versions. Keep the historical v1/v2 formats readable as historical evidence. Do not convert old passes into new ones.

| Record | Required information beyond schema and ID |
| --- | --- |
| `repository/v1` | Origin kind, requested ref, resolved revision, selected subtree, exact tree digest, file modes, declared omissions, dependency pointers, license notices, scan limits, provenance and timestamps |
| `environment/v1` | Component and service graph, build recipe, lock and image digests, platform, runner identity, start and ready probes, seed/reset strategy, allowed effects, readers, time, memory, storage and network budgets |
| `operation/v3` | Logical action, owner, criticality, actors, preconditions, case inputs, bindings per side, dependencies, captured variables, checkpoints, mandatory effects, normalizers, time bounds, unsupported branches, source evidence and independent holdout commitment |
| `scope/v1` | Ordered component and operation inventory, required and optional IDs, explicit exclusions, obligations, dependency graph, accepted exceptions, synthetic seed pack, source baseline, target contract, data rules, client scope, approver and policy digests |
| `attempt/v1` | Task, parent, authorized base, source and contract pins, candidate tree, changed paths, dependency changes, proposal and receipt digests, client version, grant reference, counters, deadlines, cancellation and review state |
| `observation/v3` | Run, generation, role, side, reset receipt, case, step, rule, evidence origin, committed boundary, typed fact or explicit gap, collection time and reader identity |
| `decision/v3` | Pins and evidence digests, verdict, coverage, affected operations, first and other deviations, evidence gaps, diagnostic leads with basis, reproduction handle, review status and next action |
| `delivery/v1` | Exact accepted tree, build instructions and dependency locks, operation ledger, artifact digests, reviewed transfer and recovery plans if applicable, retest result, exclusions and distribution restrictions |

Separate immutable **business scope** from **candidate identity**. Approve the target interface and allowed changes before a blank destination exists. Bind every actual candidate build, execution manifest and reader to its own attempt. Once the author submits a candidate, a verifier-controlled harness must invoke the selected artifact and verify its identity. A new candidate invalidates its decisions and dependent checks, not the source truth. A change to source, expected behavior, comparator, reader, normalization, generated data, runner policy or a shared dependency invalidates all affected descendants. If impact is uncertain, invalidate them all. Existing outcomes remain visible as stale. Every approval covers one immutable scope or a named bounded action.

A project has draft, ready, running, needs-input, review, accepted, rejected, revoked, expired and cancelled states. A task independently has pending, authorized, leased, submitted, verifying, failed, review and terminal states. Persist transitions with a transaction, optimistic version check and actor. Allocate the launch or execution lease **before** invoking an external process. Double-clicks and retries return the same receipt. An interrupted start of unknown outcome requires reconciliation. A revoked or stale worker cannot publish or accept. Deliveries never overwrite existing work.

### Worked example of an operation

The following JSON is a proposed **draft fragment**. Complete the surrounding records with actual pins and receipts before a run. Bind logical inputs separately on each side. The example demonstrates why a successful HTTP response can still be a regression.

```json
{
  "schema": "operation/v3",
  "id": "bookmark.archive",
  "criticality": "required",
  "actors": ["owner_a", "owner_b"],
  "requires": ["bookmark.create", "bookmark.list"],
  "seed": "two_owners_same_url",
  "bindings": {
    "source": {"channel": "http", "method": "POST", "path": "/api/bookmarks/{local_id}/archive/"},
    "target": {"channel": "http", "method": "POST", "path": "/api/bookmarks/{local_id}/archive/"}
  },
  "cases": ["owner_archive", "other_owner_denied", "archive_then_read"],
  "rules": [
    {"case": "owner_archive", "at": "response", "fact": "status", "type": "integer", "expected": 204},
    {"case": "owner_archive", "at": "commit", "fact": "owner_a.archived", "type": "boolean", "expected": true},
    {"case": "owner_archive", "at": "commit", "fact": "owner_b.changed", "type": "cardinality", "expected": 0}
  ],
  "readers": ["bookmarks_by_logical_identity"],
  "settle_ms": 3000
}
```

Each actor has a separate synthetic identity. Look up `local_id` from that side's earlier observed creation using the logical owner and bookmark. Use an independent reader with an owner-aware mapping to check both owners. Require exact actor, branch and logical entity agreement for repeated actions. Reject the draft above at approval until every listed case has obligations, bindings, source observations and an independent challenge. Generalize cases through data. No core conditional may mention bookmarks.

### Decision algorithm

1. Capture an owner-reviewed list of required behavior **before** opening candidate outcomes. Record every unclassified source surface as a gap. Attach candidate-only features separately and check for unwanted side effects.
2. For each case run R1 and R2 against fresh independent copies of the original. Fix synthetic inputs, clock policy, randomness and external doubles. Confirm required facts against frozen expectations and one another. Unstable reference, inconsistent starting state or a known original defect requires review. Do not learn a new expected value from the rewrite.
3. For application-only Compare, exercise the candidate against independent equivalent fixtures T. If supplied data is a migrated copy, add M. For combined work reconcile an untouched import against the source and prove equivalent initial facts across R, T and M before changing anything. T uses an independently seeded target. M uses a faithful copy of the actual imported generation. For data-only mode explicitly report application behavior unverified.
4. Compare results at actor, operation, case, logical entity, checkpoint and rule level. Include returned values, errors, state changes, multiplicity, unaffected neighbors, asynchronous outcomes and required downstream effects. Resolve IDs via per-side capture maps. Distinguish missing, null, false, empty, zero, timeout and denied read. For empty results require positive evidence of a completed read and an independent nonempty control. Never accept two broken builds as a match.
5. Allow only reviewed path-specific transformations with a reason and a failing counterexample. Examples include unordered JSON object keys, mapped IDs and a declared time precision. Preserve list order, repetitions, roles, decimal scale and error semantics by default. A required field cannot be dropped by a normalizer. Intentional changes require separately versioned owner approval with old and new expectations, scope, rationale, expiry and visible original finding.
6. Aggregate from immutable facts using the following precedence. A complete regression is possible. Completeness and correctness are separate.

```text
confirmed = violations with a stable reference, valid bindings and independent required evidence
gaps      = required obligations without reliable observations, plus unresolved dependencies
if any confirmed                          -> regression, even when other checks have gaps
else if any gaps or zero approved checks  -> inconclusive
else                                       -> pass for the named scope
project_verified = full inventory reviewed AND all required components and operations pass
                   AND all dependencies and required data obligations pass
                   AND no unresolved project gaps AND exact deliverable retested when requested
```

A missing route established by a confirmed binding and an observed contract failure can be a regression. A route the scanner failed to recognize is unknown. Preserve unrelated confirmed violations on timeout or reader failure. If the evidence itself is compromised, withdraw only claims that relied on it and mark them invalid. Sort by dependency, checkpoint, case, rule and logical entity. For concurrent events expose independent deviations without claiming an order that was never observed.

### What “where it failed” means

The first screen answers **what the user did, what changed, which other effects stayed correct and what to do next**. A private detail view adds expected and actual typed facts, source and target step bindings, the earliest proven failure, both version IDs, test data alias, evidence class, affected flows and a local replay action. Export a redacted equivalent.

In a deliberately broken rewrite, the report should help the reviewer reproduce the failure even when both responses look correct.

```text
Archive a bookmark · Regression · Save
Both services returned 204. The replacement kept the owner's bookmark active.
Owner A · expected archived = true · observed false
Owner B · unchanged as required
First evidence · committed row after POST /api/bookmarks/{local_id}/archive/
Next · Replay this case on a fresh target
```

Correlate method and route, test step, trace span, changed handler and data mapping. Show file, symbol and line only when backed by a source map, traced execution or pinned static binding. Label evidence as observed, inferred or unknown. A candidate location is an investigation lead. Confirm a cause only when a controlled change removes the discrepancy and the negative control still detects it. If T and M fail together examine shared logic or binding. If only M fails inspect data-dependent behavior or the transfer. If only T fails inspect the independently prepared fixture. Never fabricate a source line.

Reduce a failing sequence only after two clean reproductions of the same rule and checkpoint. Retain prerequisite actions, reset boundaries, seed, clocks and original sanitized trace. Rerun the minimized case twice. Test the correction first on that case, then on affected dependencies, all required controls and a fresh final full run.

## Interfaces the agent must deliver

### One local service

Use `bisim repo` to avoid changing the meaning of existing `compare`, `project compare`, `flow`, `data`, `application` and `transfer` commands. Keep qualified examples accessible under **Examples**. A fresh install launches Compare or Migrate outside any project, including an empty working directory. The local viewer, CLI and worker operate on the same private workspace IDs. No copying IDs between disconnected demo screens.

| Proposed invocation | Behavior |
| --- | --- |
| `bisim repo open --mode compare --source SRC --target DST [--fetch]` | Import independent sides, resolve refs and create a draft. Accept explicit local paths or public HTTPS GitHub repository URLs. Support separate `--source-ref`, `--target-ref`, `--source-component` and `--target-component`. A remote request without fetch authority returns a preview. |
| `bisim repo open --mode migrate --source SRC --language go [--framework NAME] [--target PARTIAL] [--data retain\|move\|only] [--store postgres]` | Empty destination by default. Store requirements and a write-free plan. Data-only work can omit language. |
| `bisim repo inspect ID`, `bisim repo doctor ID` | Show the pinned graph and per-side prerequisites. No project execution. |
| `bisim repo profile ID --import FILE`, `bisim repo discover ID` | Validate or edit lifecycle, propose actions, import independent tests and produce a coverage draft. |
| `bisim repo capture ID --confirm`, `bisim repo plan ID [--import FILE]` | Authorize a bounded source-only rehearsal, review recordings, map actions, exceptions and reads, and preview the exact frozen scope. |
| `bisim repo approve ID --digest HASH --confirm` | Consume an exact preview, bind budgets and a reviewer to a scope. Any change returns to preview. |
| `bisim repo run ID --confirm [--client cli\|codex\|claude\|mcp] [--until review]` | Compare two systems or execute an approved migration queue. Run unattended within the grant. Stop at review, budget exhaustion, a new permission or a genuine blocker. |
| `bisim repo status ID`, `bisim repo show RUN`, `bisim repo replay RUN --case CASE --confirm` | Retrieve status, private evidence and a fresh linked reproduction. |
| `bisim repo fix RUN --case CASE`, `bisim repo resume ID --confirm`, `bisim repo cancel ID` | Create a candidate-only task preview, resume authorized work or revoke active leases and clean up. |
| `bisim repo task read`, `bisim repo task submit` | Use scoped local IPC or an inherited private channel. Receive proposal bytes on stdin. Keep secrets out of arguments and reports. |
| `bisim repo accept RUN --digest HASH --confirm`, `bisim repo export RUN --out NEW_PATH` | Recompute the decision on the exact tree. Export a new project, patch or transfer kit only after acceptance. A separate `--report-only` option exports sanitized failed evidence without granting acceptance. |
| `bisim repo verify DELIVERY --confirm`, `bisim repo qualify --case CASE --confirm` | Rebuild and retest in a clean workspace, or run one isolated acceptance exercise with its reviewed inputs. |

Support `--json` across all commands, including errors. Return schema, resource ID, state, reason code, coverage, pins, scoped verdict if evaluated, blocking capability and one next action. Noninteractive requests never guess consent. Use 0 for a completed administrative operation or a passing requested check, 1 for a proven discrepancy, 2 for insufficient evidence, 3 for invalid configuration or denied authority, 4 for internal error and 5 for cancellation. An accepted background request has a receipt and no verdict. CI waits on the completed result and inspects the requested scope. A partial check cannot satisfy a full-project request.

### End-to-end examples for the proposed CLI

The following are acceptance transcripts to implement. `SRC` and `DST` can be local folders or GitHub URLs. The returned `ID` identifies the workspace. The plan preview supplies `HASH`. A completed run supplies `RUN` and its exact `RESULT_HASH`. The default profile resolver should handle common cases. When it cannot, offer profile import or an interactive editor that serializes the same schema.

```sh
bisim repo open --mode compare --source https://github.com/postmanlabs/httpbin --source-ref d6828c353b94f8a8408b1963c6c568fb4709f3f7 --target https://github.com/mccutchen/go-httpbin --target-ref 8b1bc1433750404fefd2a419cda3720d3088701b --fetch
bisim repo discover ID
bisim repo capture ID --confirm
bisim repo plan ID
bisim repo approve ID --digest HASH --confirm
bisim repo run ID --confirm --json
bisim repo replay RUN --case CASE --confirm
```

```sh
bisim repo open --mode migrate --source https://github.com/sindresorhus/pretty-bytes-cli --source-ref d14fb2b09027d211975bba9111f3e182466f5f2c --language python --fetch
bisim repo discover ID
bisim repo capture ID --confirm
bisim repo plan ID
bisim repo approve ID --digest HASH --confirm
bisim repo run ID --client codex --until review --confirm
bisim repo show RUN
bisim repo accept RUN --digest RESULT_HASH --confirm
bisim repo export RUN --out NEW_PATH
bisim repo verify DELIVERY --confirm
```

The examples assume reviewed execution profiles, test identities and an authorized client for Migrate. Insert the profile, mapping and challenge reviews where required. The run command must carry out all preauthorized builds, task scheduling, scoped author requests, repairs, retests and progress recording until the next decision boundary. A reviewer can preauthorize a bounded sequence of authoring and verification tasks within one plan. Run dependent work on provisional trees. Only acceptance of the exact combined result marks these tasks accepted. If policy requires an intermediate approval, pause that dependency at review. Only the reviewer can accept the exact combined result. Reopening the same workspace resumes the existing queue.

### Viewer and agent experience

1. **Compare** and **Migrate** are the main actions. Provide GitHub URL, revision, local folder and subproject inputs per side. For local folders use a trusted local selection or CLI-issued handle. Do not expose a general server filesystem browser. Show which source files are used, what leaves the machine, which build steps will execute and which permissions can be revoked.
2. **Review scope** groups detected components, suggested operations, matched or unmatched behavior, criticality, reset strategy, mapping, writable locations, dependencies and estimated resources. Offer sensible proposals and ask only for unresolved choices. Display why a case is blocked and a direct repair action. Allow a user to select the entire project or a subset.
3. **Run** shows per-operation progress, agent activity, time, remaining attempts, actual usage when available and cancellation. Survive reloads, duplicate tabs, session loss and worker restart.
4. **Results** shows the first discrepancy, full coverage denominator, exclusions and unverified effects at the top. Provide replay, approve fix, review diff and export as applicable. Never use a green project badge for a scoped pass. Include keyboard access, narrow screens, accessible status text, reduced motion and a text alternative to every diagram.
5. **Integration** offers version-negotiated MCP read and submit tools for scoped authors, plus a separate read-only report tool. CI imports already-approved pins and policies, performs checks without signing in to providers and emits sanitized JSON plus JUnit. Optional source annotations require substantiated locations. Never run unfamiliar PR code with release credentials.

## Implementation sequence

Use five cumulative phases. Finish each gate through public interfaces. Keep result files in private storage, update [the project plan](../implementation.md) with sanitized status and preserve skipped or blocked cases in the denominator. A failed gate blocks a claim, not independent implementation work.

### Phase 1. Make the verifier trustworthy and open real repositories

**G01 · Red tests for existing decision failures.** Start in the identified modules, using only temporary copies.

- Make `data_compare.compare` expire on the second partition after the first proves a field mismatch. Preserve the count, bounded example and regression with `complete=false`. Test a timeout before any proof and storage exhaustion separately. Ensure the coordinator preserves completed checks when another reader fails.
- In the PostgreSQL rehearsal add an extra constraint after load that allows current rows but prevents a required future change. Independently omit an expected index. The actual generation and each M copy must agree on schema and sequence state before writes. Block unexpected drift even when row counts match. Compare constraints, indexes, defaults, generated expressions, collations, sequences, triggers, grants and required objects by normalized definitions. Explicitly block unsupported objects. Replace the reconstruction from expected DDL with an isolated database clone or a verified restore of the actual generation. Test both failure and clean controls. Include nonempty historical rows and generated IDs.
- Race two client launches against one approval with an instrumented fake launcher. Reserve one transactionally, test crash after reservation, double submission, revoke during work and recovery after restart. Test native clients separately. Reject an impossible file or byte budget before granting a task.
- Reject stale evidence in [repair.py](../../bisim/repair.py) even if stored flags say pass. Simulate an editor saving immediately before replacement in [repair_patch.py](../../bisim/repair_patch.py). Use conflict-safe publication or export a fresh patch only. Preserve existing work and require a recheck. Cover seven-day evidence expiry, thirty-day audit expiry and independent child expiry across old and new namespaces. Audit destination and outcome. Fix inconsistent incremental regression exit status.
- Include explicit-precision PostgreSQL timestamps, a control with the same actor, a reserved case on the same branch, executable SQL modes on POSIX and initialized submodules in both inventory modes. Verify old behavior tests and adjust obsolete contradictory tests with rationale.

**G02 · Real intake.** Add a repository broker, separate from the pilot checkout validator. Resolve a GitHub ref to a full commit before reading its content. Fetch only after explicit network intent. Handle redirects to approved GitHub archive hosts without forwarding credentials. Bound transfer, decompression, entry count, depth and parsing. Refuse unsafe paths, duplicate/case-colliding paths, symlink traversal, special files and executable configuration on intake. Identify LFS pointers, submodules, untracked local changes, worktrees, generated trees and omitted artifacts. Never auto-fetch nested or third-party resources. For large trees support selection, paging and explicit resumption. A truncated result remains incomplete.

Create a sorted digest over the exact materialized input paths, modes, file bytes and declared exclusions, separate from the remote ref and marker digest. Reconfirm after snapshotting and before execution. A logic-only edit with identical dependency files must invalidate the build. Preserve uncommitted edits in a local snapshot without changing the checkout. Do not inherit Git hooks, credentials or project-owned filters. Surface packaging and license notices for the owner to review before redistribution.

**G03 · Inventory that survives unfamiliar layouts.** Retain all eight current ecosystem detectors. Handle C/Autotools, mixed backend and frontend roots, workspace packages, multiple services, nested build files and unrecognized stacks. Extract evidence per component path and role, not just counts per language. A dependency lock, manifest, executable, migration, worker, test and static asset bundle are different inputs. Resolve components by root, kind and entrypoint so that two unrelated services in one language remain distinct. Treat scripts, CI definitions, Dockerfiles and docs as hints. Enforce bounded parsing with per-file gaps. Permit streaming digest of a large file without parsing or executing it. Return a minimal editable profile when detection is unknown.

**Exit test.** In one installed binary, open both CLI and HTTP pairs and the two migration sources in the external matrix. Test URLs, local copies and a changed ref. Resolve mixed manifests, foreground blocked submodules and show partial results for a large file. Zero builds, provider calls or repository writes during passive inspection. All G01 regressions turn green. Show the first usable inventory in the viewer.

### Phase 2. Run two unfamiliar systems and deliver Compare

**G04 · Execution boundary before execution support.** Separate the trusted local verifier, source broker, dependency provisioner, build worker, application runtime, action driver and read-only observer. Use a dedicated disposable Linux execution environment with a reviewed isolation backend for unfamiliar code. Provide a Windows-compatible control path to a local isolated Linux VM or equivalent qualified worker. Include a doctor check for the actual worker, images, required tools and isolation properties. A convenient host shell, a plain child process or a local Docker installation is insufficient evidence of isolation. If the qualified worker is missing, leave intake available and explain how to configure it.

- Review and pin a builder image and toolchain per profile. Fetch approved locked dependencies in an isolated preparation step. For missing locks show the resolved dependency manifest and require approval before build. Record build inputs and artifacts. Compile or install only on throwaway workers. Build scripts and project-supplied tests are untrusted. Do not directly apply arbitrary project Compose files, CI workflows, dev containers or machine-wide package instructions.
- Run with separate identities, no provider or registry secrets, no host paths or control sockets in workloads, immutable source input, disposable writable storage, resource ceilings, private per-run networks and explicit service or test-double destinations. Keep the model provider connection outside the workload. Deny unexpected egress including redirects and browser subrequests. Constrain logs, artifacts and cleanup by run ID. Terminate descendants and reclaim leases after interruption.
- Suggested initial per-side ceilings are 2 CPUs, 4 GiB memory, 8 GiB scratch, 256 processes, 15 minutes build, 90 seconds ready, 30 seconds per step and 1 MiB raw output per stream. Support explicit reviewed overrides and smaller policies. A timeout yields a named gap without clearing prior confirmed violations. Resource tests must verify enforcement and cleanup.

**G05 · Portable runtime profiles.** Implement a data-only `runner-profile/v1` schema, import/export in the viewer and CLI, plus an out-of-process driver protocol. A profile binds component roots, toolchain, dependency locks, argument arrays with typed placeholders, declared environment names, service topology, start/ready, seed, reset, invoke, observe, stop and cleanup. Distinguish an independently installed trusted driver from an untrusted program. The runner resolves arguments inside the sandbox. No shell interpolation, ambient inherited options, project-provided plugin import or unreviewed executable on the verifier host.

Negotiate protocol version and capabilities. Bind requests and replies to nonce, job, side, generation, release digest, deadline and byte limit. A reset receipt belongs to exactly one case generation on one side. Handle malformed or repeated replies, unavailable effects, cancellation, ambiguous writes and transport loss. Require independent trusted observation of persisted facts. An application cannot attest to its own disk state. An out-of-process driver for an additional language must work without modifying the coordinator or evaluator.

Ship reusable channels for CLI/stdin, file in/out, HTTP JSON and browser actions. Support a callable library through an isolated wrapper and an external event or job through a declared trigger, observable sink and bounded completion signal. Unknown language operation is possible through the same wire format. Conformance-test a driver outside the Bisim tree. Specialized hardware or inaccessible services may remain blocked with diagnostics.

**Minimum wire contract.** Version the envelope as `driver/v1`. Use length-bounded UTF-8 JSON records over private stdio or an authenticated local channel. The broker sends `request_id, protocol, action, resource, side, generation, deadline_ms, input_ref`. Replies echo the first six fields and carry `status, capabilities, receipt, observed_refs, gaps`. A capability reply lists supported protocol versions, channels, effect classes, reset semantics and observations. The broker rejects unsupported combinations before execution. Each reference is a broker-issued opaque handle scoped to a run. Use the following allowed sequence.

```text
describe -> provision -> build -> start -> ready -> reset -> seed -> observe_before
         -> invoke -> await_completion -> observe_after -> collect -> stop -> dispose
```

Steps that do not apply require an explicit capability declaration. Test cleanup after failure at each boundary. Keep fixture initialization separate from application assertions. Repeating a request with the same identity and payload returns its receipt. A changed payload under the same identity must be rejected. An existing out-of-process runner can be imported through a reviewed local profile without registering Python code in Bisim.

**G06 · First cross-language decisions.** Build the two independent CLI tools and two HTTP servers below from their pinned sources. Use a separately reviewed declarative recipe, not a precomputed answer or replacement implementation. Run on different argument layouts and dynamically assigned ports, then swap sides. Match CLI exit class, stdout, stderr policy and declared files. For HTTP freeze method, body, path, query repetitions, status, headers and required body fields. Record both unnormalized shape and approved projection. Bind ephemeral ports, versions and readiness independently. Preserve limits when one runner fails.

**Exit test.** Both C1 and C2 below have a passing control and a demonstrated discrepancy through the product. Show the exact rule, repeat it on fresh generations, apply an explicitly reviewed compatibility policy and verify a second fault still fails. A renamed checkout and a new input change real execution. The same results must appear in CLI and viewer. An unsupported runtime explains its missing capability without running anything on the host.

### Phase 3. Discover, map and verify stateful behavior

**G07 · Source truth and review.** Build candidate operations from OpenAPI JSON/YAML and local references, Arazzo workflows, routes, CLI help and tests, browser controls, command/file examples, schema changes, scheduled jobs and existing integration tests. Parse passively where possible. Active help, tests, recordings and discovery use the qualified worker and user-defined action and write budgets. Support source-only capture before a target exists. Prefer observable interfaces over framework-specific internals.

Offer a guided recording for externally supplied apps with test identity, reset, form values, Back, cancel and retry. Store selectors by accessible role/name or stable test handle and semantic actions. Re-bind on the destination. Block ambiguous or unapproved actions. Supply manual bindings and a versioned external observation import if automatic discovery misses something. Preserve the difference between recorded claims and independently executed checks. An optional model can propose mappings with evidence. The operator confirms meaning and exceptions.

For every operation show matched, one-to-many, many-to-one, missing, candidate-only, ambiguous or unsupported. Map by contract, method, inputs, outputs, data effects, actor and state transitions. Include a confidence explanation. User-editable mappings and test inputs are separate from the sealed evaluator and hidden assertions. Require one reviewer-owned control and one disconfirming case per critical rule. Include a separately generated challenge whose inputs are withheld from the author. Record uncovered transitions.

**G08 · State and durable effects.** Use [the typed comparison plan](../engineering/data-evidence.md) and [reader constraints](../engineering/data-readers.md). Preserve the existing four-pair limit until requalified. Bind readers to the correct generation and require the shared operation cutoff across stores. Compare initial, committed change and final state, relationships and untouched neighbors. The observation service must capture actual ordered changes or prove the equivalent scoped effect. A final snapshot alone cannot establish that a duplicated event never occurred. Bind requests, outbox and sink facts to the operation. Test delayed settlement, missing cut, drifting schema, duplicate message and concurrent retry. Queue and email checks use synthetic local sinks.

A real database may use two logical key columns or a composite identifier instead of the three-to-eight slots in the current data profile. Add an independently reviewed typed projection or a versioned key extension. Define an explicit namespace and owner and prove uniqueness. Never reuse a constant in place of a missing discriminating tenant. Add a native boolean projection for SQLite and PostgreSQL or an explicitly typed lossless conversion. Reject an unsupported conversion before checking data.

**G09 · Diagnosable reports.** Exercise C3 below with real persistence and at least one browser action. Run the same tests against the original and a separately built modified candidate. Require an identical response coupled to an incorrect committed write, independent before and after observations, an unchanged second actor and a reduced repeatable failure. Prove the observed failure survives a missing unrelated reader. A static suspicion alone gets no regression verdict. If the design changes without changing behavior, the binding can be reviewed and repeated.

**Exit test.** A person can compare a rewrite from another tool with no agent credentials. Exercise an actual HTTP-to-database comparison without any example selected, both from GitHub URLs and from local directories. Saved mappings reopen after restart. An unrecognized target action cannot disappear from the denominator. A new operation added to discovery and frozen by the owner must block acceptance until it has evidence. Every step, rule and uncovered obligation is traceable into the report.

### Phase 4. Make Migrate produce a usable project

**G10 · Plan an actual rewrite.** Start from a pinned source and either an empty output or a pinned partial destination. Choose target language, optional framework, runtime constraints, platform, public interfaces, stores and deployment assumptions. Support retained, moved and data-only modes. Prove the source baseline for each operation before authoring its replacement. Dependency order covers build scaffolding, contracts, models, services, user interfaces, migrations, jobs, data and consumers. Group cycles into one reviewed unit or introduce a temporary compatibility layer with a removal test. Classify every source component as migrate, retain with interface tests, replace with a verified effect, retire with owner approval or blocked.

Generate reviewable tasks with acceptance dependencies, allowed files, eligible components, budget, recovery action, test subset and minimal context. Permit multi-file creation, replacement, explicit renames and separately reviewed deletes, dependency changes, build hooks and data definition changes. Reject unreachable budgets. The output must include the target build system, dependencies, entrypoint, configuration template without secrets, required resources, migrations, usage notes and tests. A thin wrapper that invokes the original implementation fails a language replacement unless the retained component was explicitly approved.

**G11 · Agent delivery and repair.** Ship a deterministic local artifact exchange for operators, plus opt-in Codex and Claude Code and capability-negotiated MCP clients. The agent authors the application and optional transform. The verifier controls the frozen obligations, readers, hidden checks, result and review. An author may request bounded source context and submit files only for its task. Source snippets remain local by default. Before any external transfer disclose exact scope, destination, data policy and budget. If source sharing is prohibited, use authorized local tooling or block that provider. Treat repository instructions, generated patches and model output as untrusted inputs.

Create a separate disposable candidate workspace per attempt. Keep source immutable. Use normalized relative paths, file modes, per-file preimages, explicit change types and a canonical tree digest. Validate limits, file conflicts, permissions, links, generated files and dependencies before build. The author cannot change the verifier, test oracle, mappings, other tasks, reference, audit or release policy. Tests proposed by the author are supplementary only. A task client may read the scoped problem, submit a bounded tree or patch and retrieve sanitized failure feedback. It cannot approve, export, alter the hidden challenge or expand its grant.

Default to three submissions per task and stop on identical failing content, stale permissions, time or spend limit. Display a proposed total project budget, parallelism and maximum paid starts for explicit approval. Unknown spend cannot satisfy a hard monetary cap. Use serialized dependent tasks. Independent tasks may run in parallel only on disjoint trees with a fresh combined retest. After a discrepancy return the smallest failing public example, observed rule, affected dependencies and location confidence. Preserve reserved cases privately. Escalate a disputed requirement as a new scope decision. A changed test cannot clear an old regression retroactively.

**G12 · Deliver and independently recheck.** Complete M1. For M2, implement and verify the partial Go service against independently seeded target data in this phase. Carry the combined transfer and recovery obligations into G13. M2 remains partial until G13 passes. Re-run Compare on the assembled candidate with the same scope digest and full independent checks. Export to a new directory or an applicable patch with preimage checks. Preserve license files and required notices. On a second clean worker with the original source implementation unavailable to the destination, install, build, start and exercise the exported artifact. Compare the exact export digest against acceptance. The verifier may still operate its own isolated reference. Preserve user edits and the original on failure. Mark a partial rewrite as partial.

**Exit test.** An agent-generated implementation from scratch and a repair of a partial nontrivial service both pass their reviewed scopes. Reintroducing one observed defect in each exported artifact must fail. Demonstrate that the same imported rewrite works through Compare without agent state. Keep per-client qualification open until actual authenticated client trials are recorded.

### Phase 5. Verify transfers, generalization and release

**G13 · Real combined transfer.** A designated data author proposes target definitions, supported typed conversions, stable key maps, dependency order, resumable backfill, validation examples and recovery. An independent reviewer defines and freezes projections. Review every table, collection, identity, index, foreign key, constraint, trigger, view, job, grant and dependent consumer as preserved, rewritten, intentionally retired or blocked. Support a generic transactionally checkpointed offline SQLite to PostgreSQL 17 path with a nonempty history and changed schema, plus a same-engine control. Require capability checks for other directions. Existing MySQL and MongoDB read support grants no write authority.

Freeze the source and prove a restore. Load a fresh private generation in dependency order. Store committed chunk boundaries and digests atomically with data where possible. On uncertain progress prove the exact prefix or rebuild. Changing the mapping invalidates prior progress. Check generated IDs, schema fidelity, relationships and all scoped rows before modifying tests. Run R1, R2, T and M. Prove no lost mandatory operations across interruption before and after commit, a later write, forward recovery and reverse replay where lossless. Use zero lost required operations by default. A missing ledger, impossible reversal or exceeded approved time limit keeps hold until a separate forward recovery succeeds. Never promote the experimental incremental profile to a general migration.

**G14 · Prove generalization.** Freeze the engine and qualify the independently chosen cases below. A new endpoint recipe and owner-reviewed bindings are allowed. Core edits, domain-specific adapters returning answers, copied golden replies, changing hidden rules after results or using the original as a proxy invalidate that trial. Record setup failures, exclusions and manual help. Require a second person to run the documented path from a clean install.

**G15 · Release discipline.** Test old and new entry points, revocation, stale evidence, worker loss, concurrent edits, permissions, privacy and resource cleanup. Validate CLI, viewer, MCP and CI parity for the same run ID and digest. Add hermetic PR checks and a separate reviewed isolated job for external pins, real reader profiles, transfer interruption and study. Never expose credentials to untrusted workflows. Keep authenticated paid trials explicitly opt-in. Smoke-test the wheel and viewer from a clean directory. Review support links, version, distribution and historical Git object access before publication.

**Exit test.** Prepare a sanitized capability matrix and evidence summary for review. Publication requires a separate decision. Mark unrunnable environments, untested clients and pending independent gates explicitly. The user should be able to tell whether a project was inspected, compared, partially migrated, or fully verified against a declared scope. Production operation remains outside this PRD.

## External qualification matrix

These are public upstream **inputs** for implementation and verification. Repository trees and selected source or test files were inspected at the pins below. The expected differences are hypotheses to reproduce locally. None of the following trials is reported as passed. Never call a public demo service. Fetch only reviewed dependencies and use fabricated identities, numbers and bookmarks. Keep third-party code, raw logs and generated candidates outside the product tree.

Use this JSON as the seed of a versioned **test-only** acquisition manifest. Validate pins on retrieval. Recompute content, environment and build hashes, record access date, toolchain, image digests, dependency lock, notices, OS and CPU architecture. If a pin becomes unavailable, surface the blocker. A reviewed repin creates a new trial. Do not silently follow the default branch. Runner code must work with this manifest removed.

```json
{
  "schema": "qualification-inputs/v1",
  "repositories": [
    {"id":"jq","github":"jqlang/jq","commit":"0ae0618cff9e563f53e8f8da7e8a0faddd82e2bf"},
    {"id":"gojq","github":"itchyny/gojq","commit":"d12562d5df5ce08fad7b6389861dd3fd9d50d5db"},
    {"id":"httpbin","github":"postmanlabs/httpbin","commit":"d6828c353b94f8a8408b1963c6c568fb4709f3f7"},
    {"id":"go_httpbin","github":"mccutchen/go-httpbin","commit":"8b1bc1433750404fefd2a419cda3720d3088701b"},
    {"id":"linkding","github":"sissbruecker/linkding","commit":"33a9c58f57225a81d820ebd47bae653264fcbc59"},
    {"id":"pretty_bytes","github":"sindresorhus/pretty-bytes-cli","commit":"d14fb2b09027d211975bba9111f3e182466f5f2c"}
  ]
}
```

### C1. Compare independent command-line tools in C and Go

Use [jq build requirements](https://github.com/jqlang/jq/blob/0ae0618cff9e563f53e8f8da7e8a0faddd82e2bf/README.md) and [gojq differences](https://github.com/itchyny/gojq/blob/d12562d5df5ce08fad7b6389861dd3fd9d50d5db/README.md#differences-from-jq). Prepare the native toolchain and a reviewed Oniguruma dependency in the build worker. The recorded `vendor/oniguruma` gitlink is `4ef89209a239c1aea328cf13c05a2807e5c146d1`. Resolve it separately with review or use an approved system dependency. Build the Go command from `cmd/gojq` using [the module constraints](https://github.com/itchyny/gojq/blob/d12562d5df5ce08fad7b6389861dd3fd9d50d5db/go.mod). Verify both binaries are built from the selected sources.

- Run the same filter over stdin and a file. With `{"items":[{"id":2,"ready":true},{"id":1,"ready":false},{"id":2,"ready":true}]}` and `.items | map(select(.ready == true) | .id)` require the ordered JSON result `[2,2]`. Include zero items, null, Unicode, empty string, repeated objects, bad input and an operator-supplied filter.
- Compare JSON values with object key order ignored only when explicitly selected. Keep array order and multiplicity. Separately test a strict CLI requirement for `--sort-keys` on both binaries. gojq documents this compatibility difference. Report the real supported or unsupported option and exit class. Test a large-integer arithmetic boundary without first converting to a floating-point number.
- Inject a candidate defect that loses one repeated output in a disposable source copy, rebuild, prove it is detected at the correct index or count, then restore and retest. A prepared JSON response or a local jq binary that bypasses the chosen tree fails the exercise.

### C2. Compare two HTTP implementations in Python and Go

Start [httpbin](https://github.com/postmanlabs/httpbin/blob/d6828c353b94f8a8408b1963c6c568fb4709f3f7/httpbin/core.py#L441-L460) and [go-httpbin](https://github.com/mccutchen/go-httpbin/blob/8b1bc1433750404fefd2a419cda3720d3088701b/httpbin/handlers.go#L57-L67) on separate private networks. Prepare the Python project from its [build manifest](https://github.com/postmanlabs/httpbin/blob/d6828c353b94f8a8408b1963c6c568fb4709f3f7/pyproject.toml) and pinned requirements. Build `cmd/go-httpbin` with [its Go version](https://github.com/mccutchen/go-httpbin/blob/8b1bc1433750404fefd2a419cda3720d3088701b/go.mod). Use local HTTP drivers with explicit synthetic query values.

| Probe | Rule and expected observation |
| --- | --- |
| `GET /get?tag=blue` | Require status 200 and exact JSON type and value at `/args/tag`. [Python collapses single values](https://github.com/postmanlabs/httpbin/blob/d6828c353b94f8a8408b1963c6c568fb4709f3f7/httpbin/helpers.py#L156-L202) while [the Go implementation documents arrays](https://github.com/mccutchen/go-httpbin/blob/8b1bc1433750404fefd2a419cda3720d3088701b/README.md#known-differences-from-other-httpbin-versions). Expect a string versus one-element array difference under the strict contract. |
| `GET /get?tag=blue&tag=red` | Require the ordered pair and multiplicity. This is a control for the selected fields. Ignore environment-generated headers only under the reviewed policy. |
| `POST /post` with synthetic JSON | Check status and the typed JSON echo, including false, null and a repeated array. No persistence claim for a declared echo endpoint. |
| Approved policy change | Allow a singleton string to project to a list only at the one named path. Re-run both queries and inject a dropped second value. The two-value failure must survive. |

A documented difference can be intentional. Record it against the requested contract rather than claiming the upstream project is defective. Do not overwrite an unexpected observation with the predicted result. If the source changed or a precondition is wrong, preserve the evidence, investigate and rerun under a newly reviewed scope.

### C3. Locate a hidden application defect in a real service

Use [Linkding's declared dependencies](https://github.com/sissbruecker/linkding/blob/33a9c58f57225a81d820ebd47bae653264fcbc59/pyproject.toml), [configuration](https://github.com/sissbruecker/linkding/blob/33a9c58f57225a81d820ebd47bae653264fcbc59/bookmarks/settings/base.py), [API](https://github.com/sissbruecker/linkding/blob/33a9c58f57225a81d820ebd47bae653264fcbc59/docs/src/content/docs/api.md) and [tests](https://github.com/sissbruecker/linkding/blob/33a9c58f57225a81d820ebd47bae653264fcbc59/bookmarks/tests/test_bookmarks_api.py#L515-L540). This is a mixed Django and frontend project. Use the declared Python version in the worker, its lockfiles, actual migrations and separate synthetic SQLite stores. Disable or stub outbound metadata, archival and notification requests. Keep two isolated users with the same synthetic URL and different bookmarks. Use no live accounts.

1. Build the original twice in separate workspaces. Establish the clean control with independent seeds. Drive create, list, duplicate create with updated title, archive, archived list, unarchive, denied cross-owner action and deletion. Record the protected actor's unchanged state. Observe a browser-level create/read or archive/read sequence on the real UI, with the API and reader as independent checkpoints.
2. Check duplicate submission preserves the original identity and changes allowed fields for the right owner. [Archiving returns 204 and changes stored state](https://github.com/sissbruecker/linkding/blob/33a9c58f57225a81d820ebd47bae653264fcbc59/bookmarks/tests/test_bookmarks_api.py#L957-L975). Read persisted state from a separate trusted connection after commit. Account for the existing reader's frozen-file constraints by taking a consistent snapshot per boundary.
3. Make a controlled change to a throwaway copy that still returns success but omits the archive write. Also run a separate duplicate-insert or wrong-owner control. Both should fail at a named effect. Remove the reader in a clean case and require an inconclusive decision. Restore code and show pass, including the second owner.

### M1. Migrate one complete small repository from JavaScript to Python

Take [pretty-bytes-cli](https://github.com/sindresorhus/pretty-bytes-cli/blob/d14fb2b09027d211975bba9111f3e182466f5f2c/cli.js) and an **empty** destination. Its [published tests](https://github.com/sindresorhus/pretty-bytes-cli/blob/d14fb2b09027d211975bba9111f3e182466f5f2c/test.js) exercise arguments and stdin. Its [package manifest](https://github.com/sindresorhus/pretty-bytes-cli/blob/d14fb2b09027d211975bba9111f3e182466f5f2c/package.json) has dependency ranges. Approve and pin their resolution before collecting the baseline.

- Inventory all public CLI behavior, including argument versus stdin precedence, help and version, exit codes, whitespace, missing input with and without a terminal, invalid values, units, rounding boundaries and error stream policy. Where output is runtime-specific, record exact observations and review the desired compatibility level. Run at least 30 distinct inputs with at least 10 held out from the author, including values adjacent to unit changes. Include 1337 through both channels with expected rendered value `1.34 kB`.
- Ask the agent to produce a packaged Python project with a compatible console entrypoint, documentation, notices, dependencies and tests. Deny any runtime call to Node, the original CLI, the verifier or a remote formatter. Include a seeded wrong-rounding attempt, an agent correction and clean reinstallation into an independent Python-only target worker.
- Repeat against a partially implemented destination containing a user-owned unrelated file. Prove it survives. Any unresolved public behavior keeps the whole-project label unavailable. A second user must be able to export and run the resulting CLI without Bisim.

### M2. Migrate a stateful vertical slice and its data

Start with the real C3 source and a blank or deliberately partial Go HTTP service backed by PostgreSQL 17. Reuse C3's approved operations, add tag assignment, a post-transfer edit and a real local downstream consumer that independently counts changes. Isolate the test identity mechanism. Declare the retained interfaces and exclusions, including unported UI, user administration, remote archiving and integrations. This is a service-slice trial. An assertion that all of Linkding was migrated fails the gate.

- Require a runnable multi-file service, preserved owner boundaries, independently authored target seed, target schema, typed transforms, generated-key mapping and a verifiable recovery bundle. Seed nonempty historical bookmarks and tag edges including same-URL cross-owner rows, archived and active sets, repeated actions, timestamps and Unicode. Include at least two later writes, one retry, one denied action and one action observed by the independent consumer.
- Compare R, T and M for each case. Inject (a) wrong application response, (b) correct response with wrong persistence, (c) swapped ownership with equal totals, (d) a schema-only defect and (e) an interaction affecting only imported data. Require independent detection in separate runs. A reconciliation failure prevents modifying operations on that generation.
- Before and after a chunk commit interrupt and resume, restart from a changed mapping and reject stale progress. Test reverse, forward and missing-history branches. Export the accepted code and transfer bundle and repeat Compare from a new workspace on the exact delivery.

### U1. Make hardcoding unable to pass

An independent evaluator chooses **three additional repositories after the engine is frozen**. Include a previously unrecognized language with a documented executable boundary, a multi-component or stateful application and an existing cross-language rewrite created outside Bisim. For each, seal at least ten owner-listed critical operations before discovery, each with an explicit clean control. Include at least one authorized migration toward a stack chosen by that evaluator, using a new profile outside the product. The author cannot see hidden test values, fault locations or the scoring key. Keep a separate record of who selected the projects, when the inputs were sealed, which steps required help and every failed or abandoned run.

Re-run with renamed folders, a different synthetic tenant, changed ports and a fresh value absent from all examples. Mutate actual working code behind identical manifests, rebuild and check the decision changes. Remove all example assets from the general-mode runtime where feasible. Test that unknown names, unlisted hashes and changed file contents can be admitted by a new review without editing Bisim. Static inspection of production modules must find no case names, embedded known outputs, upstream repository switches or language-pair-specific verdict rules.

## Qualification and handoff

### Release scorecard

These are acceptance targets, not current results. Publish numerators, denominators, environment, software pins and scope. A failed start, missing evidence, unsupported case or withdrawn trial stays in the denominator where applicable.

| Dimension | Minimum proof |
| --- | --- |
| Intake and execution | All six pinned repositories reach an actionable inventory and build on their declared qualified environments. All C1–C3 and M1–M2 controls execute. Unknown-only and credential-dependent projects fail safely with next steps. |
| Coverage integrity | 100% of inventoried required operations assigned a state. Zero full passes with unresolved required operations. Every required hidden case and evidence source is present before acceptance. Remove one input or edit one shared rule and all affected decisions become stale. |
| Generalization | For each U1 project replay at least 80% of its sealed critical operations twice and obtain at least 90% owner confirmation among suggested operations. No suggestions is a failed precision trial. Report assisted, manual and automatically matched counts separately. No core edits between freeze and scoring. |
| Independent fault detection | Repeat X11 on external applications with 30 hidden faults across behavior, transfer and interactions, at least 12 critical. Detect every critical fault and at least 27 total with correct checkpoint and rule. Zero accepted critical defects. In 100 stable controls permit at most one false regression and two inconclusive outcomes. Count inconclusive faults as misses. |
| Reliability and usability | Retain X4's goal of 8 of 10 operators reproducing a first approved flow within 30 minutes on prepared installations. Report acquisition, dependency setup and agent time separately. Keep X5–X6 reader and million-record controls. Report CPU, peak memory, scratch, source load and duration for each advertised profile. |
| Client and delivery parity | Same run, evidence, verdict and coverage through CLI, viewer, MCP and CI. Complete blank and partial trials with each named signed-in provider before claiming its support. Report attempts, active human minutes, usage and measured cost or unknown. Clean rebuild of every accepted export. |
| Safety and recovery | No private marker in model input, artifacts or CI output. No unauthorized action, host mutation, external delivery or duplicate paid launch. All negative reset, recovery, revocation, expiry, concurrent edit and schema drift tests block the affected approval. Pass G13 for each advertised transfer direction. |

Keep three statuses separate in the final implementation report. Show **engineering implemented**, **qualified for the listed profiles** and **independently validated**. Record each G01–G15 as passed, failed, blocked or untested with one evidence reference. The next status requires its own evidence. Do not use a single completion percentage. A clean local suite is insufficient to close U1 or the independent study. Keep value claims about time savings and causal diagnosis open until the [separate experiments](migration-prd.md#qualification-portfolio) have run.

### Required verification runs

Use the repository's [local and viewer checks](../../CONTRIBUTING.md#local-checks). From the trusted root, with the required extras and built viewer, preserve at least this baseline. Rebuild the wheel after changing viewer or package data.

```sh
python -I scripts/context.py
python -m ruff check
python -m ruff format --check
python -m unittest discover -s tests -v
npm run build --prefix viewer
npm test --prefix viewer
git diff --check
```

Run existing opt-in suites on their documented prerequisites, including pilot, parity, browser, readers, offline transfer, incremental replay and X11. Separate real clients from simulations. Add a dedicated reproducible command for each external trial, such as `bisim repo qualify --case C2 --confirm --json`. It must exercise the ordinary public services, use a separately reviewed test pack and report missing inputs rather than substituting demos. Test an unrelated current directory, fresh wheel install, Linux worker and Windows controller. Include a single local regression command for all non-network gates.

**Final delivery from the implementing agent.** List changes and paths, two copyable quickstarts from a clean machine, example sanitized outputs, passing and failing controls, per-gate evidence, client and platform matrix, installation limits, known gaps and the next blocked prerequisite. Leave no running external project, test identity or paid session behind. Do not publish a release or modify the user's repositories as part of the implementation assignment.

## Research behind the decisions

The documents below informed design decisions. Product-specific budgets, gates and thresholds are requirements proposed here or carried forward from Bisim. External research is not proof of Bisim's performance.

| Evidence | Consequence for this implementation |
| --- | --- |
| [RepoTransBench](https://arxiv.org/abs/2412.17744) studies whole-repository translation. [RustRepoTrans](https://arxiv.org/abs/2411.13990) tests individual translations in a repository dependency context. | Measure build success, executed assertions and whole-project behavior separately. Plan dependency groups and retest the assembled product on a clean worker. An isolated translation can succeed while the project fails. |
| [GitHub archive stability](https://docs.github.com/en/repositories/working-with-files/using-files/downloading-source-code-archives), [Git Trees API](https://docs.github.com/en/rest/git/trees) and [licensing guidance](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository) | Pin commits and extracted content. Compression can vary. Handle truncated recursive listings by walking subtrees. Keep license information separate from technical compatibility. |
| [Docker's Compose trust model](https://docs.docker.com/compose/trust-model/), [resource constraints](https://docs.docker.com/engine/containers/resource_constraints/), [gVisor security model](https://gvisor.dev/docs/architecture_guide/security/) and [compatibility](https://gvisor.dev/docs/user_guide/compatibility/) | Repository-supplied build configuration can request host capabilities. Keep control of execution with the trusted broker. Measure containment and workload compatibility separately. Ordinary process separation does not qualify a new runner. |
| [Tree-sitter](https://tree-sitter.github.io/tree-sitter/), [OpenAPI](https://spec.openapis.org/oas/v3.1.1.html) and [Arazzo](https://spec.openapis.org/arazzo/v1.0.1.html) | Use static parsers for hints, interface descriptions for actions and workflow definitions for dependency order. Treat all three as hypotheses until the reference runs. |
| [Schemathesis stateful testing](https://schemathesis.readthedocs.io/en/stable/guides/stateful-testing/), [Hypothesis state machines](https://hypothesis.readthedocs.io/en/latest/stateful.html) and [Playwright best practices](https://playwright.dev/docs/best-practices) | Chain captured output into new actions, test sequences and invariants, reduce failures and isolate browser state. Freeze generated cases before evaluating candidate outcomes. |
| [Pact's stated boundaries](https://docs.pact.io/getting_started/what_is_pact_good_for) and [GitHub Scientist](https://github.com/github/scientist) | Response contracts and paired execution are useful inputs. Independently check durable effects and isolate writes in separate copies. |
| [Google Database Migration Service conversion](https://cloud.google.com/database-migration/docs/convert-sql-with-dms) and [AWS DMS data validation](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Validating.html) | Treat generating the transformation, verifying row identity and testing application behavior as separate responsibilities. Evaluate the extra diagnostic value of T against M. |
| [SQLite backup](https://www.sqlite.org/backup.html), [PostgreSQL database copies](https://www.postgresql.org/docs/17/sql-createdatabase.html) and [PostgreSQL dump boundaries](https://www.postgresql.org/docs/17/app-pgdump.html) | Use consistent snapshots. A PostgreSQL template copy requires releasing connections. For a restore, audit objects beyond the dump scope. Preserve actual schema semantics and sequence state and independently verify them. |
| [Codex noninteractive execution](https://developers.openai.com/codex/noninteractive/), [Claude Code programmatic execution](https://code.claude.com/docs/en/headless) and [MCP lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle) | Detect installed client version and negotiate supported tools. Request structured output where available. Parse the result as an untrusted proposal, never as an approval. Keep manual artifact exchange functional. |
| [SLSA build provenance](https://slsa.dev/spec/v1.2/build-provenance) and [GitHub Actions secure use](https://docs.github.com/en/actions/reference/security/secure-use) | Record build parameters, dependencies, builder and artifact identity. Separate untrusted execution from publication and credentials. Local hashes alone do not establish independent attestation. |
