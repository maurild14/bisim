# Compare and Migrate qualification record

**15 December 2026 · Engineering preview based on `04f13f2`**. The [requirements](repository-migration-prd.md) are cumulative. An implemented interface is not a qualified profile. Windows x64 controlled these runs. The historical pilot, database and selected filesystem checks used Linux containers. The public application worker check returned `runsc_required`. No public application, dependency script or repository-supplied build ran.

| Question | Current evidence |
| --- | --- |
| Engineering implemented | [Compare and Migrate](../engineering/repositories.md) share a local service, pinned inputs, a [worker protocol](../engineering/repository-driver.md), rule evaluation, scoped author tasks and export checks. The [offline data path](../engineering/repo-transfer.md) is separate. G07, G08 and G10 have known implementation gaps. |
| Qualified for the listed profiles | Six pinned inputs passed passive acquisition. No external application profile has completed qualification. The operational prerequisites and missing controls are listed by gate below. |
| Independently validated | No external study, operator sign-off, signed-in author run or second-person installation. |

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

All five public qualification commands stopped at `review_profile_required` with exit 2. They produced 80 discovery rows for C1, 247 for C2, 436 for C3, 7 for M1 and 434 for M2. These include tentative matches and gaps. They do not count as independent operations. The separate draft pack has 66 cases, including 38 for M1 with ten generated holdouts. No draft has owner approval. **0/6 builds, 0/5 completed external trials, 0 accepted external deliveries.** No predicted differences were promoted to observations.

These fields are from the public C2 result. Paths, identifiers and inventory details are omitted.

```json
{"schema":"qualification-result/v1","state":"needs-input","reason":"review_profile_required","verdict":null,"coverage":{"complete":false,"hypotheses":247}}
```

## Reproduce the checks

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

Statuses cover the full gate. A failed engineering target may have passing subtests. Blocked gates still require their named external evidence.

| Gate | Status | Evidence and outstanding work |
| --- | --- | --- |
| G01 | Passed | [Partition timeout](../../tests/test_data_compare.py), [launch and expiry](../../tests/test_application.py), [repair](../../tests/test_repair.py), [actual-generation drift](../../tests/test_transfer_offline.py), [live readers](../../tests/test_data_readers_live.py) and [inventory](../../tests/test_inventory.py). Exercised PostgreSQL 17, explicit precision, schema changes, isolated copies and POSIX SQL modes. Native provider certification is separate. |
| G02 | Passed | [Broker tests](../../tests/test_repo_intake.py) and all six real inventories. Pinned manifest cursors resume inspection. A truncated recursive response triggers a bounded subtree walk. Exceeding the transfer or archive ceiling requires a smaller input or an authorized local copy. |
| G03 | Passed | [Component controls](../../tests/test_repo_intake.py) and the real mixed and oversized inputs above. Bounded hints do not certify buildability. |
| G04 | Blocked | [Worker tests](../../tests/test_repository_driver.py) and real refusal before provisioning. Requires reviewed Linux isolation, pinned toolchains, prepared offline dependencies and resource enforcement trials. Dependency preparation is operator-managed. |
| G05 | Blocked | [Independent stdio simulator](../../tests/test_repo_driver.py) exercises generation fencing, negotiation, cleanup and malformed replies. Six channel adapters exist. Live workload conformance and multi-service topology remain open. |
| G06 | Blocked | [Test-only recipes](../../scripts/qualification_pack.py) and C1/C2 pins above. Neither pair was built. Real discrepancies, swap, changed code and repaired controls remain untested. |
| G07 | Failed | [Discovery](../../tests/test_repo_discover.py) covers passive hints, local references, claims and semantic recordings. No complete live guided recording trial, owner-sealed discovery precision or independent challenge validation. |
| G08 | Failed | [Composite evaluation](../../tests/test_repo_evaluate.py), [committed-value control](../../tests/test_repo_compare.py) and SQLite observer. A shared multi-store cutoff, full change history and an independent PostgreSQL application observer remain missing. |
| G09 | Blocked | [Replay and difference tests](../../tests/test_repo_compare.py) and [prefix reduction](../../tests/test_repo_evaluate.py). C3 browser, two owners, live archive omission and second fault remain open. No causal attribution. |
| G10 | Failed | [Blank and partial task tests](../../tests/test_repo_migrate.py). Static suggestions, explicit ordered file tasks and local retirement review are supported. Complete inferred work orders, independent owner identity and automated cycle grouping remain open. |
| G11 | Blocked | [Task isolation and MCP](../../tests/test_repo_policy.py), [manual exchange](../../tests/test_repo_migrate.py) and native session adapter. Real signed-in Codex and Claude Code trials, costs, authenticated author output and provider recovery remain open. |
| G12 | Blocked | [Export and retest controls](../../tests/test_repo_migrate.py) cover synthetic proposals and simulated observations. A real install of the exact M1/M2 outputs on a second worker is outstanding. |
| G13 | Blocked | [Offline transfer](../../tests/test_repo_transfer.py) exercised SQLite and PostgreSQL 17, independent data controls, interruptions and recovery. M2 requires the actual Go application, independent consumer, protected-owner tests, imported generation and reverified bundle. |
| G14 | Untested | No independent evaluator has sealed three additional projects after freeze. U1 has no denominator for precision yet. Help, time, adoption and customer value remain unmeasured. |
| G15 | Blocked | [CLI and MCP policy checks](../../tests/test_repo_policy.py), [viewer tests](../../viewer/tests/repo.spec.mjs), [hermetic CI](../../.github/workflows/ci.yml) and [manual qualification job](../../.github/workflows/repository-qualification.yml). External release checks, independent fault study and publication review remain open. |

