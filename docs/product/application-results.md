# Bisim 0.8 Phase 1 record

**Phase 1 engineering record · 18 December 2026.** This record covers [V01–V17](application-migration-prd.md#phase-1--trustworthy-comparison-and-automatic-intake) in a local laboratory with synthetic data. No provider was called and no model request was made. Automatic app authorship stays disabled. Phases 2 and 3 have not started. The [0.7 record](autonomous-results.md) keeps its original scope.

| Evidence level | Outcome |
| --- | --- |
| Implemented | Sealed challenges and witnesses, an observation journal with an outbox, one eligibility decision, authority checks before every effect, clean workload environments, reservation lifecycle, device revocation, scoped handoff, guided fixes, mined probes, discovered test commands, effective actions and custom cases, pinned multi-component intake, bounded service graphs, pilot journeys and coverage |
| Exercised in the lab | Unit and integration controls listed below, a real Docker cold start and port fault for V15, PostgreSQL relay controls for V08, Chromium viewer controls for V13 and the pilot journeys for V16 and V17 |
| Independently validated | None. No outside operator, gVisor host or hosted deployment |

## Requirements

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

## Limits

- gVisor was not available on the laboratory host. Docker controls used the default runtime with the same restricted flags.
- Live providers, billing reconciliation and hosted deployment were not exercised.
- The J05 fault is detected by the reader before the restart step runs. The restart itself is exercised only on clean runs.
- The pilot driver and example applications run from a checkout, not from an installed wheel.
- The V15 graph runtime is a controller library. Wiring it into the repository driver remains a Phase 2 task for M01.
