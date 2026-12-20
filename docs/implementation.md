# Implementation in five phases

The [0.8 application migration proposal](product/application-migration-prd.md) defines three additional deliveries with separate acceptance gates. All three have [laboratory records](product/application-results.md). Phase 2 still needs a public deployment and a separate installation machine. Phase 3 also needs independent reviewers and operators.

The [0.7 engineering preview](engineering/autonomous.md) adds one automatic workflow alongside the earlier five deliveries. The [qualification record](product/autonomous-results.md) distinguishes implemented paths, laboratory controls and independent release requirements.

**Compare and Migrate · Engineering preview** · [PRD 0.6](product/repository-migration-prd.md) defines five cumulative deliveries. See [installation and usage](engineering/repositories.md) and [the G01–G15 scorecard](product/repository-results.md). Existing pilot results remain scoped to their tested profiles.

| Delivery | Current evidence | Open work |
| --- | --- | --- |
| 1 · Intake and correctness | Six pinned upstream inventories, passive local copies and historical regression controls | Large-tree resumption and environment-specific controls |
| 2 · Compare | [CLI and HTTP pairs](engineering/pairs.md), replay, reversed sides and rebuilt faults | Further worker and platform qualification |
| 3 · Business behavior | [Linkding browser, API and SQLite](engineering/stateful-rehearsal.md), lost writes and wrong owner | Discovery precision and cross-store cutoffs |
| 4 · Migrate | [Two authenticated Codex rewrites](engineering/rewrite-trials.md), partial repair, clean export verification | Additional clients, independent review and broader coverage |
| 5 · Transfer and qualification | Application with seeded and migrated PostgreSQL, change journal and recovery | Unseen portfolio, external consumers and independent studies |

**Migration phase 5** · [Rehearse a library transfer](engineering/transfer.md) using independent projections and recovery checks. The [incremental experiment](engineering/transfer-incremental.md) cannot authorize a migration. External adoption, independent qualification and X11 remain open.

**Migration phase 4** · [Delegate and verify the library operation](agents/application.md) using a restricted SQLite profile. Local CLI, MCP and browser controls cover synthetic proposals. Actual client qualification remains open.

**Migration phase 3** · [Compare synthetic snapshots](engineering/data-evidence.md) across SQLite and three tested server profiles. See [reader results and limits](engineering/data-readers.md) for X5 and X6. SQL Server still needs snapshot proof. Production migration and independent adoption remain outside these experiments.

