# Typed library and operation trials

Use the automatic library profile for a reviewed, dependency-free JavaScript package with one default export. The [controller](../../bisim/auto_library.py) selects the public entry from the root manifest, checks the declared dependencies, mines tests and declarations, and observes the real function. It never imports the input on the host. Missing runtime dependencies require a prepared profile. These trials exercised Windows with Docker Desktop 29.8.1, preloaded [digest-pinned Node 24 and Python 3.12 images](../../bisim/repo_images.py), fresh isolated containers and no registry access.

## What the controller checks

- Two original generations receive the same typed inputs. A changed answer blocks learning. Synthetic development examples are visible to the author. Source literals and proposed calls are separate from private seed-derived challenges. Captured expectations, adapter identity and the source digest bind the ledger. Additional calls extend the ledger after fresh captures.
- Each side sees only its own code and inputs. Calls in one generation share a process, so the profile assumes a pure function. Results distinguish missing return, null, strings, booleans, safe integers, large integer tags, binary tags, arrays, objects and mapped exception categories. Exact decimal interchange with JavaScript, object key order and implementation-specific error messages remain outside this scope.
- Every candidate runs twice. The controller keeps the shortest reproduced failure in the generated set per class. Undisclosed inputs and arbitrary outputs are withheld. No post-hoc case deletion is allowed. A sealed-only failure can remain unresolved. The built-in sensitivity check compares observed answers to counterfactual outputs for identity, constant, option removal and swallowed errors. The separate trial below actually executes faulty packages.
- Python targets provide `rewrite.invoke(value, options=None)` in `rewrite/__init__.py`. Byte arrays map to bytes, TypeError to TypeError, Error to RuntimeError and RangeError to ValueError. The controller creates a pure wheel with no author-controlled build hooks. TypeScript targets provide one erasable `index.ts` default export with no imports. The generated Node package strips types on load. Each delivery includes the candidate tree, evidence summary, instructions and root license or notice files. Install in a fresh environment and run the commands in `INSTALL.txt`.
- The [worker](../../bisim/auto_library_worker.py) installs the actual wheel or npm package offline in a new disposable filesystem and exercises the public import outside the package. No reference checkout is present. The repeated final check includes new sampled inputs first captured against fresh originals. Missing documentation, candidate test files, notices or a failed retest prevent verified delivery.

The profile is limited to 512 files and 512 KiB per tree. It uses heuristic source mining, a limited Python import policy and finite mutation controls. A package passing the suite can still contain untested behavior. The checks cannot establish complete source independence against deliberately deceptive code. Upstream development suites remain unexecuted. The runner requires independent security review before use with untrusted remote inputs.

The final repeat ran the candidate Python unittest and Node test files in separate containers during comparison and installation. These tests receive no controller cases. One attempt stopped when ongoing engine edits invalidated capture. With a fixed engine copy, all three packages and seven fault controls produced the outcomes below. The repeat report digest was `45025f8bdfe22a213fef82dd2656419245d58426ed4421803539abce1c8b5d10`.

## Reproduce the external controls

From the checkout, install the current package with repository extras and provision the pinned images as described in [worker setup](automation.md). Review the two public pins in the [external evaluator](../../scripts/auto_library_benchmark.py) and the handwritten [controls](../../scripts/auto_library_trial.py) first. Use a new private directory outside the repository. The opt-in command fetches those public pins and runs them in offline containers. Add `--desktop` only for reviewed fixtures in Docker Desktop. The default requires runsc.

```sh
python -m scripts.auto_library_trial PRIVATE_DIRECTORY --confirm
```

This creates the private manifest before fetching or running any source. Keep that directory private and purge it after the exercise. Subsequent runs with the same manifest reuse the holdout. The controller independently samples fresh challenges on each run. The benchmark is new. It does not claim access to the historical 78 strings. There were no model starts or paid provider requests in this exercise. All positive and faulty controls were handwritten, so this experiment cannot establish automatic authorship, review, repair or independent blind qualification.

