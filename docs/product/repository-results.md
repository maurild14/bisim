# Compare and Migrate qualification record

See the [0.7 qualification record](autonomous-results.md) for subsequent regression checks and open requirements. The G01–G15 assessments below describe the earlier implementation.

**15 December 2026 · Local engineering trials after checkpoint `47f0140`**. The [requirements](repository-migration-prd.md) describe a wider qualification program. This record counts the six real upstream inputs separately from unit tests, simulated clients and the historical pilot.

| Question | Current evidence |
| --- | --- |
| Engineering implemented | [Compare and Migrate](../engineering/repositories.md) share pinned workspaces, a guided editor, isolated jobs, typed observations, replay, author tasks, scoped review and verification. PostgreSQL application checks exercise both a control and a migrated generation. |
| Qualified for the listed profiles | The named scenarios ran on Windows x64 controlling Linux containers. C1 and C2 found reproducible differences. C3 and both generated outputs passed their scoped checks. These receipts cover single-machine rehearsals with reviewed code. No whole-project or production claim. |
| Independently validated | Pending. The same engineering effort prepared and ran these checks. The operator owns the unseen project selection and evaluation. No second-person installation or adoption study took place. |

## What changed since intake

The earlier preview could inspect sources but refused to run because the local engine lacked the required runsc runtime. There were no reviewed build images or approved external cases and no authenticated author evidence. Discovery, durable state and task planning had separate gaps. This iteration added an explicit Docker Desktop policy for reviewed inputs, pinned build recipes, guided operations, task grouping, a subscription author and independent committed-state checks. [Worker assumptions](../engineering/repository-driver.md) matter when reproducing these results.

| Exercise | Measured outcome | Limits |
| --- | --- | --- |
| [C1 · jq and gojq](../engineering/pairs.md) | 33/42 strict matches. gojq rejected `--sort-keys` with exit 2. Shared and reversed scopes passed 18/18. A rebuilt length fault failed four checks in 24. | A first fault trial lacked two controls. The expanded trial kept that record and added the missing probes. |
| [C2 · httpbin and go-httpbin](../engineering/pairs.md) | Both returned 200. A scalar versus singleton array at `/body/args/tag` gave 17/18 strict matches. Reviewed normalization passed 18/18. Dropping a repeated value still failed two checks. | The strict reversed run reproduced the shape issue. No general HTTP compatibility claim. |
| [C3 · Linkding](../engineering/stateful-rehearsal.md) | 129 checks passed across three histories including nine browser sessions. Missing archive writes returned 204 and failed the committed-state rule. Replay repeated the failure. Shorter controls caught a wrong owner. | Removing all target readers produced 24 gaps and an inconclusive result. No claim about third-party effects. |
| [M1 · Node to Python](../engineering/rewrite-trials.md) | A signed-in Codex turn produced a standalone package. 38 scenarios, including ten held-out inputs, were grouped into 48 invocations with repeats per role. 144 checks passed on the candidate, export and a fresh Compare. | Argument and pipe behavior, SI units, selected rounding boundaries and version. Terminal modes, exact error and help rendering and extreme inputs remain outside scope. |
| [M2 · Linkding to Go](../engineering/rewrite-trials.md) | A second signed-in turn rewrote a partial Go service. The original operator file survived. The API and PostgreSQL trial passed 168 checks on the candidate, export and a fresh Compare. | A synthetic bookmark slice with two owners, one tag per bookmark and a pre-existing relationship. No real user authentication, UI rewrite, full Django database conversion, remote integrations or cutover. |

## Rewrite receipts

Both turns used `gpt-6.2-sol` with low reasoning effort and one permitted start each. No API key, hidden rule set or source checkout was supplied to the subscription author. The user authorized the subscription for these trials. Provider token counts and remaining allowance were unavailable. The original Go run correctly stayed inconclusive when the verifier could not canonicalize PostgreSQL journal tuples. After fixing serialization, a new local proposal submitted the identical file bytes with zero additional author starts. Verification included Go tests and fresh builds. Reference and destination jobs used separate filesystems and distinct offline images.

| SHA-256 | M1 | M2 |
| --- | --- | --- |
| Accepted and exported tree | `27d9b9887e1092b493df1f52a7c578ddc85b3fe8dcabbfd0d96c180ecfebbb42` | `e7a63c6d08bc7cd5625d5c7c3a900a2e3ba59b72e6a8ad37060bd402bd1757e8` |
| Accepted run | `348c022dcd6ccd01726cc49d86043d9d57dac79356ba345d11a102735d76d26f` | `f463738ac3858072466859c4359470869b818385bf35bf0216a56265975b4155` |
| Fresh export verification | `c59b078552e2844bc1f26282d606f757691165746f85f63641fdd1e0d99c74c6` | `6f08c4a93bc00355ccfa74bb82747032d071002061fae541fcc0dbdc428d8fbc` |
| Compare without agent state | `ec09e88b377226353f1e901c16539aeb163397816b045c452c5f0ed8dbe36e34` | `8471e0ce0ff22d4dc2aacd6cf26ad7f9067e728f3488e8e9776720779857f011` |
| Deliberate regression | `88bc2b760b0798b3acd67abe7c0874250e0c2ff9afd6e50a494e9bb9337f67fc` | `339434fd985a8d664772fade7957d9495b0c8199b264c361c99307d82c3d886e` |

