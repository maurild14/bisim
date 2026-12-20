# Bisim 0.7 qualification record

**Release decision on 17 December 2026 — hold.** This checkout builds an engineering preview against `dd6c9c07`. The [0.7 requirements](autonomous-migration-prd.md) require real unaided authorship, independent review and external qualification. Those release conditions remain open. The [earlier G01–G15 record](repository-results.md) and [automation audit](automation-results.md) retain their original scope.

| Evidence level | Outcome |
| --- | --- |
| Implemented | [Local and hosted interfaces, runner and recovery](../engineering/autonomous.md), [role clients](../agents/auto.md), public inventory, deterministic Compare, bounded library author and reviewer loop, packaging, retest, current receipts and manual fallback |
| Exercised in the lab | JavaScript default-export libraries to Python and TypeScript using handwritten controls, browser-driven scripted repair to Python, two-worker C versus C#, HTTP, Chromium and existing synthetic data rehearsals |
| Independently validated | None. No outside operator, sealed owner inventory or unseen portfolio. No project-wide, production, live provider or deployed Vercel qualification |

The operator provisioned images, prepared the synthetic test controls and approved the public pins. The credentials needed for a dedicated Codex runner, a Claude API runner and an authorized private deployment were absent. No paid model requests were made. Live token use, effective inference settings and cost are unmeasured. A prior authenticated guided rewrite does not qualify the automatic path.

## Gates

Four lab gates passed, seven remain blocked, one failed and one is untested. The full release requires every gate.

A pass below applies to the named engineering exercise. Blocked means the required independent or live proof is unavailable. Failed means a required capability is absent or an outcome remains unmet. Untested means no eligible trial was run.