## Local verification and platform matrix

The version number of the local preview wheel remains `0.2.0`. PRD 0.6 identifies the requirements. The checked wheel's SHA-256 is `51b45be8d5b3a3711a959aa1b9f1aeedc396172cc793a49d047499142ece9dec`. Its 87 Python modules and JSON schemas matched the workspace byte for byte. Build and install from the trusted checkout to reproduce the preview. The separately administered Linux driver and offline toolchains are outside the wheel.

| Environment | Checks and observations |
| --- | --- |
| Windows 11 AMD64, Python 3.12.10, Node 24.13 | Full clone at `04f13f2` with local changes. See [local checks](../../CONTRIBUTING.md#local-checks). The unmodified baseline ran 415 tests in a restricted environment with 27 errors, one failure and 43 skips. Windows link permissions affected this run. The final regression run used normal temporary file permissions. |
| Windows controller, Linux Docker and Chromium | 82 test executions passed across pilot, harness, parity, recovery, advisory, Python store, migration, shared, reproduction and live readers. These opt-in suites overlap the default run. PostgreSQL, MySQL and MongoDB reader checks used synthetic inputs. |
| Linux database workers | Eight PostgreSQL 17 offline tests, six incremental PostgreSQL 18 tests and eight new offline-transfer tests passed in their respective suites. Extra constraints and missing indexes block admission. The offline controls cover interrupted writes, ownership, stale checkpoints, recovery and a fault confined to imported data. |
| Linux filesystem controls | Eleven of thirteen selected checks passed in the trusted Python 3.14.11 image, including executable SQL modes. Missing Git and YAML support limited that image. No general Linux installation claim. |
| Chromium viewer | The default run passed 36 and skipped four live tests. A separate live run passed all four. Five repository scenarios include one additional migration handoff, for 41 distinct tests across these runs. Repository browser scenarios substitute the native picker and worker observations. |
| Codex and Claude Code binaries | With temporary homes and local scripted responses, four native client scenarios, one model-server control, five repair-provider checks, four repair end-to-end tests and one project installation check passed across runs. Claude's multi-turn test first failed discovery, then a Git read. Its isolated retry passed. No provider account or billed model participated. |
| Release checks | The wheel scan covered 101 files. The workspace scan covered 314 tracked files and a separate check covered 50 untracked files. No configured markers were detected in those files. The separate history scan flagged two configured identities and 126 commits. Hold publication for private review. No history was rewritten. |

Intermittent Git reads failed during concurrent suites. Another run caught a schema export changing during testing. The final run, including the approved delivery recheck, completed **486 tests with 440 passes, 46 skips and no failures**. Run the full suite with `python -m unittest discover -s tests -v` from a trusted clone. Use the [opt-in commands](../../CONTRIBUTING.md#test-the-viewer) for platform-specific coverage. No internal run adds to the external numerator.

The clean installation passed `pip check` and served the bundled viewer and authenticated API from outside the checkout. The verified viewer script had SHA-256 `586f110003792fa00c0de0a56f01c0440e0d92a8957100abc99b69754ecaa7cf`. The installed CLI resumed jq's inventory with two pages of 100 files each and proposed one unapproved Python task for pretty-bytes-cli. All five repository browser scenarios passed again on the final bundle.

## Qualification limits

The historical [A1–A8 and X1–X12 record](acceptance.md) retains its own scope. The authenticated client tests for this initiative have no results. Local scripted model endpoints, generated fixtures and internal X11 fault controls have zero weight toward external adoption. The internal study detected 30/30 seeded faults including 25/25 critical faults and passed 100/100 clean controls. Independent external counts are 0/30 faults exercised, 0/100 controls exercised and 0/10 operators studied. External CPU, peak memory, scratch, source load, wall time and client spend remain unknown.

The protected manual job requires an independently administered, disposable runner with preinstalled locked dependencies, a local reviewed worker and a private pack. No workflow was dispatched. No branch protection, release, production database or external routing changed. New support claims require fresh evidence and separate publication approval.
