# Bisim 0.8 application migration PRD

**Proposal · 18 December 2026 · Product, design, engineering, security and operations**

A developer pastes a public GitHub URL, sees an inventory and a supported destination, then starts once. Bisim builds the destination, checks the installed application with synthetic history, and returns the runnable package, a transfer tool and a reproducible statement of coverage. An operator can independently rehearse a transition. Production access is a separate decision. All three deliveries below are open.

## Product contract

The [0.7 qualification record](autonomous-results.md) remains on hold. At revision `426f32c` the [automatic author](../../bisim/auto_flow.py) selects a narrow JavaScript library profile and [automatic comparison](../../bisim/auto_operations.py) omits the migrated population exercised by [guided verification](../../bisim/repo_evaluate.py). The [stateful rehearsal](../engineering/stateful-rehearsal.md) and [partial rewrite](repository-results.md) did not deliver an entire rewritten application. Retain existing library, guided, manual, CLI, viewer, MCP and CI workflows.

The first proposed profile moves an Express, HTML and SQLite bookmark manager to Flask and Jinja with SQLite, then PostgreSQL 17. The second keeps a React client and replaces an Express API and queue consumer with Python services backed by PostgreSQL. Declare retained and rewritten components separately. Native mobile, unsupported closed dependencies, live commercial effects, pixel identity and arbitrary source-to-target pairs remain outside these claims.

Each ID below blocks its phase. Teams and paths are proposed starting points. Dependencies express prerequisites for development. Cross-component acceptance runs at the phase boundary. Provide a positive control, a targeted failure, sanitized evidence and a disable path for every item. Numeric targets are proposed qualification settings. Preserve stricter existing policies.

### User journey