### A02 and A04 results

The first trial and two repeats agreed on both Python controls and all six mutants. Both repeats also measured the historical 18 public smoke arguments and the TypeScript target. The worker changed during development, including proxy isolation and journaling updates. These are regression runs across revisions. The release gate requiring a frozen engine and independent operators remains open. Counts are calls with a mismatch. The same call can exercise more than one obligation.

| Candidate fault | Old smoke differences out of 18 | Typed differences |
| --- | ---: | ---: |
| URL accepts literal path space | 0 | 17 / 197 |
| URL ignores optional mode | 0 | 30 / 197 |
| URL returns false for numeric input | 0 | 6 / 197 |
| Newline identity | 0 | 60 / 139 |
| Newline deletes every ending | 0 | 36 / 139 |
| Newline trims unrelated trailing whitespace | 2 | 58 / 139 |
| TypeScript wrong binary delimiter | Unmeasured | 27 / 139 |

| Positive package | Frozen calls | Private subset | Additional fresh calls | Separate installed holdout | Mismatches |
| --- | ---: | ---: | ---: | ---: | ---: |
| [URL](https://github.com/sindresorhus/is-url-superb/commit/9a3d124e5513af792aa46174bf7ab17fcc10b91e) to Python | 197 | 140 | 35 | 143 | 0 |
| [Newline](https://github.com/sindresorhus/strip-final-newline/commit/4e80ba16dc381d4b86f5fb686cf66805d83a9c12) to Python | 139 | 92 | 23 | 25 | 0 |
| Newline to TypeScript | 139 | 92 | 23 | Unmeasured | 0 |

The URL holdout contained 102 distinct strings, 36 option calls and five invalid-type calls. The newline holdout contained 12 text and 13 binary calls. Its generated suite included 61 binary calls. The frozen external manifest SHA-256 was `7a4da395077830155083f8d53509e35a03ec58738f6d4a950a938a7290888d2d`. The second local report's canonical digest was `eb28932eaa7ce8fbdefee2266baf59a8ad400a6b04e72e0804f44f9f0c43e67c`. These identify a local trial only. Replaying with fresh seeds changes artifact hashes.

## Operation comparisons

For supported CLI, HTTP and browser profiles [automatic Compare](../../bisim/auto_operations.py) uses the existing isolated driver and v3 evidence rules. It first learns from two disposable originals, then runs fresh originals and the target against the frozen observations. It counts effective inputs separately from assertions. It does not issue migrations or packages for those profiles.

The [boundary test](../../tests/test_auto_operations.py) ran C and C# in Docker Desktop with two workers. At 11, 12 and 13 units the strict-discount mutant diverged only at 12. The original returned 90 and the mutant returned 100. The inclusive control passed all nine checks. The first launch used a stale installed driver dependency and blocked. The checkout rerun completed both cases in 126 seconds. Set `BISIM_BOUNDARY_E2E=1`, `BISIM_REPO_WORKERS=2` and the appropriate reviewed isolation profile before the opt-in test. Use a clean installation matching the checkout because the driver runs Python in isolated mode.

The [existing toolchain suite](../../tests/test_repo_toolchains.py) launched all 14 language fixtures and one HTTP fixture in 98.7 seconds on that worker. The 196 source and target combinations remain planning configurations. To reproduce the launch checks with reviewed local images, set `BISIM_TOOLCHAIN_E2E=all` before the third command.

```sh
python -m unittest discover -s tests -p test_auto_operations.py -v
python -m unittest discover -s tests -p test_auto_library.py -v
python -m unittest discover -s tests -p test_repo_toolchains.py -v
```

Ordinary tests run without Docker, public repositories or model connections. The HTTP and browser fixtures in this test exercise automatic orchestration with a deterministic observation double. They are separate from native browser and database qualification.