The M1 partial repair trial changed rounding for 1337 bytes. Bisim observed `1.33 kB` instead of `1.34 kB`. A local resubmission of the original formatter passed and preserved the untouched file. The Go fault inverted the archive assignment. The observer flagged the archive commit on the first target and reported 24 violations and 18 downstream gaps across the histories. The unchanged Go output passed with zero gaps.

The [transfer](../engineering/repo-transfer.md) used an independent typed SQLite projection of the initial Linkding fixture. Two source tables were loaded in two chunks. The transfer resumed at chunk one after losing the acknowledgement. Reverse recovery replayed both later edits with zero losses. Transfer digest `2982b40b28633d75a4384bbac8745df83dd6fcef139d0c80327b2739c12508a9` covers the original trial. A clean installation exported a private kit and completed a second PostgreSQL rehearsal from its reconstructed seed. The boundary remained `77aad505671be6d6101b4d1179ef63c3949a33289148d0d5732054d6c6f31aa0`. The serving database in each M job was a clone of a freshly loaded, reconciled generation. T used an independent projection. The service wrote seven rows per history and target generation across create, update, archive, unarchive and delete. The observer captured the ordered table and action for each write.

## Actual external inputs

The [acquisition manifest](../../tests/qualification-inputs.json) contains all six full Git revisions. Each GitHub input was resolved, retrieved and checked against its Git tree. The installed wheel was run from a separate directory. Local copies reproduced the same materialized SHA-256 digests for 6/6 inputs. An omission is part of the separate repository pin. The materialized digest covers the files available to this Windows controller.

| Input | Revision prefix | Files | Materialized SHA-256 | Review |
| --- | --- | ---: | --- | --- |
| jq | 0ae0618c | 431 | `6e49e255bd67e86219b31149365bd6e31c8d50ecbd91feaf7c3710280a522b28` | Gitlink, link, private-file and archive exclusions |
| gojq | d12562d5 | 112 | `e7a145f6d680ec2c1354b9cb24252cc0e00b922c32f0f6fce0af4b206313e2ea` | Offline module inputs needed |
| httpbin | d6828c35 | 48 | `909a683a7598dae6fba39240314c502eeebdd2b547c963aea0fce21f66ce7fce` | Large requirements file hashed, parsing limited |
| go-httpbin | 8b1bc143 | 60 | `4d7de3893b5f16b911d698d88a3a7e8539961b5127ea660390b66b04b9bb7ad3` | Offline module inputs needed |
| Linkding | 33a9c58f | 441 | `ee415093ec5faf5e2e673b15bd8ed4a406b36f7c3a1328039f4e2d2fec6990b6` | Mixed manifests and withheld configuration |
| pretty-bytes-cli | d14fb2b0 | 9 | `732b110015f4f9bdb5927628f61bf73bd8ab8cb55cf6b71a6d6ff8f7820ace39` | Withheld npm settings, dependency resolution needs review |

The initial intake-only commands stopped at `review_profile_required`. They returned 80 discovery rows for C1, 247 for C2, 436 for C3, 7 for M1 and 434 for M2. These tentative matches and gaps are separate from the executed cases above.

## Reproduce intake

After [installation](../engineering/repositories.md), run the following from the trusted checkout. Set PACK to a new private file outside all repositories. A confirmation here permits public acquisition. An intake pack contains neither approval nor author authority.

```sh
python -m unittest discover -s tests -v
python -I scripts/qualification_pack.py --intake > "$PACK"
bisim repo qualify --case C1 --import "$PACK" --confirm --json
bisim repo qualify --case C2 --import "$PACK" --confirm --json
bisim repo qualify --case C3 --import "$PACK" --confirm --json
bisim repo qualify --case M1 --import "$PACK" --confirm --json
bisim repo qualify --case M2 --import "$PACK" --confirm --json
```

Generate a private working copy with `python -I scripts/qualification_pack.py --draft`. The optional `--identities FILE` supplies the reviewed driver and local image identities. Save it once before author access. Use `--revise-c2 PRIOR` for a separate policy review with the original challenges. Review every expected observation and add missing test identities, locks, mappings and adversarial cases. The generator contains test inputs only. Qualification against a completed Compare workspace requires a previously approved matching scope and an approval object containing `workspace` and `digest`. For Migrate, complete the author and reviewer steps in the ordinary service and also supply the accepted export's `delivery` ID. The [qualification command](../../tests/test_repo_qualify.py) verifies that export on a fresh run. It cannot grant a client or authorize a delivery.

## Gate evidence

Statuses apply to the exercised behaviors and profiles in this record. The final column identifies limits against the wider PRD. A local pass does not certify every requirement or establish independent validation.