1. Explain public lookups before paste. After a valid public URL is stable for 500 ms, inspect automatically without executing code, installing packages, invoking a model or requiring a worker. Offer explicit inspection with automatic queries disabled. Discard stale responses. Private inputs require prior authorization.
2. Show source revision, components, provenance, omissions and independently supported Inspect, Compare, Migrate, Transfer and Rehearse actions. Recommend an editable target. Two repositories enable provider-free Compare. Keep a single primary action and restore drafts after setup.
3. Preflight local, paired or managed runners, dependencies, images, policy, versions, cost range, limits, data exposure and providers. Start binds the displayed input, target, permissions and budget. Unstable or unbootable sources block authorship. Pause for material changes. Count any required user intervention after Start.
4. Report current journey, missing evidence, first discrepancy, scope, expected and observed public values, reserved and confirmed usage, blockers and next action. Hide restricted inputs. Adding a case creates a revision retaining all failures. Explain pending retries and potential cost before resume.
5. Return diagnostics separately from a verified download. Preserve accessible status updates, keyboard and screen reader operation, focus, 320 and 390 CSS pixels and 200% zoom under [WCAG 2.2 AA](https://www.w3.org/TR/WCAG22/).

### Contracts and authority

Version JSON Schemas and generate Python and TypeScript bindings. Every record binds tenant, job, version, stable identity and canonical digest. Transactions order events. Wall time records observation time.

| Record | Content and authority |
| --- | --- |
| Intent | Controller binds revision, subtree, target, profile, budget, policy and grants. Material changes fork a revision. |
| Inventory and Recipe | Provenance, confidence, nodes, edges, omissions, pinned services, readiness, seeds and resets. Runner validates proposals. |
| Obligation and CaseSet | Actors, state, stimuli, readers, ordering, invariants, severity, normalizers and visibility frozen by an independent verifier. |
| Task and Attempt | Base digest, dependencies, allowed files, model, reservations, dispatch state, lease and fencing generation. Coordinator owns scheduling. |
| Observation and Witness | Side, case, repetition, comparison, issue, restricted reproducer and minimized example. Append-only facts owned by the verifier. |
| Release and Receipt | Bundle, plan, data, engine, case and environment digests, exceptions, scope, validity, recovery and revocations. Only the decision service signs. |

Separate job lifecycle (draft, queued, running, waiting, stopped, completed), findings (match, different, unstable, missing, unsupported) and current eligibility (blocked, scoped, verified, disputed, revoked, expired). A stopped job may contain a difference. Query the same decision before each download and in CI. A project claim requires independently closed inventory, all agreed obligations exercised and matched, critical discrimination, no open defects or unexplained components, cold install and a current receipt. Machine-generated inventory alone permits scoped verification. Track application, data and operational readiness separately. Exceptions create narrower revisions. Preserve historical facts and irreversible revocations.

## Phase 1 · Trustworthy comparison and automatic intake

Persist exact final and fresh cases, order, inputs, seed, generator and environment before execution. A prior pricing check returned 90 instead of 75. Resuming sampled 184275605 instead of 217033561 and released unchanged bytes. Replay the original witness first on every descendant including repacks. Allow new challenges only as additions. One disagreement blocks release. Repeat in two clean environments, distinguish reference instability and intermittent target behavior, and retain the original even after minimization. Fixes must pass the witness, affected paths, full suite and private installation checks. Require fresh proof for legacy receipts missing the original set.

Durably journal completed observations before acknowledging. Atomically deduplicate by revision, case, side, repetition and attempt, update coverage and append an outbox event. Conflicting payloads block. Cancellation stops claims and drains committed observations to a per-worker barrier. Gaps stay incomplete. Quarantine stale generations for contradictory evidence without permitting approval. Revalidate both revisions, grants and isolation on every effect. Short leases limit disconnected execution. Revocation immediately prevents new work and eligible uploads.

Resolve public root, commit and subtree URLs to immutable digests. Validate [archive redirects](https://docs.github.com/en/rest/repos/contents), path normalization, expansion limits, missing LFS objects and submodules. Analyze manifests, locks, imports, routes, schemas, tests and service definitions across all roots. Connect screen, permission, API, state and consumer. Distinguish evidence from inference. Start with 10,000 source files, 50 MiB expanded text and four services for the pilot. Bound all expanded bytes and time separately. Report truncation.

Convert legacy single environments into one-node graphs. Pin images, isolate networks, volumes and credentials, use [health checks](https://docs.docker.com/compose/how-tos/startup-order/) and a functional probe, then seed and reset twice. Separate dependency retrieval from execution. Strip user settings including [Docker proxy injection](https://docs.docker.com/engine/cli/proxy/). No host sockets or unrestricted shell, network or credentials. Enforce resource quotas, non-root ephemeral sandboxes and a tested isolation boundary such as [gVisor](https://gvisor.dev/docs/architecture_guide/security/). Treat repository instructions and model output as untrusted.

### Pilot controls

Keep one [browser context](https://playwright.dev/docs/browser-contexts) per actor per scenario and environment. Alternate users across browser and API, reload and restart. Read committed data independently. Missing readers block. Use synthetic users with overlapping names and tags, Unicode, historic deletes and non-contiguous IDs.

| ID | Journey | Required rejection |
| --- | --- | --- |
| J01 | Login and logout | Session remains valid |
| J02 | History and relationships | Foreign tag with equal counts |
| J03 | Create and reload | Visible success without persistence |
| J04 | Retry after lost response | Duplicate record |
| J05 | Edit and restart | In-memory update |
| J06 | Filter and paginate | Ignored page or filter |
| J07 | Archive and restore | Inverted transition |
| J08 | Denied cross-user update | Write despite denial |
| J09 | Delete and check remaining relationships | Identical 204 with wrong-owner deletion |
| J10 | First insertion over nonempty history | Reused or conflicting key |

Extract boundaries from conditions and contracts. Exercise 11, 12 and 13 after 41 checks missed the inclusive discount. Reject hyphen-only escaping that passed 43 plus six probes and failed ten of twelve external inputs. Include `a.b`, Unicode, binary, options, newline endings and typed errors. The guided identity control once passed 54 checks. Preserve public input visibility and seal private data independently. Use [stateful generation](https://hypothesis.readthedocs.io/en/latest/stateful.html) and [API sequences](https://schemathesis.readthedocs.io/en/stable/explanations/stateful/). Normalize only approved fields. Count distinct stimuli, distinguish missing, null, shape and precision. Track [mutant outcomes](https://stryker-mutator.io/docs/mutation-testing-elements/mutant-states-and-metrics/) including survival and uncertainty. Compilation failure cannot count as behavioral detection.

| ID and team | Requirement and prerequisites | Acceptance test |
| --- | --- | --- |
| **V01** · Core | Persist every challenge before running it, including installation probes. | After 90 instead of 75 at 217033561, restart and resample cannot approve unchanged bytes. Fix and replay must return 75. |
| **V02** · Core | Commit and evaluate each complete eligible observation before cancellation. Requires V01. | Interrupt at first divergence and last return with one and two workers. Preserve eligible facts and reject late writes. |
| **V03** · Core | Unify eligibility, audit, supersession and revocation across consumers. Requires V01, V02. | Edit and restore the ZIP, accept another run and replay a contradiction. Old receipts stay revoked. |
| **V04** · Security | Check pins, isolation, tenant, policy and generation before each effect and resume. Requires V02. | Withdraw a pin or tighten isolation after capture stops. Zero work executes under stale authority. |
| **V05** · Security | Strip inherited proxies, credentials and untrusted configuration from all workload types. | Synthetic proxy, environment, file and instruction canaries never cross role, report or tenant boundaries. |
| **V06** · Agents | Separate reservations, starts, repairs and usage reconciliation. Requires V04, V05. | With two repairs allowed, a third distinct repair is denied. Duplicate dispatch and lost acknowledgement cause no duplicate start. |
| **V07** · Agents | Refresh stale catalogs and release reservations only on proof of no launch. Requires V06. | A prelaunch model change releases a proven unused reservation. An uncertain dispatched call stays blocked. |
| **V08** · UX | Revoke and replace an offline device. Requires V04. | Revoke without heartbeat and pair a replacement before expiry. The old device cannot claim work or return an eligible artifact. |
| **V09** · Agents | Restore scoped manual handoff from a clean client without controller credentials. Requires V04, V05. | Fresh CLI and MCP authors can read and submit their assigned task only. Approval and unrelated reads fail. |
| **V10** · Core | Fix guided fallback, equivalent plans, blank targets and ambiguous feedback. Requires V01. | Omitted and empty targets yield equivalent drafts. Reimport preserves nine checks. Unstable reference blocks further authorship. |
| **V11** · QA | Mine boundaries and symbols, disclose omissions and preserve case provenance. Requires V01. | Catch the threshold at 12, the hyphen-only rewrite and identity. Pass correct controls, Unicode, bytes and options. |
| **V12** · Build | Generate install and test instructions from actual discovered tests. Requires V03. | For root and nested tests the published command runs the same suite and rejects zero executed tests. |
| **V13** · UX | Expose effective capabilities, diagnostics, custom cases and one primary action. Requires V03, V08. | Provider-free inspection and comparison work. Unsupported targets block before spend. Added cases create a revision preserving failures. |
| **V14** · Discovery | Pin URL, revision and omissions and build the multi-component inventory. Requires V04, V05. | Exercise root, commit, subtree, monorepo, docs-only, large and moving inputs. Passive inspection never executes input code. |
| **V15** · Runtime | Run bounded service graphs with explicit readiness, seeding and reset. Requires V14. | Two cold starts agree. Late readiness, missing dependency and incorrect port have distinct diagnoses. |
| **V16** · QA | Compare two user sessions, API behavior and durable changes against frozen rules. Requires V11, V15. | Ten pilot journeys pass on clean controls. Each seeded fault fails for its intended rule. Missing readers prevent approval. |
| **V17** · QA | Prove obligation coverage and retain minimized reproducers. Requires V03, V13, V16. | One click with different reads remains one stimulus. Ignored pagination and surviving critical mutants block full coverage. |

**Implementation map**

- **V01** · [auto_library.py](../../bisim/auto_library.py) · [auto_flow.py](../../bisim/auto_flow.py) · [auto_jobs.py](../../bisim/auto_jobs.py)
- **V02** · [auto_operations.py](../../bisim/auto_operations.py) · [repo_results.py](../../bisim/repo_results.py) · [repo_service.py](../../bisim/repo_service.py)
- **V03** · [auto_flow.py](../../bisim/auto_flow.py) · [auto_operations.py](../../bisim/auto_operations.py) · [repo_results.py](../../bisim/repo_results.py)
- **V04** · [auto_flow.py](../../bisim/auto_flow.py) · [auto_runner.py](../../bisim/auto_runner.py) · [auto_agents_workspace.py](../../bisim/auto_agents_workspace.py)
- **V05** · [auto_agents_workspace.py](../../bisim/auto_agents_workspace.py) · [auto_library_worker.py](../../bisim/auto_library_worker.py) · [session.py](../../bisim/session.py)
- **V06** · [auto_jobs.py](../../bisim/auto_jobs.py) · [auto_flow.py](../../bisim/auto_flow.py) · [auto_agents.py](../../bisim/auto_agents.py)
- **V07** · [auto_agents.py](../../bisim/auto_agents.py) · [auto_jobs.py](../../bisim/auto_jobs.py) · [autoSettings.tsx](../../viewer/src/autoSettings.tsx)
- **V08** · [auto_relay.py](../../bisim/auto_relay.py) · [auto_runner.py](../../bisim/auto_runner.py) · [autoSettings.tsx](../../viewer/src/autoSettings.tsx)
- **V09** · [session.py](../../bisim/session.py) · [repo_agent.py](../../bisim/repo_agent.py) · [repo_profile.py](../../bisim/repo_profile.py)
- **V10** · [repo_agent.py](../../bisim/repo_agent.py) · [repo_auto.py](../../bisim/repo_auto.py) · [repo_profile.py](../../bisim/repo_profile.py)
- **V11** · [auto_library_probes.py](../../bisim/auto_library_probes.py) · [auto_library.py](../../bisim/auto_library.py) · [auto_roles.py](../../bisim/auto_roles.py)
- **V12** · [auto_library_package.py](../../bisim/auto_library_package.py) · [auto_library_worker.py](../../bisim/auto_library_worker.py)
- **V13** · [autoOpen.tsx](../../viewer/src/autoOpen.tsx) · [autoJob.tsx](../../viewer/src/autoJob.tsx) · [auto_cli.py](../../bisim/auto_cli.py)
- **V14** · [repo_intake.py](../../bisim/repo_intake.py) · [auto_inventory.py](../../bisim/auto_inventory.py) · [repo_discover.py](../../bisim/repo_discover.py)
- **V15** · [repo_profile.py](../../bisim/repo_profile.py) · [repository_driver.py](../../scripts/repository_driver.py)
- **V16** · [repo_evaluate.py](../../bisim/repo_evaluate.py) · [repo_effects.py](../../bisim/repo_effects.py) · [auto_operations.py](../../bisim/auto_operations.py)
- **V17** · [repo_profile.py](../../bisim/repo_profile.py) · [repo_evaluate.py](../../bisim/repo_evaluate.py) · [repo_probes.py](../../bisim/repo_probes.py)

**Exit.** Run provider-free Compare against both known implementations. Pass all clean controls, reject all ten faults for the intended reason and retain evidence across restarts with zero false releases. Keep automatic app authorship disabled until the next gate.

## Phase 2 · Autonomous authoring through cold installation

Use a versioned registry for detection, capabilities, startup, scaffolding, readers, transfer, packaging and cold verification. Preserve library behavior. Start from source alone. Isolate provided partial targets on a copy. Generate routes, templates, assets, schema, dependencies, example configuration and startup tests. Track compilation and installation separately.

Follow [OpenAI harness engineering](https://openai.com/index/harness-engineering/) and [Anthropic long-running agent patterns](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents). Deterministic code controls execution. Analysts propose obligations. Verifiers derive expectations independently. Reuse the [dependency planner](../../bisim/repo_planning.py), group cycles and serialize overlapping files, schema and interface changes. Integrate complete user journeys with compare-and-swap against their base digest. Recheck consumers after integration. Fresh reviewers challenge even green results. Reproduce proposed defects before repair. Block authorship on unstable references or infrastructure failures.

Use bounded symbol-based retrieval with provenance. Each file handoff includes goals, contracts, permitted views, base hashes, accepted work, public tests, limits and exit criteria. Validate structured patches, paths, deletions, aliases and sizes externally. No histories, hidden cases, controller credentials or decision tools. Agents can read approved projections, propose edits and request typed public checks. Deny uncontrolled delegation. Enforce short-lived audience-bound grants following [MCP guidance](https://modelcontextprotocol.io/specification/latest/basic/security_best_practices).

### Provider contracts

- Codex starts with pinned [non-interactive execution](https://learn.chatgpt.com/docs/non-interactive-mode), ephemeral JSON output, schema validation and isolated configuration. Qualify [App Server](https://learn.chatgpt.com/docs/app-server) separately for streaming. Generate schemas from the installed binary, initialize, paginate `model/list`, start a fresh thread per role and verify `turn/completed` after interrupts.
- Claude Code starts with a pinned [CLI](https://code.claude.com/docs/en/cli-reference), bare non-interactive execution, strict MCP configuration, no built-in tools, explicit bridge allowlist, dontAsk and validated output. For the [Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview) test structured output retries, cancellation and [permission precedence](https://code.claude.com/docs/en/agent-sdk/permissions). Enforce privileges outside callbacks. Review [distribution and account terms](https://code.claude.com/docs/en/legal-and-compliance) before hosted use.
- Both adapters expose capabilities, prepare, start, observe, interrupt, reconcile and close. Record requested and reported model, effort, usage and cost separately. Mark unknown fields. Never silently substitute a model. Keep authorized provider identities outside build workloads. Prove both allowed and denied operations with real clients.

Initial five-batch pilot cap of 17 external starts covers one analysis, one scaffold, five authors, five reviewers, one integration review, two repairs and two repair reviews. The first review covers scaffolding. Meter internal turns, tokens, time, CPU and provider cost separately. Require a verified hard cap where mandated. Reserve atomically across role, lineage and repair limits. Release only proven unsent attempts. Reconcile ambiguous dispatch before retrying. Reconnect to accepted work. Stop on exhausted limits, repeated identical defects without progress or required exceptions.

### Data, effects and delivery

Compare R1 and R2 from independent equivalent histories. T uses an independent destination factory. M imports a consistent pre-action source snapshot with the delivered migrator. Verify projected state before actions, after each step and after restart. Divergent references block repair. T-only suggests setup or app behavior. M-only suggests mapping or history. Shared reproducible target schema failures with healthy control infrastructure route to DDL repair. Missing readers remain incomplete. Independent ownership and integrity invariants can reject shared source and target errors.

Exercise keys, indexes, defaults, relationships, deletes, timezone, precision, authentication and first insertion. Require explicit reset for incompatible credentials. Simulate email, objects, payments, queues and webhooks through [contracts](https://docs.pact.io/getting_started/how_pact_works). Check intent, actor, logical payload and causal order. Delay, duplicate and [reorder events](https://docs.stripe.com/webhooks#event-ordering). Require bounded convergence and a duplicate observation window. No real commercial effects.

Deliver locked source, assets, configuration template, build recipe, schema, dry-run importer, public tests, notices, component inventory, recovery instructions, digests and receipt. Keep sensitive recovery kits separate. Verify [build provenance](https://slsa.dev/spec/v1.2/build-provenance) and [signatures](https://docs.sigstore.dev/cosign/verifying/verify/). Install exact bytes without original code, caches or author tools. Start empty, import, run J01–J10, restart, challenge, restore and write again.

| ID and team | Requirement and prerequisites | Acceptance test |
| --- | --- | --- |
| **M01** · Runtime | Dispatch by profile and scaffold a buildable empty destination. Requires V15, V17. | A supported app reaches authorship, library regression controls pass and existing files outside the approved scope survive. |
| **M02** · Agents | Project minimal per-operation views, templates and scoped edits. Requires M01, V09. | Allow scoped markup, style, service and schema edits. Deny hidden evidence, unsafe aliases, unapproved deletions and stale patches. |
| **M03** · Agents | Qualify Codex with per-role model and effort resolution. Requires M02, V07. | Complete a live hosted journey with repair and download. Exercise two supported efforts and record available usage. |
| **M04** · Agents | Qualify Claude Code with equivalent isolation and tool policy. Requires M02, V07. | Repeat the live trial with Claude. Deny unrelated tools and demonstrate file-only handoff between authorized providers. |
| **M05** · Agents | Plan, write, review and repair complete vertical slices. Requires M02, V17, M03, M04. | Reviewer challenges a green candidate. Repair three fault classes in separate trials without weakening prior evidence. |
| **M06** · QA | Check files, jobs, messages, email and simulated payment effects. Requires M01, V16. | Duplicate, delayed and reordered events plus restart yield one order, stock change and confirmation. No real commercial call. |
| **M07** · Data | Infer schema and projections and diagnose shared installation faults. Requires M01, V16. | Install delivered schema on blank storage. Distinguish target-only and shared failures from infrastructure faults. |
| **M08** · Data | Execute two references and independently seeded and migrated targets. Requires M07, M05. | Catch wrong-owner deletion with identical response, bad values, duplicate writes and migrated-only faults. Recovery loses no accepted edits. |
| **M09** · Build | Package and reinstall the app without source access. Requires M05, M06, M08, V12. | Cold install, history, restart and hidden controls on a separate machine. Source wrappers and missing components fail. |
| **M10** · UX | Complete URL-to-download journeys with parity across interfaces. Requires M03, M04, M09. | One authorized job revision yields identical local, hosted, CLI, MCP and CI receipts. Reload never duplicates spend. Zero routine help. |

**Implementation map**

- **M01** · [auto_flow.py](../../bisim/auto_flow.py) · [auto_operations.py](../../bisim/auto_operations.py) · [repo_planning.py](../../bisim/repo_planning.py)
- **M02** · [auto_roles.py](../../bisim/auto_roles.py) · [auto_agents_workspace.py](../../bisim/auto_agents_workspace.py) · [repo_agent.py](../../bisim/repo_agent.py)
- **M03** · [auto_agents.py](../../bisim/auto_agents.py) · [session.py](../../bisim/session.py) · [repo_codex.py](../../bisim/repo_codex.py)
- **M04** · [auto_agents.py](../../bisim/auto_agents.py) · [auto_agents_bridge.py](../../bisim/auto_agents_bridge.py)
- **M05** · [auto_flow.py](../../bisim/auto_flow.py) · [auto_roles.py](../../bisim/auto_roles.py) · [repo_planning.py](../../bisim/repo_planning.py)
- **M06** · [repo_effects.py](../../bisim/repo_effects.py) · [repository_driver.py](../../scripts/repository_driver.py)
- **M07** · [repo_mapping.py](../../bisim/repo_mapping.py) · [repo_transfer.py](../../bisim/repo_transfer.py) · [repo_agent.py](../../bisim/repo_agent.py)
- **M08** · [auto_operations.py](../../bisim/auto_operations.py) · [repo_evaluate.py](../../bisim/repo_evaluate.py) · [repo_transfer.py](../../bisim/repo_transfer.py)
- **M09** · [auto_flow.py](../../bisim/auto_flow.py) · [auto_library_package.py](../../bisim/auto_library_package.py) · [repo_results.py](../../bisim/repo_results.py)
- **M10** · [autoJob.tsx](../../viewer/src/autoJob.tsx) · [hosted.tsx](../../viewer/src/hosted.tsx) · [auto_cli.py](../../bisim/auto_cli.py)

**Exit.** Require two genuine hosted journeys through repair and download, one per provider, plus cross-provider handoff and a second independently selected same-profile repository without hand-written recipes. Record every attempt, cost and intervention. Unqualified providers remain disabled.

## Phase 3 · Distributed operation and reversible transition

Keep [web functions](https://vercel.com/docs/functions/limitations) short. Return 202 for accepted intent and the same job on identical retries. Reject changed bodies under one key with 409. Resume events by cursor. Require expected revisions on commands. Use [deterministic Temporal workflows](https://docs.temporal.io/workflow-definition) for managed waits and scheduling. Execute effects as bounded [activities](https://docs.temporal.io/activity-definition). PostgreSQL owns decisions, observations and budgets through a transactional [outbox](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/transactional-outbox.html). Local SQLite shares the reducer. Replay histories without effects before switching new work. Use one active coordinator per job.

Separate queues by runtime, capability and provider. Fence duplicate [worker jobs](https://kubernetes.io/docs/concepts/workloads/controllers/job/). Store encrypted resumable objects by tenant and digest. Recheck grants on download. Use a repository-scoped [GitHub App](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app), [row policies](https://www.postgresql.org/docs/17/ddl-rowsecurity.html) with non-owner roles, separate keys and enforced egress rules. Keep private code and raw traces out of model calls. Default to 24 hours for working copies, seven days for bundles and 30 days for sanitized receipts subject to policy. Keep witnesses for active evidence or expire eligibility before erasure.

### Transfer and operational rehearsal

Use [consistent SQLite backup](https://www.sqlite.org/backup.html) with a final write freeze. Checkpoint keyed batches and reconcile individual rows, relations, files and aggregates. For qualified PostgreSQL versions only, coordinate snapshot and log position, apply committed transactions in order, persist offsets with writes and handle [replayed changes](https://www.postgresql.org/docs/17/logicaldecoding-explanation.html). Monitor lag and WAL retention. Reseed on gaps, freeze DDL and reconcile [sequences and unsupported objects](https://www.postgresql.org/docs/17/logical-replication-restrictions.html).

Bind approval to exact artifact, environment, operator, time window and tested inverse. Shadow safe reads only. Drain writers and queues, reconcile to the final position and fence the old writer. Progressively test 1%, 10%, 50% and 100% of reads with a single write authority. Proposed minimum ten minutes and 1,000 synthetic requests per step. Pause on insufficient data. Stop on integrity violation, error increase over 0.5 percentage points or p95 above 1.2 times baseline. Apply [rollout analysis](https://argo-rollouts.readthedocs.io/en/stable/features/analysis/) with business metrics.

Create an order after switchover, freeze writes, replay the inverse journal, reconcile and transfer ownership back. Require the order exactly once. Block write cutover without lossless recovery or approved compensation for irreversible effects. Target zero acknowledged writes lost and recovery within 15 minutes at declared lab volume. Require separate owner and operator approval for production.

Test 100 concurrent jobs across ten tenants, 80% demand from one tenant, a burst of 500 submissions and three cold and warm repetitions. Target p95 under two seconds for warm receipt, under 60 seconds for cached small inventory and under two minutes to first execution within reserved capacity. Apply weighted quotas and backpressure. Track queue age, stalled work, unknown spend, lag, cost per successful install including failures and [opaque trace context](https://opentelemetry.io/docs/concepts/context-propagation/).

| ID and team | Requirement and prerequisites | Acceptance test |
| --- | --- | --- |
| **S01** · Platform | Separate web control, durable orchestration, workers and artifacts. Requires M10. | Kill coordinator and worker and redeliver requests. Recover without missing evidence, stale decisions or duplicate charges. |
| **S02** · Security | Enforce tenant boundaries and authorize private repository access. Requires S01. | Two tenants, expired grants and lost devices. No cross-tenant reads, downloads or starts. Independent review required. |
| **S03** · Runtime | Qualify a separate frontend, API, queue and background worker. Requires M09, S01. | Crash the consumer after commit, redeliver and recover. An independent second project needs no manual recipe. |
| **S04** · Data | Move data in chunks and qualify supported incremental capture. Requires M08, S01. | Test acknowledgement loss, stale offset, log gap, schema drift and generated keys. Reconcile before write enablement. |
| **S05** · Ops | Rehearse progressive deployment, switchover and recovery after new writes. Requires S02, S03, S04. | Create a post-switch order and recover it once when reverting. Missing synchronization or authority prevents traffic changes. |
| **S06** · Platform | Enforce fairness, observability, retention and capacity tests. Requires S01, S02. | Saturate one tenant and let another progress. Verify alerts, cancellation, expiry and artifact deletion. |
| **S07** · QA | Run independent qualification, publish measurements and verify rollback switches. Requires S03, S05, S06. | An independent operator installs unseen projects. Count every blocker. Disabling new jobs preserves historical receipts and guided mode. |

**Implementation map**

- **S01** · [auto_jobs.py](../../bisim/auto_jobs.py) · [repo_store.py](../../bisim/repo_store.py) · [auto_relay.py](../../bisim/auto_relay.py)
- **S02** · [auto_runner.py](../../bisim/auto_runner.py) · [auto_relay.py](../../bisim/auto_relay.py) · [api/auto.py](https://github.com/maurild14/bisim/blob/426f32c06d26f2e7971fe1e20b9656076b0b48cd/api/auto.py)
- **S03** · [auto_inventory.py](../../bisim/auto_inventory.py) · [repo_profile.py](../../bisim/repo_profile.py) · [repository_driver.py](../../scripts/repository_driver.py)
- **S04** · [repo_transfer.py](../../bisim/repo_transfer.py) · [transfer_incremental.py](../../bisim/transfer_incremental.py)
- **S05** · [repo_results.py](../../bisim/repo_results.py) · [auto_runner.py](../../bisim/auto_runner.py)
- **S06** · [repo_store.py](../../bisim/repo_store.py) · [auto_runner.py](../../bisim/auto_runner.py)
- **S07** · [autonomous-results.md](../../docs/product/autonomous-results.md)

**Exit.** Require independent second-profile installation, protected tenant review, worker and coordinator recovery, retained post-switch writes and qualification below. Production remains independently gated.

## Release decision

Preserve [A01 through A13](autonomous-migration-prd.md) and [U1](repository-migration-prd.md#u1-make-hardcoding-unable-to-pass). Keep the inherited 8/10 first-job portfolio and its diversity requirements separate from ten additional applications, five per profile. Require at least eight successful applications and at least four per profile. Count blocks, skips, timeouts and human help as failures. Publish the all-input funnel including exclusions. Freeze engine, eligibility, budgets and versions before independent selection. Seal at least ten owner operations per unseen project across three or more U1 projects. Run critical paths three times from fresh contexts and separate first outcomes from repeats.

Preserve 78 independent URL strings with at least 24 withheld plus typed cases, tools, browser, API and storage regressions. Require autonomous public repair plus two additional fault classes, 100% agreed application coverage, all seeded critical defects detected for the intended reason and all clean controls passing. Require zero false full approvals, unauthorized turns, duplicated paid starts, leaking canaries, cross-tenant access or revived evidence. Publish scope precision and recall, interventions, costs, sample sizes, limits and [outcome evaluations](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents). Keep live and paid suites out of ordinary pull-request CI. Disable new autonomous work without losing historical receipts or guided recovery.