For the separate migration initiative, see the [PRD 0.5 delivery plan](product/migration-prd.md#delivery-plan). Its [second phase](engineering/discovery.md) supports passive discovery, offline observation review and guided synthetic replays. [X3 and X4](product/acceptance.md#migration-release-tests) still need external projects and operators.

**Current status** · Phase 5 [per-flow migration](agents/migration.md) and [local shared execution](engineering/shared.md) are available on the bundled store. The Next.js to Flask rewrite passed the [local A8 exercise](product/acceptance.md#cross-language-results). Broader compatibility and remote operation remain under review. The [signed-in repair results](product/acceptance.md#interactive-sessions) are separate from the pending human study, clarity testing and branch enforcement.

| Phase | Delivery | Exit criterion |
| --- | --- | --- |
| [1 · End-to-end verification](#phase-1) | P0 · CLI and independent order reads | Reproduce both hidden defects on two real store revisions. |
| [2 · Agent connections](#phase-2) | P0 · Codex, Claude Code, and MCP | Both clients pass A2 in clean environments. |
| [3 · Review and CI](#phase-3) | P0 · Viewer, recovery, and GitHub | Meet A1–A6, D1–D5, and the pilot thresholds. |
| [4 · Supervised repair](#phase-4) | P1 · Reviewable patches | Pass A7 and demonstrate measurable value. |
| [5 · Expansion](#phase-5) | P2 · Per-flow migration and shared execution | Pass A8 for each advertised combination. Review isolation before remote operation. |

## Phase 1

### End-to-end verification · Platform and quality

The [Next.js pilot](product/pilot.md) uses the [published checkout contract](engineering/comparison.md) for synthetic orders. The Pages Router reference is `4968138`. The App Router candidate `1c9ef49` loses the discount and `bf82756` creates a duplicate order. Both defects survive a screenshot comparison.

- [x] Run the [synthetic wholesale and retail orders](quickstart.md#a3-and-a4-results) on Windows and Linux hosts with local Linux containers. Check [isolation](security.md#phase-1-boundary) before loading each plan.
- [x] Resolve each [store layout and lifecycle](../bisim/source.py), map the save action, and normalize [stored rows](../runtime/reader.cjs) for a [stack-independent comparator](../bisim/comparison.py).
- [x] Connect the [coordinator, isolated runners, and Chromium controller](engineering/architecture.md#phase-1-implementation). Run two fresh references per flow and [withhold unstable cases](../tests/test_coordinator.py).
- [x] Implement the initial [C1, C2, and C4–C7 commands](engineering/cli.md#available-commands) with [private records](engineering/state.md#current-local-storage). Keep state, verdict, and coverage separate. Captures require independent review.
- [x] Exercise the wrong amount, duplicate, display-only patch, true fix, retail control, allowed DOM change, ambiguous locator, and both missing-reader cases in the [acceptance suite](../tests/test_pilot.py).

**Exit evidence.** The verified change passed [A3 and A4](product/acceptance.md#delivery-tests) through the CLI without an AI provider. This establishes the Phase 1 behavior for the purpose-built store. External adoption still requires a human rule owner, authorized readers, and approval of the execution environment. The historical cross-language trial remains separate.

## Phase 2

### Agent connections · Developer tools

**Entry.** The Phase 1 case runs from the terminal and its result is retrievable by ID.

- [x] Implement [C3](engineering/cli.md#available-commands) with preview, confirmation, repeatable installation, and selective removal. [Generate both skills](../bisim/installation.py) from one source with native activation for [Codex](agents/codex.md) and [Claude Code](agents/claude-code.md).
- [x] Expose the [local MCP operations](agents/mcp.md) with independent authorization, diagnostics, [protocol compatibility tests](../tests/test_protocol.py), and bounded responses. Keep the standalone CLI available.
- [x] Complete the [first connection procedure](agents/connection.md) in [disposable client projects](../tests/test_clients.py). Verify one run per request, recovery, explicit repeat, denial, revocation, and removal.

**Exit evidence.** The [A2 results](product/acceptance.md#agent-connection-results) cover both installed clients, including a passing Linux workflow and additional revision tests. Both clients also complete a [single-prompt checkout](../tests/live_dialogue.py) against the display-only patch. CI scripts the model decisions. The separate interactive check used one Codex session for both clients. Independent hosted model behavior remains unmeasured. Phase 3 adds viewer parity for A1.

## Phase 3

### Review and CI · Frontend, platform, and security

**Entry.** Both clients can discover, request, and retrieve a comparison within their permissions.

- [x] Build the [opening screen, V1–V4, and V6](design/viewer.md) using the [design system](design/system.md). Show reader coverage per version. Support direct links, keyboard access, mobile screens, and offline export. Keep V5 disabled.
- [x] Complete queueing, leases, events, interrupted-run recovery, filtering, expiry, and auditing. Test an uncertain write and a failed privacy filter.
- [x] Implement [CI1–CI5](engineering/github.md) in advisory mode with a protected engine and separate publisher. [Verify cancellation and current-head publication on a real draft](engineering/github.md#live-verification). Test skipped checks and changed controls locally. Document engine rollback.
- [x] Exercise [A1–A6 and automated D2–D5 checks](product/acceptance.md) and record the [pilot measurements](product/measurements.md). All three numerical targets passed for the bundled store.
- [ ] Run D1 with five independent reviewers. After the criteria and independent review are complete, require the check on a pilot branch and demonstrate actual blocking of incomplete runs.

**Exit.** Before expanding access, produce reproducible measurements and evidence that only a complete, current, trusted comparison can satisfy the PR check.

## Phase 4

### Supervised repair · Integrations

**Pilot policy.** Keep repair off by default. Use signed-in Codex or Claude Code sessions with no Bisim API-key option. Allow only reviewed synthetic files. Limit each failing flow to three attempts in fifteen minutes per parent comparison. Keep new evidence for seven days and audit metadata for up to thirty days under the [local retention policy](engineering/state.md#current-local-storage).

- [x] Enable V5 by explicit choice. Implement [R1–R5](agents/repair.md) with disposable candidates, attempt history and human review.
- [x] Check the failing case first and then the full required suite. [Test](../tests/test_repair.py) revocation, interruption, concurrent edits, limits and repeated attempts without progress.
- [x] [Shorten reproductions](engineering/comparison.md#shortening-a-reproduction-in-p1) only when two trials preserve the violation. Evaluate Save without submitting an order. Keep per-route limits advisory.
- [x] Pass [A7](product/acceptance.md#supervised-repair-results) with both native clients and verify two additional signed-in proposals.
- [x] Launch a signed-in Claude Code terminal from the viewer and follow its submitted change through the original failure, full suite and review.
- [x] Complete the same operator-observed repair from a newly opened Codex terminal.
- [ ] Run the [paired evaluation](product/measurements.md#repair-value) with independent, blinded assessment. Six historical control observations are available.

**Exit.** Require less human intervention without an increase in critical regressions or exceeding the agreed limits. The operator study is still open.

## Phase 5

### Expansion · Product, platform, and security

**Entry.** The pilot and repair exercises exposed two invisible write faults. Keep wholesale, its retail control, Chromium and the SQLite reader fixed while changing the application runtime. This isolates the effect of the rewrite. Additional browsers, storage formats, API-only flows and assisted discovery need their own evidence.

- [x] Choose Python with Flask or JavaScript with Next.js in [V1](design/viewer.md#plan-a-migration). Approve a plan for one flow, its dependency, both revisions and both readers.
- [x] Restrict [agent submissions](agents/migration.md) to one reviewed candidate file. Automatically verify the selected flow and its dependency. [Require review](../tests/test_migration.py) before another plan.
- [x] Run the [A8 cases](product/acceptance.md#cross-language-results) against a working rewrite of the bundled checkout with the comparator unchanged. Detect a lost discount and a duplicate. Withhold acceptance when either reader is missing.
- [x] Publish [tested versions, flows and limitations](product/compatibility.md#field-paper-rewrite). The pair is under evaluation.
- [x] Separate the [local coordinator, queue and runners](engineering/shared.md). Exercise project quotas, identities, resource authorization, expiry and encrypted evidence for two synthetic organizations.
- [ ] Qualify the language pair on an independently authorized adopting project before advertising general support.
- [ ] Connect a real corporate identity provider and obtain an independent isolation review before remote operation.

**Exit.** Advertise only combinations with verified [compatibility evidence](product/compatibility.md#when-to-advertise-support). Keep remote operation disabled until isolation has been independently reviewed.

## Proposed migration initiative

- [ ] Implement and qualify [autonomous migration and independent review](product/autonomous-migration-prd.md) as one delivery, including both provider controls and the two-input hosted experience.

The [migration PRD](product/migration-prd.md#delivery-plan) groups the expansion beyond the bundled store into five phases. It has its own [qualification tests](product/acceptance.md#migration-release-tests). The existing pilot milestones above remain the record of delivered work.

## Open decisions

| When | Decision | Until resolved |
| --- | --- | --- |
| Before an external pilot | Identify the adopting store and revisions. Obtain the rule owner's approval for the contract, both readers, operating systems, and isolation profile. | Block unknown code without isolation. Missing readers reduce coverage and leave persistence unverified. |
| Before branch enforcement | Complete D1 and independently review the branch policy and publisher. | Keep the status advisory. |
| Before a public package release | Confirm distribution name availability and the supported host matrix. | Install from this repository. The local executable is `bisim`. |
