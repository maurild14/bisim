# Verified application and data migrations

**PRD 0.5 · Proposed · December 14, 2026** · Five delivery phases for this initiative. Existing [pilot commitments](../implementation.md) and their open checks remain in force. All new commands, targets, experiments and acceptance thresholds below are proposals.

**Decision for the user.** Can I replace this operation and its data on this revision, which difference would stop me, and what evidence is missing? Bisim should answer that question even when two teams use different languages, storage models and agents.

[Product boundary](#product-boundary) · [Worked example](#worked-example) · [Architecture](#architecture) · [Delivery plan](#delivery-plan) · [Evaluation](#evaluation) · [Release tests](acceptance.md#migration-release-tests)

## Product boundary

A developer opens a repository or a running application. A process owner selects the operations that must survive. A data owner defines identity and acceptable transformations. A coding agent implements the change. Bisim independently checks the data and the application, gives the author a minimal failing example, and asks a reviewer to decide on the exact version tested. One person may fill several roles in a local rehearsal. The author cannot grant approval.

| Capability | First useful outcome | Completion evidence |
| --- | --- | --- |
| C1 · Project compatibility | Open independent source and target repositories, images or authorized test endpoints. Supply a missing technology through an adapter. | A stack unknown to the core runs through the public interface with unchanged comparator code. |
| C2 · Discovery | Record or discover a real operation, review its branches and turn it into a repeatable case. | An owner identifies the rule, a positive case, a counterexample and uncovered paths. |
| C3 · Multidatabase evidence | Compare business entities across tables, documents and multiple stores in one application. | Independent readers show which entity, relationship or value changed at a comparable point in time. |
| C4 · Agent-assisted migration | Ask an agent to write the target application, schema and transfer logic in reviewable increments. | A separate verifier reproduces the discrepancy, checks a repair and rehearses recovery against the resulting data. |

**Entry modes.** Compare two working versions immediately. Start with a source alone and capture an executable specification before a destination exists. Choose a blank destination to create a scaffold through a scoped agent task. Move only data with the application held fixed, or change only the application with equivalent fresh data. For either partial migration mark the unchanged dimension and its evidence explicitly. With database access alone issue a data result and leave application behavior unverified.

**Scope.** Local, operator-controlled rehearsals using synthetic records and approved sources. Support both interactive and unattended verification after authorization. No hosted service, production routing, actual charges, customer datasets, automatic merge, marketplace, general monitoring or separate visual, performance or SEO products. A report cannot authorize production writes. Existing [pilot security limits](../security.md) remain the default until an independent review approves a new execution profile.

### What any language means

Treat technology as a property of each endpoint. A Python service can become a Go binary, a desktop application can expose a test bridge, and a COBOL batch can be represented by input and output files in an authorized runner. The adapter supplies the means to invoke and observe an operation. The same contract should survive any of these changes. Proprietary runtimes, hardware, mobile devices and inaccessible internals may require an external harness. Unsupported execution stays visible.

| Evidence level per operation | What Bisim may say | Next action |
| --- | --- | --- |
| Inventory | Detected with reasons, conflicting evidence or unknown | Confirm a component or supply a descriptor. |
| Runnable | Health check and isolated reset both succeeded | Map the action and expected effects. |
| Observable | The specified response or artifact was checked | Add independent readers for required durable effects. |
| Verified for this run | The approved scope passed for the pinned versions and environment | Read exclusions and decide on this exact candidate. |
| Qualified combination | Independent adoption satisfied the published test matrix | Requalify when versions, topology, direction or execution mode change. |

A successful UI-only diagnostic may never be promoted to a complete migration by dropping its missing reader. A pure function may legitimately require only its return value if that was the approved contract before execution.

## Worked example

A library replaces a PHP service on MySQL with Go on PostgreSQL. The source stores active loans in one table. The target stores loan events and a projection of current availability. The owner chooses **Return a copy** and requires that returning it twice releases exactly one copy. A second branch holds a different copy with the same local number. No monetary fields or checkout nouns belong in this contract.

1. Freeze two active loans, one per branch. The independent source reader and target reader reconstruct the multiset of active loans, overdue fees and available copies per branch. A mapping from a source loan to several events is permissible. Ambiguous identity blocks the decision.
2. Before testing returns, reconcile the migrated state. Imagine the migration swapped the borrowers. Counts and fees match. The report shows the first mismatched relationship, the source and target projections, two affected loans and the mapping step that produced the target partition.
3. On a clean, independently seeded target run the same return operation. A repeated request must leave one recorded return, zero active loans for that copy and unchanged availability at the other branch. A second control returns a different loan. Capture the committed transition as well as the resulting record.
4. Repeat on a separate clone of the migrated target. If the independent seed passes and the migrated seed fails, investigate the transfer or a data-dependent interaction first. Link the implicated mapping and code changes as hypotheses. Only a controlled change and a repeat can strengthen attribution.
5. Give the agent the smallest approved failing case with synthetic keys. After its correction recheck the original failure, both branches, all dependent flows, data reconciliation and held-out cases. Archive the exact patch and a recovery rehearsal. A reviewer can still decline.

### Three independent observations

| Observation | Environment | Question |
| --- | --- | --- |
| R | Original application, original shape, twice from independent resets | Is the approved expectation stable and true? |
| T | New application, independently constructed target fixture | Does the rewrite work on known-good target data? |
| M | Same new binary on a clone of the agent-migrated dataset | Does it still work on the data we actually moved? |

For a combined migration first reconcile the source snapshot against untouched migrated data, then fork fresh copies for each modifying case. Prove T and M represent the same scoped initial facts using independent projections. Never build T with the transform under test. If T is unavailable, report reduced diagnostic power. If T was required by the approved combined plan, block approval. A failure in both T and M suggests application logic, the action binding or a shared assumption. If only T fails, investigate the fixture or an unobserved dependency. An M-only failure after reconciliation warrants examining uncovered fields. Preserve simultaneous discrepancies without guessing a single cause.

## Architecture

Keep the Python coordinator, durable local registry, detached workers, existing viewer, CLI and MCP boundary. Introduce versioned data contracts between them. [Current checkout behavior](../engineering/architecture.md) becomes a compatibility profile. Preserve old run readers, CLI exit codes and the pinned pilot history. New records carry an explicit schema version and engine fingerprint. Never upgrade an old pass into a wider claim.

### Artifact contracts

| Record | Minimum contents | Authority |
| ---|---|---|
| Project descriptor | Source identity, component graph, role, runtime, lifecycle, channels, stores, capabilities, provenance and unknowns | Operator confirms the inventory. |
| Operation | Stable ID, actor, preconditions, fixture, ordered actions, bindings per side, required observations, controls, dependencies, deadline and effect budget | Process owner approves scope. |
| Entity mapping | Business key, cardinality, projections per side, invariant fields, type conversions, permitted loss, relation checks and snapshot group | Data owner approves independently of the transform author. |
| Plan | Exact digests of all inputs, isolated runner identities, permitted files and actions, task graph, immutable rule version, approvals and expiry | Coordinator freezes a reviewed plan. |
| Attempt | Parent, task, approved base, proposed file tree, migration program, build identities, author, receipt and resource consumption | Agent submits. Coordinator validates scope. |
| Evidence | Run, side, operation, step, reader, logical key, pre/post values, completeness, snapshot or watermark, provenance and absence reason | Independent observers write through a bounded channel. |
| Decision | Coverage, first confirmed difference, all violations, unknowns, exclusions, reproduction, artifact digests, reviewer and reason | Verifier recomputes. Human accepts or declines. |

Use [JSON Schema 2020-12](https://json-schema.org/draft/2020-12) for the wire format, closed objects, bounded arrays and strict version negotiation. Reject duplicate keys, unsupported required capabilities and lossy coercions before approval. Fingerprint validated inputs using [RFC 8785 canonical JSON](https://www.rfc-editor.org/rfc/rfc8785.html) with exact decimals and large integers represented as typed strings. Store secret references privately. Keep credentials and raw traces out of manifests, prompts, global logs and exports.

### Adapter boundary

Ship a language-neutral, out-of-process protocol over local standard streams. A trusted catalog binds an adapter ID and immutable digest to capabilities. A declaration in a checkout can suggest an adapter but cannot authorize installation. Use typed JSON messages with request ID, operation, schema version, deadline, cancellation and bounded output. Reject duplicate terminal messages. Large results use brokered read-only chunks bound to the run. No free-form shell strings in a project descriptor.

| Interface | Proposed operations | Required negative test |
| --- | --- | --- |
| Detector | inspect metadata, explain confidence, report unknowns | Unfamiliar build instructions remain inert. |
| Runtime | prepare, start, await readiness, reset, stop, recover | A failed reset cannot be reused. |
| Driver | enumerate, bind, invoke, observe, cancel | Multiple possible controls halt a write. |
| Reader | describe, snapshot, enumerate keys, project facts, close | Loss of a partition or transaction boundary blocks completeness. |
| Transfer executor | plan, rehearse, checkpoint, resume, restore | An uncertain write requires reconciliation before retry. |
| Agent client | request scoped context, submit artifact, read sanitized feedback | A proposal cannot grant itself new paths, readers or approvals. |

Discovery runs locally without executing project code. Execution requires a separately approved profile. Isolate builds, runtimes, browsers, transfer writers and readers. Pin images, lock dependencies and allow only approved package sources in a disposable build environment. Disable runtime egress except declared isolated dependencies and test doubles. Enforce CPU, storage, time and output budgets. No shared host mounts, container socket, provider credentials or access to the verifier registry. Block unknown projects when suitable isolation is unavailable. Use an independent principal or isolated machine for untrusted agents. A local process with unrestricted access to the verifier account cannot establish this boundary.

### Interaction contract

Keep existing commands backward compatible. The following names illustrate a proposed v2 namespace. Each step can be driven from the existing viewer. Each command returns a machine-readable record with schema version, stable resource ID, state, reason, required capabilities and one next action. Private identifiers stay local.

| Operator intent | Proposed invocation | Response |
| --- | --- | --- |
| Start from a single repository | `bisim project inspect --source library` | Inventory and missing runtime details, with no execution. |
| Capture an operation | `bisim flow record --project PROJECT --role librarian` | Draft with source-side steps and suggested effects. |
| Choose a destination | `bisim plan create --flow library.return --target go --store postgres` | Task dependencies, mapping proposals, disclosure preview and unresolved decisions. |
| Delegate work | `bisim task export TASK` | Only approved context, base fingerprint, allowed files, budget and return protocol. |
| Receive a change | `bisim task submit TASK --bundle BUNDLE` | Durable receipt. An approved rehearsal can be queued exactly once. |
| Inspect a discrepancy | `bisim inspect RUN --json` | A typed difference and a safe reproduction reference. |

Keep plan states distinct from run states. A draft becomes ready when its inputs are complete. Approval pins authorization and opens the scoped task. Submission reserves a receipt, then verification runs independently. Review can accept, reject or request a new linked attempt. Only acceptance of the exact tested artifact unlocks the next dependent task. Changes to shared inputs invalidate affected descendants. Reopening an interrupted process reloads its receipt and pending state. Ambiguous writes enter reconciliation. A revoked or expired task cannot accept new work or issue a new disclosure.

For example, a failed preflight on the synthetic library case would yield this abbreviated decision.

```json
{
  "schema": "decision/v2",
  "operation": "library.return",
  "verdict": "regression",
  "first_difference": {
    "checkpoint": "before_return",
    "rule": "borrower_unchanged",
    "key": ["north", "17"],
    "expected": "S-08",
    "observed": "S-32"
  },
  "affected_loans": 2,
  "coverage": {"complete": false, "unfinished": ["return_copy"]},
  "next_action": "inspect_key_mapping"
}
```

### Decision rules

- Evaluate a stable reference twice against the approved expectations. A disagreement, shared starting state or known legacy defect requires a rule-owner decision. An intentional correction needs a new version, explicit old and desired behavior, rationale, owner, scope and expiration. Keep the original finding visible.
- Evaluate observations by logical operation, checkpoint and entity. Compare business values, relationships, side-effect cardinality and invariants. For asynchronous operations wait for the approved completion signal or bound. A timeout is inconclusive unless the deadline itself is an approved behavioral rule with reliable measurement.
- Report **regression** for an independently confirmed violation even when another check is missing. Report **inconclusive** for missing or unreliable required evidence without a proven violation. Report **pass** only for a nonempty, complete, stable approved set. A failure to start remains an execution error. Preserve cancellation and expired evidence separately.
- Order results by declared dependency, checkpoint, rule and stable logical key. For concurrent branches identify the earliest independent discrepancies without claiming a temporal order. Show expected, observed, location, confidence of attribution, omitted checks and the next useful action.
- Recompute all decisions from typed observations before review and export. Reject stale revisions, missing evidence, changed rules, revoked grants, unsatisfied dependencies or altered proposals. Compare coverage against the frozen obligations, including held-out cases. A changed plan requires new approval.
- Keep the [pilot retention policy](../engineering/state.md) with independent expiry for new proposals. Record actor, grant, destination, input digests, outcome and timestamps from the first preview onward. Discard temporary stores and recover labeled orphan resources before reuse. No model needs production data.

## Delivery plan

Five phases share one progression. Establish a general runtime, capture behavior, qualify observations across databases, delegate application changes, then delegate and verify data movement. Research and adapter spikes may overlap. A later phase cannot weaken a prior acceptance condition. Each phase ships a usable slice, a failure case and its control.

### 1 · Open and run an unfamiliar project

**Owner** · Runtime and verifier engineering. **Entry** · Reproduce the [historical fixtures](../quickstart.md) and record existing CLI, viewer and MCP results before changing the core.

1. **P1.1** Extract checkout constants from [project](../../bisim/project.py), [coordinator](../../bisim/coordinator.py), [comparison](../../bisim/comparison.py) and [source](../../bisim/source.py) into a bundled profile. Preserve the restrictive file list for this profile. Add a separate v2 plan path and a pure evaluator for typed equality, cardinality and mandatory evidence. Test old and new profiles side by side.
2. **P1.2** Add a read-only inventory over pinned Git trees, local snapshots, immutable images and operator-supplied endpoint descriptions. Index components, declared versions, dependencies, workers, data stores, test entry points and evidence for every guess. Skip links, generated or vendored content and external includes. Bound bytes and depth. Keep conflicting manifests unresolved. Recognize common JavaScript, Python, JVM, .NET, PHP, Go, Ruby and Rust markers on a labeled corpus. A detected marker never grants execution support.
3. **P1.3** Preview a component graph and a proposed lifecycle per side. Accept separate repositories, monorepo subgraphs and a missing candidate. Ask only for unresolved entry points, dependencies, reset strategy or missing readers. Saving the same descriptor twice must preserve its digest. Build a private state namespace independent of either checkout.
4. **P1.4** Ship isolated image, HTTP test endpoint, browser and command/file harnesses. Pin a release identity for test URLs, verify before and after replay, require isolated test tenants and reset receipts for writes, and enforce destination restrictions on redirects and subrequests. Endpoints without these guarantees allow authorized diagnostics only. External device bridges can supply equivalent receipts under a reviewed profile.
5. **P1.5** Publish a protocol specification, sample adapter in a second implementation language and conformance kit. Verify deadlines, cancellation, resource cleanup, duplicate replies, malformed payloads, missing capabilities and failure to reset. Keep a trusted local allowlist with explicit installation and revocation.

**Demo and exit** · A developer opens unrelated repositories and compares a deterministic CLI transformation across languages, then connects two sandbox URLs and sees a persistence gap. Pass X1–X2 and unchanged pilot controls. If isolation review is pending, ship inventory and trusted examples only.

### 2 · Discover the operations that matter

**Local preview** · [Run the discovery exercise](../engineering/discovery.md). Active replay is limited to the bundled reference. External projects can supply synthetic observations for offline review. The exit tests remain open.

**Owner** · Developer tools, product and QA. **Entry** · Pinned components, safe reset and a driver from phase 1. Use the [discovery evidence](discovery-research.md) to keep inferred rules reviewable.

1. **P2.1** Gather routes, API descriptions, tests, schema relationships and scheduled tasks. Import a bounded subset of OpenAPI and Arazzo workflows. Capture provenance per edge. Approve mappings when two old services collapse into one new service or one intent requires multiple target actions.
2. **P2.2** Offer a guided local recording and a budgeted explorer. Start with an explicit test identity and permitted actions. Default to passive suggestions. Active exploration needs a disposable reference, isolated side effects, allowed destinations and an operator-set write budget. A read-looking request cannot be assumed safe. Stop on unknown effects, authentication boundaries, exhaustion or ambiguous actions. Store logical field references and synthetic inputs only.
3. **P2.3** Build a directed graph of actor, state, action, prerequisite, effect, next state and history. Preserve Back, retry and cancellation even when screens converge. Bind generated IDs independently on each side. Prefer stable accessible names, declared operation IDs or test handles. Run no guessed writes. Keep combined role, branch and state coverage visible.
4. **P2.4** Rank by owner criticality, durable effects, dependencies and uncovered branches. Generate a baseline, negative, boundary and retry case where applicable. Vary nulls, precision, repeated actions, ordering and concurrent requests. For concurrency use recorded barriers and check allowed outcomes, never require arbitrary scheduling order. Let a model suggest names or likely rules. Require observed support, attempted counterexamples and explicit human approval.
5. **P2.5** Replay the reference twice with controlled time, random seeds and stubbed external services. Freeze the selected operations, mandatory effects, controls, assumptions and exclusions. Hold back challenge cases from the author. Reduce a failing sequence only after two complete reproductions of the same violation. Preserve the full trace separately in sanitized form.

**Demo and exit** · Demonstrate one library return. Discover the retry, cancellation and cross-branch control. Show the proposed rule, reject a misleading inference and preserve both paths reaching the same screen. Pass X3–X4. If automatic discovery underperforms, release reviewed recordings and manual bindings without a general discovery claim.

### 3 · Compare evidence across databases

**Local preview** · [Run the library comparison](../engineering/data-evidence.md) or inspect the [reader experiments](../engineering/data-readers.md). Claims are limited to frozen synthetic stores. SQL Server and independent qualification remain open.

**Owner** · Data engineering and verification. **Entry** · Approved operations with expected effects. Begin with independently prepared fixtures on both sides. Phase 5 adds the agent-authored transfer. Use the [engine-specific research](data-migration-research.md) as the qualification checklist.

1. **P3.1** Separate the registry database from the application data plane. Replace the hardcoded [SQLite observer dependency](../../runtime/reader.cjs) with a trusted read broker. Give each reader scoped read-only capabilities and its own connection. Inventory schemas, keys, relations, defaults, triggers, views, generated values, sequences and unsupported objects. Detect drift before every run. Count records omitted by access policies as unknown.
2. **P3.2** Publish a mapping editor for 1:1, 1:N, N:1 and embedded collections. Every required entity needs a stable business identity including tenant and partition, explicit cardinality, child ordering or multiset policy, conversion rules and provenance. Use reversible key maps when physical IDs change. Reject collisions. Without stable identity permit only approved aggregate or multiset claims. Never claim row correspondence from a total.
3. **P3.3** Define canonical types for exact decimal and scale, bounded integer, currency, bytes, strings with normalization policy, instants, local time with zone and precision, null, missing, empty, ordered lists and multisets. Explicitly enumerate nonfinite numbers, invalid encodings, collation changes and rounding losses. Unexpected loss blocks approval. Test fixtures with independently known results before enabling each reader.
4. **P3.4** Freeze a consistent source boundary. Stop admission, drain workers and queues, then freeze affected stores. For multiple stores require a shared business cutoff with correlated operation IDs and observed completion per store. Wall-clock proximity alone cannot prove consistency. Preserve gaps for unavailable stores. An isolated verified field mismatch survives an unrelated gap.
5. **P3.5** Stream a bidirectional comparison over deterministic logical key partitions. Track planned and read partitions, keys on each side, multiplicity, missing and additional records, field and relationship differences, and invalid values. Sort bounded runs to disk when necessary. Use counts and hashes for triage. A complete claim requires full scoped comparisons. Keep sensitive keys local and return bounded synthetic examples with aggregate counts. Compare preconditions, deltas and final state, including negative space such as unrelated accounts.
6. **P3.6** Start with SQLite and PostgreSQL. Add MySQL InnoDB and MongoDB, including an application using two stores. Add a SQL Server read profile after proving consistent reads. Design conformance fixtures for Oracle, MariaDB, distributed SQL, key-value stores, queues and object storage. Declare capability gaps per adapter. Transactional snapshots, CDC, schema inspection and write support are independent capabilities.

**Demo and exit** · With identical totals, detect a borrower swap, a dropped child, a duplicate and a missing reader. Show a passing projection where five events represent two loans. Pass X5–X6 per claimed profile. A failed reader qualification limits that profile to inspection.

### 4 · Delegate the application migration

**Local preview** · [Try the library handoff](../agents/application.md) from an empty or partial SQLite target. The author can propose two constrained statements. The reviewer checks actual committed effects and exports a patch. Arbitrary frameworks and live provider qualification remain open.

**Owner** · Agent integration and application engineering. **Entry** · Reviewed rules, test fixtures and qualified readers for the relevant operations.

1. **P4.1** Ask for the desired runtime, framework, supported versions, constraints, retained components and allowable changes. Build a dependency graph spanning services, contracts, schema prerequisites, jobs and flows. Collapse cycles into a joint task or introduce a reviewed compatibility bridge. Keep a working source until all consumers of a changed contract have passed.
2. **P4.2** Produce a human-editable plan. Prioritize one end-to-end operation including storage. Then group shared foundations and dependent operations. Give each task a base digest, permitted files, immutable inputs, preconditions, change budget, required cases, exit evidence and recovery action. Include blank-target scaffolding and existing partial rewrites. An unsupported dependency gets an explicit decision.
3. **P4.3** Expand the [one-file handoff](../agents/migration.md) to a proposed tree of additions, replacements and deletions in a disposable workspace. Deny links, path escapes, tools outside the grant, verifier files and reference edits. Changes to dependencies, executable hooks and deletes require explicit review. Review a sanitized context preview before an opted-in provider receives anything. Keep model sessions separate from comparison credentials.
4. **P4.4** Support the existing signed-in Codex and Claude Code integrations, generic local CLI artifact exchange and capability-negotiated MCP clients. Certify each actual client separately. A deterministic transformation recipe can assist the agent. Never grant it the role of reviewer. Keep verification available without a model.
5. **P4.5** Register receipt by task, base and proposal digest in one transaction. Identical resubmissions return the original receipt across state transitions. Different content requires fresh authorization. Check the failed example first, then dependencies, all mandatory operations and held-out cases on a single frozen tree. Highlight first confirmed divergence and linked changed files. Use controlled replays to separate competing hypotheses.
6. **P4.6** Give the author only approved failure details. Default to at most three attempts and fifteen minutes per repair, with a separately approved budget for larger rewrites. Stop on a repeated patch and difference, revoked access, changed inputs, unknown effect or expired budget. Track active user time, elapsed time and actual measured usage. Unknown cost remains unknown.
7. **P4.7** Recompute all observations before authorizing export. Preserve attempts, audit grants before the first read and expire new evidence even for older parent records. Deliver a patch or new tree in a fresh directory. Keep working files untouched. Confirm the resulting digest and rerun against the integrated tree. Revert only the disposable candidate to a previously verified digest.

**Demo and exit** · Start with an empty target. An agent implements the first operation, fails a branch-specific holdout, corrects it and passes all dependent controls. Human review exports a patch. Pass X7–X8. Any unexplained evidence gap leaves the change unaccepted.

### 5 · Delegate the data migration and rehearse recovery

**Local preview** · [Rehearse a synthetic library transfer](../engineering/transfer.md) or run the [isolated incremental experiment](../engineering/transfer-incremental.md). Evidence applies to the tested fixture and exact profiles only. Independent release qualification remains open.

**Owner** · Data engineering, agent integration and an independent operator. **Entry** · Qualified readers, an isolated target generation, a representative approved dataset and a named decision maker. A database-only job uses the same agent and evidence controls.

1. **P5.1** Inventory objects and consumers. Require one disposition for every table, collection, procedure, view, sequence, identity, trigger, constraint, index, job, grant, large object and dependent integration. Options are preserve, rewrite, replace with an application effect, retire with approval, or blocked. Record an explicit loss budget, a maximum write pause, recovery time and acceptable data loss. Use zero lost required operations by default.
2. **P5.2** The data agent proposes target DDL, versioned transforms, key mapping, ordered backfill, validation examples, optional change consumers and a recovery script. A data owner approves conversions and exclusions. An independent reviewer owns the projection logic and hidden cases. Never derive both the reader and transform from the same unverified expression. Review destructive operations separately. Execute approved artifacts through a restricted runner on disposable copies only.
3. **P5.3** Start offline. Rehearse restore before migration. Freeze the source, create a fresh target, load parent and child ranges according to dependencies, rebuild constraints and indexes and test generated keys. Log each committed chunk and its source boundary, map, proposal and target generation. Reconcile uncertain writes. If atomic progress tracking or safe replay cannot be proven, rebuild the disposable target. Test interruption before and after commit.
4. **P5.4** Add incremental replay only for a qualified connector. First target PostgreSQL 18 to PostgreSQL 18 with a schema change. Bind the initial snapshot to the log position, buffer overlap, keep transaction ordering and deletes, deduplicate redelivery and atomically commit progress with changes. Rehearse a final writer fence and drain to a durable per-stream position. Gaps, schema changes, expired offsets or outstanding transactions block approval. Enforce retention and disk budgets and clean up temporary resources.
5. **P5.5** Reconcile the full scoped dataset before running modifying flows. Correlate transfer stage and reader evidence, then compare R, T and M for every approved operation. Require history queries, new writes, repeated requests, role boundaries and downstream job checks. Force a full rerun after fixing an agent transform. Never repair a mismatch by changing the reader without a new independent review.
6. **P5.6** Rehearse both recovery branches. Before destination writes, verify the unchanged source and reopen it in the test environment. After writes, fence both sides, prove reverse replay through the final change and reconcile again. If reversal is lossy or unavailable, label it unavailable, require an approved forward recovery and measure its actual success. A snapshot alone cannot recover new writes.
7. **P5.7** Deliver a go or hold recommendation for the tested rehearsal, a versioned application patch, transfer bundle, unresolved issues, recovery results, exact scope, operator checklist and rollback limitations. No task can route production traffic or decommission the source. The operator repeats the final checks on the authorized environment before any independent change decision.

**Demo and exit** · The target looks correct but an import has linked loans to the wrong branch. Bisim isolates the mismatch, the agent repairs the mapping and an interrupted rehearsal finishes without duplicate records. Repeat with an unrecoverable log gap and demonstrate a blocked decision. Pass X9–X12 for the declared modes. Ship offline support independently if incremental qualification fails.

## Evaluation

### Qualification portfolio

Each row proposes an independent experiment. Record the source and target versions, drivers, topology, host, dataset, action channel, migration mode, reader versions, approved exclusions and case counts. Pair coverage is directional. Support for A to B and B to C never qualifies A to C. Use existing A8 plus the new [release tests](acceptance.md#migration-release-tests).

| Proposed experiment | Variable under test | Decisive result |
| --- | --- | --- |
| Field Paper Next.js → Flask, SQLite retained | Backward compatibility | Reproduce both invisible faults and both missing readers. |
| Two implementations of [RealWorld](https://github.com/realworld-apps/realworld) | Independent HTTP implementations | Compare favorite, repeat and remove with synthetic authors after confirming both implementations and their contracts. An example still needs a separate adopter. |
| Library PHP/MySQL → Go/PostgreSQL | Combined migration | Detect swapped borrowers with equal totals and a repeated return. |
| Existing service SQLite → PostgreSQL | Data-only transfer | Preserve key identity, time and exact fees after restore. |
| MongoDB → PostgreSQL | Document decomposition | Preserve missing versus null and duplicate child positions. |
| PostgreSQL → PostgreSQL | Incremental schema conversion | Reconcile during concurrent writes, redelivery and a lost history window. |
| Independently chosen adopter | Generalization | Run an owner-approved operation on an application outside the development corpus without changing core implementation. |

**Outcome measures.** Track the share of started operations that reach an independent decision, the time to the first reproducible discrepancy, and the false-accept count separately. A tool that blocks every operation is ineffective. Report setup failures, unknown components, reader gaps, excluded entities and withdrawn trials in denominators. Freeze the evaluation set before changing the system.

**Value study.** For each of two clients, run three tasks (application-only, data-only and combined) in two conditions with three repetitions. This gives 36 trials. Alternate order, reset projects and conversations, use identical versions, budgets and sealed challenge cases. Compare the client's usual checks with the same checks plus Bisim. A blinded reviewer scores validity, new regressions and recovery. Proposed adoption target per client is at least 20% fewer total active human minutes, no reduction in valid results and zero accepted critical defects. Include setup time, failed attempts, timeout counts, cost when measured and all trial-level results. Report uncertainty and avoid generalizing from a pilot. This study is separate from the [existing repair study](measurements.md#paired-study).

### Decisions informed by prior work

| Evidence | Decision for Bisim |
| --- | --- |
| [AWS Transform](https://docs.aws.amazon.com/transform/latest/userguide/transform-app-mainframe-workflow.html) describes extracting testable business requirements. [Google Database Migration Service](https://docs.cloud.google.com/database-migration/docs/convert-sql-with-dms) provides AI-assisted conversion. | Test whether independent R, T and M comparisons reduce wrong diagnoses. Generating requirements or SQL alone is insufficient evidence of that benefit. |
| [Pact](https://docs.pact.io/consumer) scopes contract tests to exchanged messages. [GitHub Scientist](https://github.com/github/scientist/blob/main/README.md) compares control and candidate paths. | Reuse contracts and paired observations. Independently check committed effects on isolated clones to avoid double writes. |
| [Docker Compose](https://docs.docker.com/compose/trust-model/) treats configuration as trusted input. [Buildpacks detection](https://buildpacks.io/docs/for-platform-operators/concepts/lifecycle/detect/) can run scripts. | Read manifests as data. Require separate authorization for every executable lifecycle. |
| [OpenRewrite recipes](https://docs.openrewrite.org/concepts-and-explanations/recipes) support composed source transformations. [Flyway](https://documentation.red-gate.com/flyway/flyway-concepts/migrations/migration-transaction-handling) describes database-specific rollback limits. | Let agents use existing tools. Verify their outputs and rehearse restoration independently. |
| [MCP tool guidance](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) calls for human oversight. [OWASP](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html) describes untrusted external instructions. | Separate task context from authority. The agent may recommend a change but cannot decide whether to accept it. |
| [Google's Data Validation Tool](https://github.com/GoogleCloudPlatform/professional-services-data-validator/blob/develop/docs/limitations.md) documents conversion limits. [AWS DMS](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Validating.html) distinguishes pending and suspended records. | Type records before comparing. Require a complete partition ledger. Match business relationships even when aggregate totals agree. |

### Implementation sequence and scope control

**First ten engineering days, proposed.** Days 1–2 freeze pilot results and the library counterexample. Days 3–4 introduce the operation, capability and evidence schemas plus failure fixtures. Days 5–6 extract the pilot adapter without changing old decisions. Days 7–8 run two unrelated CLI programs on synthetic inputs using the new interface. Days 9–10 demonstrate one correct result, one discrepancy and one missing observation through CLI and viewer. This is an initial experiment inside phase 1.

**Capacity model.** With four experienced engineers covering runtime, data, verification and agent UX, plus a part-time process owner and independent reviewer, budget 4–6, 4–6, 5–8, 5–8 and 6–10 sequential weeks respectively for a bounded beta. The sum is 24–38 weeks. These planning ranges cover the core path, an offline relational pair and one incremental experiment. Additional connector qualification, production infrastructure and adopter availability are separate. Re-estimate after the first external comparison and again after the first interrupted load.

**If capacity is constrained**, retain one external project, one application pair, SQLite → PostgreSQL offline, one agent, independent readers, full reconciliation and recovery. Defer extra engine claims, active exploration and incremental transfer before sacrificing evidence integrity. Label the reduced release by its actual scope and keep unpassed tests open.

**Outstanding decisions by owner.** Product must recruit an adopter and freeze the operation list before discovery scoring. Runtime engineering must obtain an isolation review before unfamiliar execution. The data owner must fix mapping losses, transaction boundaries and recovery budgets before transfer. The operator must approve an agent context policy before any provider handoff. Until then, use synthetic fixtures, trusted local runners and manual artifact submission.
