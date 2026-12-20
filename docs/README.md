# Bisim product requirements

**PRD 0.4 · December 12, 2026** · Product, design, engineering, and security

A team chooses a target technology and the operations it must preserve. A developer or agent rewrites the candidate. Bisim checks those operations against agreed rules on both versions. The same decision must reach the CLI, viewer, agents, and CI.

Version 0.4 makes each side's lifecycle, actions, and data readers explicit. It adds a cross-language trial, an acceptance test for each advertised stack combination, and a team-approved migration plan per flow in P2.

**Working software** · [Run the checkout and reproduce A3 and A4](quickstart.md). The CLI, [local viewer](design/viewer.md) and optional [agent connections](agents/connection.md) run from source. The [GitHub workflow](engineering/github.md) is advisory. Product sections also describe functionality planned for later phases.

## Repository migration

**0.7 engineering preview** · [Start a job, provision a runner and recover from interruptions](engineering/autonomous.md) · [Review A01–A13 and the remaining release blockers](product/autonomous-results.md)

**Proposed 0.8 implementation brief** · [Application migration in three phases](product/application-migration-prd.md) covers trustworthy comparison, autonomous application delivery and reversible operational rehearsal. The [phase records](product/application-results.md) cover V01–V17, live M01–M10 journeys and S01–S07 in the lab. All three release gates remain open.

**0.8 Phase 3 laboratory** · [Run the managed control plane](engineering/control-plane.md), [check separate services](engineering/services.md), [copy and follow data](engineering/transfer-stream.md) or [rehearse a switchover you can reverse](engineering/cutover.md).

**0.7 implementation brief** · [PRD 0.7 · Autonomous migration and independent review](product/autonomous-migration-prd.md) specifies one proposed delivery covering file-based analysis, migration, review, repair, hosted controls and independent verification.

[Generate profiles and checks](engineering/automation.md) · [Reproduce the typed library and operation trials](engineering/auto-library.md) · [Review the public repository trials and audit regressions](product/automation-results.md)

[Install and use Compare and Migrate](engineering/repositories.md) · [Set up checks in the viewer](engineering/guided.md) · [Inspect the G01–G15 results](product/repository-results.md)

For local repository rehearsals, [configure a reviewed Linux worker](engineering/repository-driver.md), [review toolchain coverage](engineering/toolchains.md) and [check an offline SQLite transfer](engineering/repo-transfer.md).

Reproduce [CLI and HTTP comparisons](engineering/pairs.md), [stateful browser and persistence checks](engineering/stateful-rehearsal.md) or [a subscription-backed rewrite](engineering/rewrite-trials.md).

**Baseline requirements** · [PRD 0.6 · Compare and Migrate](product/repository-migration-prd.md) defines the five prior phases and their external qualification criteria.

**Phase 5 preview** · [Rehearse a data transfer and recovery](engineering/transfer.md) or [test PostgreSQL 18 replay](engineering/transfer-incremental.md) with synthetic data.

**Phase 4 preview** · [Delegate a library return](agents/application.md), review a failed branch control and verify an exported patch.

**Phase 3 preview** · [Reconcile business records](engineering/data-evidence.md), [prepare a read-only store](engineering/data-readers.md) or [try the standalone source kit](engineering/data-source.md).

**Phase 2 preview** · [Discover a flow and freeze a rule](engineering/discovery.md). Try a guided return, review an imported graph, challenge a retry invariant or score a discovery trial.

**Phase 1 preview** · [Try a migration rehearsal](engineering/rehearsal.md), [inspect a project](engineering/inventory.md), [run trusted fixtures](engineering/harness.md) or [test a stdio adapter](engineering/adapter-protocol.md).

[PRD 0.5](product/migration-prd.md) proposes a five-phase plan for project compatibility, flow discovery, cross-database evidence and agent-assisted application and data migrations. See the [discovery research](product/discovery-research.md), [data migration research](product/data-migration-research.md) and [proposed release tests](product/acceptance.md#migration-release-tests). These capabilities remain unqualified.

## Find a requirement

| PRD section | Source of truth | Question |
| --- | --- | --- |
| 1 | [Feasibility and experiments](product/experiments.md) | What did the original integration and browser tests show? |
| 2 | [Pilot and scope](product/pilot.md) | Who decides what checkout must preserve? |
| 2.1 | [Cross-stack compatibility](product/compatibility.md) | How can different languages and stores be compared? What did the Python-to-TypeScript trial establish? |
| 3 | [Architecture](engineering/architecture.md) | Which components run code, authorize work, and judge results? |
| 4 | [CLI](engineering/cli.md) | Which operations, outputs, and exit codes do C1–C7 cover? |
| 5 | [Codex](agents/codex.md) | How do CX1–CX3 and managed threads work? |
| 6 | [Claude Code](agents/claude-code.md) | How do CL1–CL3 limit configuration, tools, and sessions? |
| 7 | [MCP server](agents/mcp.md) | What can a client request, and which protocol versions need testing? |
| 8 | [Supervised repair](agents/repair.md) | How does R1–R5 govern a patch attempt? |
| 8.1 | [Flow migration](agents/migration.md) | Who can authorize a candidate change and accept its results? |
| 8.2 | [Autonomous agent connections](agents/auto.md) | How do I provision clients and verify isolated role workspaces? |
| 9 | [Behavioral comparison](engineering/comparison.md) | Which differences matter and how are exceptions approved? |
| 10 | [Viewer](design/viewer.md) and [design system](design/system.md) | How do V1–V6, the implemented screens, and the visual rules fit together? |
| 11 | [State and recovery](engineering/state.md) | What survives a disconnect, cancellation, or retry? |
| 12 | [Security and data](security.md) | Which operations and disclosures must be blocked? |
| 13 | [GitHub and rollout](engineering/github.md) | How do CI1–CI5 bind a result to the right revision? |
| 13.1 | [Shared execution](engineering/shared.md) | How do local queues, runner leases and organization keys work? |
| 14 | [Acceptance](product/acceptance.md) and [pilot measurements](product/measurements.md) | What are A1–A8, D1–D5, and the pilot thresholds? |
| 15 | [Implementation](implementation.md) | Which five phases deliver the product and what decisions remain open? |
| Appendix | [First connection](agents/connection.md) | How do we test each client on a clean machine? |

## How to read the plan

Sections 1 and 2.1 record past experiments. Other sections describe requirements and proposed designs. P0, P1, and P2 set delivery priorities. The [implementation plan](implementation.md) tracks progress and the evidence needed to advance.

For changes to this repository, use the [context maintenance guide](context.md), [contribution guidelines](../CONTRIBUTING.md), and [publication policy](../SECURITY.md).