| ID | Status | Observed result and remaining boundary |
| --- | --- | --- |
| A01 | Blocked | [Browser journey](../../tests/test_auto_journey.py) ran the two fields, Start, reload, verification and hashed download. [Browser controls](../../viewer/tests/auto.spec.mjs) covered draft restoration, pairing and a lost acknowledgment. The role responses came from fixtures. A real provider journey remains open. |
| A02 | Blocked | [Public controls and new benchmark](../engineering/auto-library.md) rejected all three URL and three newline faults and passed both installed Python packages. Typed options, type errors, binary and fresh calls reached the public API. No independent evaluator or live analyst, author and reviewer. |
| A03 | Passed | [Pinned intake](../../scripts/auto_intake.py) returned all ten inventories below. [Intake tests](../../tests/test_repo_intake.py) and [staging controls](../../tests/test_auto_jobs.py) exercised Windows suffixes, edited bytes, POSIX permissions, case collisions and symlinks. [Package checks](../../tests/test_auto_library.py) refused unavailable runtime dependencies. The inventory is static. No runnable claim follows from it. |
| A04 | Passed | [Cross-language trials](../engineering/auto-library.md) installed Python and TypeScript packages. The strict discount returned 100 instead of 90 at 12. The inclusive C# control matched at 11, 12 and 13. [All 14 launch fixtures](../../tests/test_repo_toolchains.py) and an HTTP fixture ran. The 196 combinations remain configurations. |
| A05 | Passed | [Real HTTP controls](../../tests/test_auto_operations.py) blocked an ignored page selector, matched a clean service and detected three differences for absent versus null, list versus scalar and integers above the safe JavaScript range. [Real browser](../../tests/test_repo_frontend.py) found two changed counter results. [Action identity](../../tests/test_auto_jobs.py) excludes read selectors and irrelevant click values. |
| A06 | Failed | [SQLite effects](../../tests/test_repo_effects.py), [PostgreSQL 17 comparison, blank schema and 21-check delivery](../../tests/test_repo_auto_combined.py), [journal faults](../../tests/test_repo_combined.py), [transfer and recovery](../../tests/test_repo_transfer.py) passed their controls. The wrong owner failed despite equal HTTP replies. Some value, duplicate and migrated-only faults use synthetic evidence. A separate operator did not restore the exact kit. Autonomous combined migration remains unsupported. |
| A07 | Blocked | [Native client exercises](../../tests/test_auto_agents_native.py) used real local client processes, medium and high requests, and scripted endpoints. [Resolver controls](../../tests/test_auto_agents.py) covered caps, inheritance, account changes, unknown observations and stale settings. No live provider execution or hosted billing proof. |
| A08 | Blocked | Codex created files and Claude read the transferred candidate in a new container without the prior scratch tree. The native test used simulated inference. [Guided bridge checks](../../tests/test_repo_policy.py) remain in place. An independent authorized live author handoff remains open. |
| A09 | Blocked | [Job tests](../../tests/test_auto_jobs.py) exercised duplicate requests, lost dispatch, missing client acknowledgment, two workers, fences and expiry. [Guided boundaries](../../tests/test_repo_case_boundary.py) preserved eligible cases across interruption with one and two workers. [PostgreSQL grants](../../tests/test_auto_relay.py) rejected replay and duplicate completion. No real billing reconciliation or provider crash campaign. |
| A10 | Passed | [Decision regressions](../../tests/test_repo_decisions.py) exercised conflicting replay, fresh run, edited delivery, byte restoration and stale retest. [Job checks](../../tests/test_auto_jobs.py) kept a tampered archive revoked. [Package tests](../../tests/test_auto_library.py) rejected missing notices, source access and failed delivery. |
| A11 | Blocked | [Workspace](../../tests/test_auto_agents.py), [private marker](../../tests/test_auto_jobs.py), [library](../../tests/test_auto_library.py) and [device](../../tests/test_auto_relay.py) controls exercised aliases, injection, withheld inputs, denied dependencies, invalid credentials and grants. No independent multi-tenant security review, production isolation assessment or real cross-account download campaign. |
| A12 | Blocked | [Browser checks](../../viewer/tests/auto.spec.mjs) cover keyboard focus, narrow windows, 200% CSS zoom and accessible controls. [Decision consumers](../../tests/test_auto_jobs.py) check current and revoked receipts. A human screen-reader run and a single deployed receipt spanning both user interfaces and local consumers remain open. |
| A13 | Untested | [U1](repository-migration-prd.md#u1-make-hardcoding-unable-to-pass) requires independent selection after freeze, a separate operator and at least ten sealed operations per unfamiliar project. No qualifying run exists. |

## Public intake funnel

These are all inputs from the 0.7 passive intake command. Each used a new snapshot and anonymous GitHub access. The script contains the pins and imports the earlier public matrix. All ten resolved the requested commit. Median wall time was 5.07 seconds and nearest-rank p95 was 13.23 seconds. File counts exclude omissions. Component and operation counts are hypotheses from code and manifest inspection. No owner labels were available to score precision or recall.

| Project | Files | Components | Omitted | Operations | Seconds | Shape and reason for stopping at inspection |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Flask | 235 | 8 | 1 | 201 | 6.28 | HTTP and other roots, Python framework |
| Express | 215 | 33 | 1 | 290 | 8.19 | HTTP and library roots, external dependencies |
| ripgrep | 230 | 13 | 1 | 33 | 7.11 | Rust CLI workspace |
| Hello-World | 1 | 1 | 0 | 1 | 1.36 | README only, no executable |
| jq | 431 | 2 | 9 | 11 | 8.30 | Native CLI, omitted material |
| gojq | 112 | 4 | 0 | 74 | 3.86 | Go CLI workspace |
| httpbin | 48 | 1 | 0 | 145 | 3.47 | Python HTTP service |
| go-httpbin | 60 | 3 | 0 | 110 | 3.22 | Go HTTP and CLI |
| Linkding | 441 | 4 | 1 | 432 | 13.23 | Mixed application and persistence |
| pretty-bytes-cli | 9 | 1 | 1 | 7 | 1.41 | Executable with dependencies |

The two additional public inputs were the URL and newline [library pins](../engineering/auto-library.md). They reached comparison, installation and independent test code written within this engineering effort. Three positive packages passed, seven deliberately faulty packages failed for the intended classes and no positive was rejected on the completed run. No equivalent mutants were designated. External URL controls exercised 102 strings, 36 option calls and five invalid types. The separate newline controls exercised 12 text and 13 binary calls. Each had zero discrepancies. The original historical 78 inputs were unavailable.

**The 8-of-10 gate remains unmeasured.** There were zero independently selected eligible starts. The passive sample was selected for discovery. It cannot substitute for a predeclared portfolio. Current rewrite support cannot span the mandated CLI, service, UI, stateful and multi-component mix. Live unaided repairs demonstrated across the required three defect classes also remain at zero. The product should retain `project_verified=false`.

## Browser and runner measurements

Windows x64, Python 3.12, Node 24, Chromium, Docker Desktop Linux engine 29.8.1, preloaded image cache and fresh browser contexts. The operator used reviewed fixture isolation. Each successful scripted journey fetched the real public URL library, ran fresh Node and Python containers, exposed a raw-space bug, supplied a corrected control, extended the evidence and tested the installed package. Five scripted role starts comprised analysis, authorship, review, repair and review. Each had zero operator decisions after Start. The harness deliberately reloaded and requested downloads. Real agent discretion and cost were not exercised.

| Trial | Result |
| --- | --- |
| Initial development run | Blocked before inference because the test allowed a physical digest instead of the repository pin. Corrected the fixture and reran successfully in 50.68 seconds |
| Three fresh local runs after isolated candidate tests were enabled | 42.34, 42.24 and 43.88 seconds. Median 42.34 seconds, nearest-rank p95 43.88 seconds. Each matched 198 calls including 100 option, ten typed and 140 sealed calls, with a matching archive digest and 2,122 journal entries including repeated work |
| Hosted bundle on loopback | Sign-in, pairing, device polling, browser reload, execution and verified download completed in 40.96 seconds. A closed poll on reload logged a connection error. The handler now tolerates disconnects and the paired and local rerun passed. The [test transport](../../tests/hosted_fixture.py) uses the real handler, device, PostgreSQL SQL and temporary PostgreSQL 17 via serialized psql. Local HTTP and that pipe replace production TLS and psycopg connections |
| Provider transport | Codex CLI 0.166.0 and Claude Code 2.1.347 exercised medium and high through scripted model services. [Details and setup](../agents/auto.md) |
| Deployment | No warm receipt latency, p95 load test, real Vercel deployment, assigned machine, live account or high-concurrency qualification |

The receipt parity rerun exposed a race between browser pairing confirmation and the device's first heartbeat. One paired attempt stopped before submission. After adding a bounded capability refresh, a deliberately delayed heartbeat passed in Chromium and the paired workflow finished in 40.57 seconds without manual refresh. The hosted JSON receipt, revision and downloaded bytes agreed with the runner record. The separate local browser run matched its JSON receipt to CLI, MCP and CI. These are separate jobs. The final public inspection received a local handle in 54 ms and returned a 12-file inventory in 1.54 seconds.

## Reproduction and failure history

The offline Python run passed 548 tests, with 63 conditional skips out of 611 discovered in 108.24 seconds. The additional seven-start exhaustion and duplicate-request control passed separately. The final six automatic browser checks also passed after the heartbeat change. The local preview wheel SHA-256 is `6bc3100bd89a78f7dfd0d5e42b77899b809e097d68120068f1303b8511919554`. This identifies one build. Rebuilding can change ZIP metadata.

Use the [installation guide](../engineering/autonomous.md). Install the same checkout into a fresh environment with the readers extra for PostgreSQL. Isolated subprocesses must import that version. Run from the trusted root. Keep opt-ins out of untrusted pull-request jobs.

```sh
python -m ruff check
python -m ruff format --check
python -I scripts/context.py
python -I scripts/privacy.py
python -m unittest discover -s tests -v
npm run build --prefix viewer
npm run build:hosted --prefix viewer
npm test --prefix viewer
```

Set `BISIM_PYTHON` to the absolute path of that interpreter for Playwright. Both builds passed type checking. Chromium passed 52 tests with four opt-in skips. The first rerun used incompatible global Python dependencies and was stopped after fixture failures. The clean wheel environment passed. The wheel scan covered 128 files. A clean installation passed dependency checks, capability discovery and local inspection with zero starts.

For the isolated Docker regression run use `BISIM_REPO_ISOLATION=desktop` only for reviewed fixtures. Set `BISIM_TOOLCHAIN_E2E=all`, `BISIM_REPO_AUTO_E2E=1`, `BISIM_COMBINED_E2E=1`, `BISIM_REPO_SQLITE_E2E=1`, `BISIM_TRANSFER_E2E=1` and `BISIM_FRONTEND_E2E` to the reviewed Chromium observer. Follow the [worker guide](../engineering/repository-driver.md) and [combined setup](../engineering/automation.md). Run `python -m unittest discover -s tests -p "test_repo*.py" -v`. An earlier installed engine and then ongoing source edits invalidated initial captures. A fixed copy of the implementation passed 118 of 120 tests in 1,004 seconds with one POSIX skip and one missing documentation fixture. All nine transfer tests passed after including the missing guide. The POSIX test passed separately inside the pinned Linux Python image. This run predates final automatic-controller adjustments.

Use `BISIM_AUTO_HTTP_E2E=1` and `BISIM_REPO_WORKERS=2` for the HTTP test in `test_auto_operations.py`. The three real HTTP controls took 108.61 seconds. See the [library and boundary instructions](../engineering/auto-library.md) for the other Docker profiles. `python -I scripts/auto_intake.py --fetch` is passive but contacts GitHub. `node viewer/trial.mjs inspect` runs a live browser inspection. With the reviewed library images, built viewers and permission to fetch and execute the public pin, set `BISIM_AUTO_BROWSER_TRIAL=1` and run `python -m unittest discover -s tests -p test_auto_journey.py -v`. Add `BISIM_TRANSFER_E2E=1` to include paired loopback. Both use scripted role outputs. The separately authorized live procedure is in the [runbook](../engineering/autonomous.md).

Remaining implementation limits include heuristic root and dependency discovery, no general dependency acquisition, finite sensitivity checks, restricted automatic targets, no automatic stateful delivery, no live budget reconciliation, device-local history and no independently reconciled inventory. A passing local exercise cannot close those gaps.
