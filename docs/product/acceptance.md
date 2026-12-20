# Acceptance and measurement

The proposed [0.8 application migration gates](application-migration-prd.md#release-decision) add V01–V17, M01–M10 and S01–S07. They preserve the earlier controls and require a separate application cohort. Qualification is pending.

These are proposed release criteria. The [initial experiments](experiments.md) and [Python-to-TypeScript trial](compatibility.md#what-the-cross-language-trial-established) are the observations recorded in PRD 0.4. Before measuring a release, fix the reference machine, browser versions, data, revisions, and test suite. Preserve a sanitized description of the setup and results.

The [Phase 1 evidence](../quickstart.md#a3-and-a4-results) covers A3 and A4 on the bundled store. The [executable cases](../../tests/test_pilot.py) use the CLI, real browser actions, and persisted orders. Their results do not establish the pilot thresholds or the other delivery tests.

## Delivery tests

| ID | Scenario | Passing condition |
| --- | --- | --- |
| A1 | Independent verification | Run the [CLI](../engineering/cli.md) without an AI provider. CLI, MCP, and viewer agree on verdict, coverage, and first difference for the same run. |
| A2 | Both agents | Using each authorized client in a clean environment, discover, start, inspect, and repeat a case. Test denial, disconnect, and incompatible versions without unintended global registration. Follow the [connection checklist](../agents/connection.md). |
| A3 | Hidden changes | Detect the wrong amount and duplicate order with identical screenshots. A display-only fix still fails. The real fix passes along with the retail control. |
| A4 | False positives | An allowed DOM change preserves the outcome. With no other confirmed failure, an ambiguous locator or missing reader yields an inconclusive result. |
| A5 | Recovery | Interrupt the runner during Save. Start again with clean data. Neither duplicate the order nor certify an unfinished step. |
| A6 | Trust and CI | Prevent the candidate from editing an approved rule, publishing its own success, disclosing sensitive data, or reusing a result from a different revision. Exercise [data controls](../security.md) and [CI1–CI5](../engineering/github.md). |
| A7 | Supervised repair in P1 | Test a correct patch, an insufficient patch and the attempt limit with each client. Enforce the time limit, preserve attempts and require review before applying changes. |
| A8 | Another language in P2 | Verify a real flow rewritten in another language without modifying the comparator. Detect a lost discount and a duplicate. Block approval when a required reader is missing. |

## Agent connection results

[Reproduce A2](../../CONTRIBUTING.md#test-native-clients) with the two pinned clients in temporary project clones. The [native suite](../../tests/test_clients.py) drives the client executables with scripted local model responses, the installed verifier, a separate project worker, Chromium, Next.js, and SQLite. The test needs no user account or remote model. Private JSON diagnostics record each client's version, permissions, and checks when requested.

| Client | Native activation and protocol observed | Additional revision case |
| --- | --- | --- |
| Codex CLI 0.166.0 | `$bisim` via App Server, `2025-06-18` initialization | `9944233` passed both flows. Wholesale stored 9000 cents and retail stored 10000. |
| Claude Code 2.1.345 | `/bisim` via Claude Code, `2026-07-28` discovery | `bf82756` stored two orders despite matching screenshots. |

Both clients detected the lost discount at Save on `1c9ef49` against `4968138`. Both recovered the same ID after the original process closed, deduplicated a retry, completed a linked repeat, and cancelled a separate run twice. Each denied client request left the queue empty. Each permission downgrade preserved authorized history and blocked writes. Revocation removed access. A new grant could not retrieve the old result. Disconnecting preserved the operator's CLI access.

The [single-prompt scenario](../../tests/live_dialogue.py) compares `4968138` with the display-only patch `6e4c39e`. Both clients start exactly one run, follow its progress through MCP, and explain **Save** using the returned observations. Confirmation shows USD 90. The candidate stores USD 100. Retail remains untested in this run.

A separate Windows check used the active Codex session to choose each next call and compose the answer from the returned evidence through local adapters. Both installed clients completed the same scenario. No signed-in provider account was used for these client calls.

The [protocol tests](../../tests/test_protocol.py) also cover the `2025-11-25` handshake. The first Linux CI run verified both native connections and the original lost-discount scenario. The expanded Windows runs used isolated homes on the same host. These tests establish behavior on the bundled synthetic store. Independent hosted model behavior and third-party repositories remain untested.

## Review and recovery results

- **A1.** The [parity test](../../tests/test_parity.py) started a real MCP comparison, retrieved it through the CLI and opened the authenticated [browser view](../../tests/parity.mjs). All three agreed on the same run, Save, 9000 versus 10000 cents, and omitted retail coverage. A request without the session was denied.
- **A5.** The [interruption test](../../tests/test_recovery.py) stopped the worker after an order committed, before the response. Recovery discarded the stale lease and volume. The linked attempt stored one order. See the [recovery procedure](../engineering/state.md#recover-after-an-interruption).
- **A6.** The [disclosure](../../tests/test_disclosure.py), [local session](../../tests/test_viewer.py) and [advisory](../../tests/test_advisory.py) tests cover rejected evidence, unauthorized access, edited rules, incomplete runs, stale revisions and publication boundaries. The [advisory rollout](../engineering/github.md#rollout-and-recovery) still requires independent branch enforcement tests before promotion.

## Supervised repair results

[Reproduce A7](../../CONTRIBUTING.md#test-supervised-repair) on disposable clones. The [acceptance test](../../tests/test_repair_e2e.py) used the installed clients with scripted local replies, the authenticated viewer, the installed verifier and independent Next.js stores in Linux containers on Windows. Each comparison used Chromium and the SQLite reader. The first attempt preserved the defect, the second was revoked and the third passed. A fourth attempt was blocked. Only an explicit review with the matching patch fingerprint changed the disposable clone.

| Client | Candidate against `4968138` | Insufficient proposal | Verified change |
| --- | --- | --- | --- |
| Codex CLI 0.166.0 | Lost discount on `1c9ef49` | Correct the display only. The stored total stays at USD 100. | Preserve the selected tier after Back. |
| Claude Code 2.1.345 | Duplicate order on `bf82756` | Add a comment. Two rows still exist. | Remove the second insert. |

Both successful proposals passed the original wholesale case and then the required suite. The reader found one USD 90 wholesale order and one USD 100 retail order in separate clean runs. Failed proposals never advanced to the full suite. The original comparison stayed unchanged. [Lifecycle tests](../../tests/test_repair.py) also cover interruption, expiry, repeated failures, concurrent edits and missing evidence.

A separate signed-in exercise reversed the assignments. Codex generated a fix for the duplicate and Claude Code generated a fix for the lost discount. A test harness passed the authorized synthetic task to each client and submitted the returned source through the [proposal command](../agents/repair.md#client-handoff). Both passed both stages. The [browser check](../../tests/repair_browser.mjs) opened each actual diff, reached confirmation, backed out without applying and followed the full-suite report.

Two additional Chromium checks clicked **Start Codex session** and **Start Claude Code session**. Both reached review through the installed clients and proposal commands. These checks substituted the terminal, model responses and checkout observations.

A disk interruption stopped an earlier repeat during Docker diagnostics. After the local engine recovered, both full A7 scenarios passed with browser assertions enabled. The Codex scenario took 180 seconds and the Claude Code scenario took 162 seconds. Each browser opened the verified diff, cancelled confirmation and followed the linked report. The authenticated driver then confirmed application in the disposable clone and checked the entire store against the verified fingerprint. These timings include the scripted failure and retry sequence.

### Interactive sessions

The first launch opened both terminals before a disk interruption. Those attempts ended without a proposal. The repeat used fresh parent comparisons, the actual viewer buttons and installed signed-in clients. The browser waited for review, checked the diff, cancelled confirmation and opened the required suite report. The session itself had to read the task and submit its change.

**Claude Code** completed this path on the duplicate-order revision. The session removed the second insert from `lib/orders.js`. The original purchase and both required flows passed. In approximately 85 seconds from authorization to verification, the session and verifier produced one USD 90 wholesale order and one USD 100 retail order in the full suite. The working copy was unchanged after review.

**Codex CLI** could not run a shell command in a separate signed-in diagnostic. A second check replaced the terminal window with a signed-in, read-only Codex CLI process and supplied the [temporary repair tools](../agents/mcp.md#repair-tools). The model itself called `read_repair` and `submit_repair` for the duplicate order. The proposed change passed the original case and both required flows. The browser inspected the diff and linked report, then left the checkout unchanged. This exercise verified the model and tool exchange independently of desktop prompts.

**Codex CLI in Windows Terminal** completed the lost-discount repair from **Start Codex session**. Earlier launches exposed two issues. Windows Terminal stripped quotes around the temporary tool configuration and the client initially selected a model unavailable with the ChatGPT login. The [launcher](../agents/codex.md#p1--bisim-requests-a-patch) now preserves the configuration and requests the account default for a read-only session. The repair completed without trusting additional plugin hooks.

Codex read the failure and submitted a change to `lib/checkout.js` that kept the selected tier after Back. The original case saved one USD 90 order. The required suite saved one USD 90 wholesale order and one USD 100 retail order. Both reports passed and the browser verified review and cancellation. The working copy stayed unchanged. The approximately 206 seconds from authorization through verification included the wait for terminal prompts. These single observations measure neither comparative speed nor human effort.

Both verified proposals passed [ten additional checkout comparisons each](measurements.md#signed-in-checkout-replays). The [independent human study](measurements.md#repair-value) remains pending.

## Cross-language results

The [Field Paper rewrite](compatibility.md#field-paper-rewrite) runs the existing Pages checkout at `4968138` against the [Flask candidate](../../examples/python-store/checkout.py) at `224eceb`. On December 12, 2026 the [A8 exercise](../../tests/test_python_store.py) completed six scenarios in 17 independent Chromium sessions with local Linux containers on Windows. The [original comparator](../../bisim/comparison.py) detected both write faults at Save despite matching confirmation screens. Losing either reader produced incomplete evidence. The [historical Next.js suite](../../tests/test_pilot.py) also passed all five tests on the rebuilt image.

[Reproduce the tests](../../CONTRIBUTING.md#test-flow-migration) in a full clone. The [browser scenarios](../../viewer/tests/migration.spec.mjs) use the authenticated viewer, a CLI task, a detached worker and independent SQLite databases. The test supplies the proposed code and intercepts the clipboard write to keep the task private. A separate [worker test](../../tests/test_migration.py) recovers the run from a new viewer session.

| Proposed change or diagnostic | Observed result | Review |
| --- | --- | --- |
| Save the wholesale price for both customers | Wholesale passed at USD 90. Retail saved USD 90 instead of USD 100. | The dependent flow blocked acceptance. The reviewer rejected the result. |
| Calculate the stored total as subtotal minus discount | Both checkouts saved exactly one order at the correct price. | Acceptance survived reload. The downloaded patch contained the verified change. |
| Disable the candidate reader | Both flows were inconclusive. The stored totals were unavailable. | No source handoff. The server rejected acceptance. |

Neither proposal changed the working copy. In a separate disposable clone, the [patch check](../agents/migration.md#verify-a-downloaded-patch) changed only `examples/python-store/checkout.py`. The resulting store matched the verified candidate's SHA-256 digest.

The [parity suite](../../tests/test_parity.py) checked the installed CLI, MCP worker and authenticated viewer against the same wholesale run for each candidate. All three reported a pass for Flask and the same Save regression for `1c9ef49`. Both runs explicitly omitted retail. The [browser check](../../tests/parity.mjs) confirmed that each report's reproduction command pinned the target, both revisions and wholesale.

[Shared execution](../engineering/shared.md#observed-results) also distinguished the historical regression from the Flask control across separate local queues. The tests used synthetic orders, scripted submissions and simulated corporate identities. This establishes the behavior of these revisions on the local host. It does not qualify an unrelated store or a remote multi-tenant service.

### Local validation on December 12, 2026

The [default Python run](../../CONTRIBUTING.md#local-checks) passed 221 tests and skipped 31, including opt-in suites and Windows symbolic link checks. The following runs overlap with default discovery. Count each row separately.

| [Suite](../../CONTRIBUTING.md#test-flow-migration) | Passed | Coverage |
| --- | --- | --- |
| Chromium viewer with both live options enabled | 26/26 | Five migration scenarios, offline export, reconnect, cancellation, keyboard navigation, responsive layouts and existing repair screens |
| Flask checkout | 5/5 | Six A8 scenarios including both hidden write faults and both reader failures |
| Migration approval | 10/10 | Candidate scope, concurrent submissions, expiry, evidence checks and recovery in a new session |
| Shared execution | 18/18 | Local policy checks and two organizations running isolated checkout jobs |
| CLI, MCP and viewer parity | 2/2 | Flask control and historical Next.js regression |

The final Docker check found no Bisim pilot containers or volumes left behind. The Phase 5 runs used scripted submissions through the CLI. The earlier native client results above are separate.

## Design tests

| ID | Test | Passing condition |
| --- | --- | --- |
| D1 | Clarity | At least four of five people identify the divergent value and step within ten seconds without help. |
| D2 | Keyboard | Show a 2 px focus indicator. Follow the [WAI-ARIA tabs pattern](https://www.w3.org/WAI/ARIA/apg/patterns/tabs/). Escape closes the dialog and restores focus. Every action is keyboard accessible. |
| D3 | Contrast | At least 4.5 to 1 for [normal text](https://www.w3.org/TR/WCAG22/#contrast-minimum) and 3 to 1 for [essential non-text cues](https://www.w3.org/TR/WCAG22/#non-text-contrast). States remain distinguishable in grayscale. |
| D4 | Layout | Test 360, 768, 1024, and 1440 px, 200% zoom, and long names. Preserve the center axis without clipping or overlap. |
| D5 | Offline use | Review and export without an external connection. Support a colorless CLI. Keep JSON, traces, and CI free of decoration. |

**D1 remains pending.** The [browser suite](../../viewer/tests/review.spec.mjs) exercises D2–D5 in Chromium, including keyboard navigation, focus return, automated accessibility checks, grayscale cues, 200% CSS zoom, narrow and wide layouts, long revisions, a paused background and reduced motion. It opens the exported example offline and checks that scripts and session secrets are absent. A separate live checkout tests reconnect, reload, export, linked repeat, cancellation and history. Automated checks cannot establish human comprehension or complete accessibility conformance.

## Pilot thresholds

See [observed results and reproduction steps](measurements.md) for the 20 seeded faults, 100 prespecified controls and 30 timed batches. The measurements use warmed services in the synthetic store.

| Measure | Sample | Target |
| --- | --- | --- |
| Detection | At least 20 seeded faults with severity assigned in advance | Detect 100% of critical faults and at least 90% overall. Count inconclusive results as misses. |
| Stability | 100 stable control comparisons | At most one false regression and two inconclusive results. |
| Duration | 30 runs of ten defined flows with services ready | 95th percentile comparison time of five minutes or less. |

Record preparation time, comparison time, evidence size, and time to the first difference separately. Report counts and sample sizes so reviewers can reproduce the rates.

## Repair value

Compare each agent using its usual tests with the same agent using Bisim. Keep changes, data, models, limits, and held-out cases fixed. Repeat each task three times per provider and alternate the order. A reviewer unaware of the condition evaluates the results.

Report successful fixes, failures, errors incorrectly accepted as correct, minutes of human intervention, cost per valid fix, and sample size. Expand access only when human intervention falls without increasing critical regressions or exceeding the agreed budget.

## Migration release tests

**X7 and X8 local exercise** · [Application delegation](../agents/application.md) covers the blank and partial SQLite profile. The [integration suite](../../tests/test_application.py) checks receipts, replays, stale evidence, legacy retention and permission boundaries. [Browser tests](../../viewer/tests/rehearsal.spec.mjs) exercise review and download. The two native launches are simulated. Keep per-client qualification open until separately observed.

**Phase 3 local results** · The [SQLite exercise](../engineering/data-evidence.md#reproduce-the-scale-exercise) and [server experiments](../engineering/data-readers.md#measured-server-runs) cover synthetic X5 and X6 cases. The results apply only to the listed profiles, mappings and directions. SQL Server, broader topologies and independent release qualification remain open.

**Proposed for [PRD 0.5](migration-prd.md).** The [X1 metadata exercise](../engineering/inventory.md#synthetic-x1-exercise) and [X2 rehearsal](../engineering/rehearsal.md#qualification) cover synthetic fixtures. The [discovery exercise](../engineering/discovery.md#qualification) covers local X4 controls and provides an X3 scoring procedure. External adoption, independent isolation review and X3–X12 remain open. Preserve A1–A8 and all existing pilot limits.

| ID | Phase | Proposed test and passing condition |
| --- | --- | --- |
| X1 | 1 | Inventory 24 labeled repositories spanning eight ecosystems, including monorepos, misleading metadata and unfamiliar components. Identify at least 90% of owner-listed runnable components with at least 95% precision. Execute no repository code and make no network requests during passive inspection. Count unknown required components as misses. |
| X2 | 1 | Add an out-of-process adapter without changing the evaluator. Reproduce an equivalent control, a changed result and a reset failure on two independent projects. Prevent every unapproved write and every complete migration verdict on URL-only cases missing mandatory readers. |
| X3 | 2 | On three previously unseen projects with at least ten owner-listed critical operations each, replay at least 80% of the frozen list twice per project. At least 90% of suggested operations must be owner-confirmed. Publish raw counts, review time and a separate score excluding demonstrated flows. |
| X4 | 2 | Preserve the Back-dependent failure, retry, cancellation and two roles after a harmless redesign. Stop on ambiguous actions and denied destinations. Zero synthetic private markers reach retained artifacts, agent requests or exports. In ten prepared installations, at least eight operators reproduce the first approved flow within 30 minutes each. Count blocked starts as misses. |
| X5 | 3 | On each qualified reader, check every declared type, null, missing, precision, collation, ordering, multiplicity and key case against independent fixtures. Detect each expected mismatch and pass every equivalent control. Withhold a complete result for any denied, incomplete or drifting read. |
| X6 | 3 | Reconcile one million synthetic entities in 100 partitions including a swapped relationship, extra key, omitted child, duplicate and unchanged controls. Account for every partition in both directions. Include a two-store operation with delayed settlement. A missing cutoff is inconclusive. Report peak memory, spill, duration and source load at fixed concurrency. No unrestricted in-memory materialization. |
| X7 | 4 | Per claimed client, create a new target and update a partial project. Accept a correct change, reject a case-specific hardcoded repair and a dependency regression. Converge on one receipt when resubmitting across verification. A cancelled or revoked task cannot publish a new proposal. |
| X8 | 4 | Remove required observations from an otherwise passing result and change the candidate, policy or reader independently. All stale decisions must be blocked. Keep a concurrent edit intact. Confirm approval and read history, expiry of new proposals under legacy parents and denial of author self-approval. |
| X9 | 5 | For each [offline direction](../engineering/transfer.md), rehearse a clean copy, a failure before commit and a failure after commit before acknowledgement. Reconcile all scoped records and relationships. Test generated keys, restore and subsequent application writes. A changed mapping invalidates old progress. |
| X10 | 5 | Per incremental profile, exercise overlapping backfill, update, delete, key change, concurrent transaction, duplicate delivery, restart and expired source history. Match an uninterrupted control through the recorded final boundary or block approval when continuity is unknown. Never certify a gap. |
| X11 | 5 | Run an independently authorized adoption with synthetic data. Seed 30 defects across code, transfer and interactions, including at least 12 critical ones. Identify every critical violation and at least 27 overall. A detection needs the correct logical checkpoint and rule. Score inconclusive results as misses. In 100 stable controls allow at most one false regression and two inconclusive results. No critical defect may be accepted. |
| X12 | 5 | Rehearse recovery before and after new target writes. Account for all required operations and meet the owner's predeclared recovery time and data loss limits. A lossy one-way mapping must refuse automatic reversal. Verify the forward remedy independently or retain a hold. Record reviewer, exact digests and exclusions. |

To evaluate the proposed diagnostic advantage, give independent reviewers the same 30 X11 cases with either a direct comparison or [the additional target control](migration-prd.md#three-independent-observations). Randomize assignments and balance defect types. Keep the seeded cause hidden until scoring. Measure correct first investigation area, wrong confident attributions, abstentions and time to diagnosis. Count abstentions separately and as misses for accuracy. Target at least six additional correct first choices out of 30 with no increase in confident mistakes. Keep the extra control optional for diagnostics if the experiment fails and the approved operation does not require it.