| Gate | Status | Evidence and outstanding work |
| --- | --- | --- |
| G01 | Passed | [Partition timeout](../../tests/test_data_compare.py), [launch and expiry](../../tests/test_application.py), [repair](../../tests/test_repair.py), [actual-generation drift](../../tests/test_transfer_offline.py), [live readers](../../tests/test_data_readers_live.py) and [inventory](../../tests/test_inventory.py). Exercised PostgreSQL 17, explicit precision, schema changes, isolated copies and POSIX SQL modes. Native provider certification is separate. |
| G02 | Passed | [Broker tests](../../tests/test_repo_intake.py) and all six real inventories. Pinned manifest cursors resume inspection. A truncated recursive response triggers a bounded subtree walk. Exceeding the transfer or archive ceiling requires a smaller input or an authorized local copy. |
| G03 | Passed | [Component controls](../../tests/test_repo_intake.py) and the real mixed and oversized inputs above. Bounded hints do not certify buildability. |
| G04 | Passed for reviewed desktop trials | [Isolation tests](../../tests/test_repository_driver.py) and actual offline workloads. Shared Linux VM kernel. Independent isolation qualification for hostile projects remains open. |
| G05 | Passed for exercised profiles | [Protocol](../../tests/test_repo_driver.py), CLI, HTTP, browser and independent SQL jobs. Arbitrary multi-service topology and every adapter under load remain unqualified. |
| G06 | Passed | [Pair results](../engineering/pairs.md) include strict, reversed, compatible, injected-fault and replay checks. Reproducing a real regression is a successful verifier test. |
| G07 | Passed for guided scope | [Editor](../engineering/guided.md), [discovery](../../tests/test_repo_discover.py), source-only captures and withheld examples. Independent completeness, automatic discovery precision and generic workflow recording are unmeasured. |
| G08 | Passed for declared stores | [Combined tests](../../tests/test_repo_combined.py) and [real readers](../engineering/stateful-rehearsal.md). Snapshots share a boundary within each database. No atomic cutoff across unrelated stores or complete event history for arbitrary queues. |
| G09 | Passed for tested faults | [Browser and SQLite evidence](../engineering/stateful-rehearsal.md), focused five-step controls and [reduction](../../tests/test_repo_evaluate.py). The report identifies the first observed difference. Root cause requires investigation. |
| G10 | Passed for both rewrite shapes | [Task planning](../../tests/test_repo_planning.py) and [blank and partial rewrites](../engineering/rewrite-trials.md). The operator defines semantics, scope and component dispositions. Owner separation relies on the local operator. |
| G11 | Passed for Codex | [Subscription protocol](../../tests/test_repo_codex.py), two live turns, local repair and [task boundaries](../../tests/test_repo_policy.py). No authenticated Claude trial or provider billing measurement. |
| G12 | Passed for scoped outputs | Exact export checks and agent-free Compare receipts above. New jobs used the same machine. No separate operator, second physical host or distribution clearance. |
| G13 | Passed for the synthetic slice | [Transfer and recovery](../../tests/test_repo_transfer.py), application journal, interrupted backfill, later edits and independent kit replay. Additional consumers, full source schema, production privileges and cutover remain outside scope. |
| G14 | Untested | Reserved for independent unseen projects and a second operator. No generalization or adoption estimate. |
| G15 | Passed locally | [Parity record](../engineering/pairs.md), [browser checks](../../viewer/tests/repo.spec.mjs), [CI](../../.github/workflows/ci.yml) and [manual workflow](../../.github/workflows/repository-qualification.yml). External release review and dispatch remain pending. |

## Local verification and platform matrix

- Windows x64, Python 3.12, Node 24, Docker Desktop Linux and Chromium. The default Python suite ran 511 tests with 464 passes and 47 skips. A separate overlapping repository suite with PostgreSQL enabled ran 65 tests with 64 passes and one skip. The viewer passed 43 tests with four opt-in skips.
- Local wheel `0.2.0` SHA-256 `957bb11185f272a60e7fe3d4de0dcb5804a7ea8a629c0e8279e471bb19627f22`. Viewer script SHA-256 `1b7459ebca9d47c593684903d0a5645add1e102bdde846577ef2c37d0cc79690`. The wheel passed the 104-file privacy check. Installation into a new environment passed dependency checks. The repository and agent extras alone correctly left PostgreSQL unavailable. Adding the pinned PostgreSQL driver enabled recovery and the service draft. The installed controller repeated the M1 comparison with digest `6fdf3d3d602644fab9f797ef7d230448648d8c5d55c89a4b4e2795a4457ef8b9`.
- Trials pinned controller copies for the lifetime of each approval. The receipts span revisions as the engine evolved. C1–C3 decisions were also re-evaluated from their observations. No claim that every trial ran against a single final build. Requalification is required for a release.
- Microsoft Defender reported no threats in the selected upstream trees, generated projects, scanned binaries and dependency artifacts. npm verified 54 registry signatures and three attestations. The Go module checksum and Python wheel digests were checked. These checks cannot guarantee the absence of malware in every artifact or layer.
- The [historical acceptance record](acceptance.md) has separate denominators. Local fault controls do not count toward an independent study. Release metadata, notices, prior Git identities and publication require separate review. No protected workflow, deployment or production migration was started.
