# Implementation in five phases

**Current status** · Phase 4 [supervised repair](agents/repair.md) is available by explicit choice on the bundled store. Both clients passed [A7](product/acceptance.md#supervised-repair-results) and completed [signed-in repairs](product/acceptance.md#interactive-sessions) from the viewer. The independent repair study, human clarity testing and branch enforcement remain open. Keep private run records outside the repository.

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

**Exit evidence.** The [verified change](https://github.com/maurild14/bisim/commit/e7e24712f2413fda6a3fae209640b154841925d1) passed [A3 and A4](product/acceptance.md#delivery-tests) through the CLI without an AI provider. This establishes the Phase 1 behavior for the purpose-built store. External adoption still requires a human rule owner, authorized readers, and approval of the execution environment. The historical cross-language trial remains separate.

## Phase 2

### Agent connections · Developer tools

**Entry.** The Phase 1 case runs from the terminal and its result is retrievable by ID.

- [x] Implement [C3](engineering/cli.md#available-commands) with preview, confirmation, repeatable installation, and selective removal. [Generate both skills](../bisim/installation.py) from one source with native activation for [Codex](agents/codex.md) and [Claude Code](agents/claude-code.md).
- [x] Expose the [local MCP operations](agents/mcp.md) with independent authorization, diagnostics, [protocol compatibility tests](../tests/test_protocol.py), and bounded responses. Keep the standalone CLI available.
- [x] Complete the [first connection procedure](agents/connection.md) in [disposable client projects](../tests/test_clients.py). Verify one run per request, recovery, explicit repeat, denial, revocation, and removal.

**Exit evidence.** The [A2 results](product/acceptance.md#agent-connection-results) cover both installed clients, including a [passing Linux workflow](https://github.com/maurild14/bisim/actions/runs/48934044916) and [additional revision tests](https://github.com/maurild14/bisim/commit/d494fcf4bd5925abf085ffb2caf0b2ec0dd2fd0e). Both clients also complete a [single-prompt checkout](../tests/live_dialogue.py) against the display-only patch. CI scripts the model decisions. The separate interactive check used one Codex session for both clients. Independent hosted model behavior remains unmeasured. Phase 3 adds viewer parity for A1.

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

**Entry.** Use pilot and repair results to prioritize the next flows, languages, frameworks, APIs, browsers, readers, and assisted discovery work.

- [ ] Let the team choose the target language and framework in V1. Obtain approval for a migration plan per flow, including dependent flows and evidence requirements.
- [ ] Limit the agent to edits on the candidate. After each change, rerun the flow and its dependencies. Have the team review the results before moving on.
- [ ] Pass [A8](product/acceptance.md#delivery-tests) on a real cross-language rewrite with the comparator unchanged. Catch both the lost discount and duplicate. Withhold approval if a mandatory reader is unavailable.
- [ ] Publish tested versions, flows, and limitations for each qualifying combination. Clearly identify combinations still under evaluation.
- [ ] For [shared execution](engineering/github.md#shared-execution-in-p2), separate coordination, queue, and runners. Test quotas, identity, resource authorization, retention, and encrypted storage per organization. Obtain an independent isolation review before remote operation.

**Exit.** Advertise only combinations with verified [compatibility evidence](product/compatibility.md#when-to-advertise-support). Keep remote operation disabled until isolation has been independently reviewed.

## Open decisions

| When | Decision | Until resolved |
| --- | --- | --- |
| Before an external pilot | Identify the adopting store and revisions. Obtain the rule owner's approval for the contract, both readers, operating systems, and isolation profile. | Block unknown code without isolation. Missing readers reduce coverage and leave persistence unverified. |
| Before branch enforcement | Complete D1 and independently review the branch policy and publisher. | Keep the status advisory. |
| Before a public package release | Confirm distribution name availability and the supported host matrix. | Install from this repository. The local executable is `bisim`. |
