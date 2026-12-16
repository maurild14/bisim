# Repository automation results

Local development trials on Windows and Docker Desktop with Linux containers. The public inputs were fetched by the controller at fixed commits. Jobs used disposable copies, synthetic inputs and reviewed images. These results cover successive development builds. Changes to the controller require new approvals. They do not qualify every workload or replace the [existing external gates](repository-results.md).

## Public repositories

| Trial | Observed result | Boundary |
| --- | --- | --- |
| Compare [is-number](https://github.com/jonschlinkert/is-number/tree/98e8ff1da1a89f93d1397a24d7413ed15421c139) and [fast-isnumeric](https://github.com/plotly/fast-isnumeric/tree/cfbfde259a7863d15c971586f171b0f192c020c0) | 54 of 54 checks matched | Two distinct JavaScript projects with related implementations. Only strings through the adapter. |
| Migrate is-number to C11 from an empty destination | A deliberate rejection of zero failed the fourth control step. Corrected candidate and exported copy each matched 54 of 54 checks. | Single string input and boolean output. Unicode whitespace, native JavaScript types and all numeric edge cases remain open. |
| Migrate [is-absolute-url](https://github.com/sindresorhus/is-absolute-url/tree/5fc796fd8b7d320d7304e15e8151120b6b987e16) to Python from an empty destination | An overly permissive protocol check failed a held-out input. After clarification of the HTTP(S) default, the revised implementation and its delivery each matched 54 of 54 checks. A repeat with the installed catalog produced the same four files. | Default options and strings only. Other options and all URL syntax remain outside this comparison. |

The 54 checks represent exit code, stderr and stdout for 18 synthetic strings in three groups. Only six strings were held out of the brief. The public examples evolved between builds. A separate coding agent wrote the candidates from scoped briefs. The operator reviewed the submissions and used the CLI task bridge. This exercised real application execution, comparison and delivery. It did not test unattended paid client launches. No public run established whole-project equivalence. Both migrations returned exit 2 for the project gate. Inventory omissions stayed visible.

The C export was compiled in a separate GCC 14 container with Make. Its tests passed. Outside the build directory the executable returned true for zero and false for numeric overflow. In a separate Python 3.12 environment with setuptools available, an offline install built a wheel. Three unit tests passed. The installed command accepted an HTTPS example and rejected another scheme outside the project. Neither container required Bisim or the original repository. Review licensing, packaging, tests and target runtime requirements before distribution.

### Additional differential checks

Independent containers invoked the pinned JavaScript functions with Node 24 and the exported functions with GCC 14 and Python 3.12. Original and candidate received these same deterministic sequences in separate jobs. All 16,118 numeric classifications and 864 URL classifications agreed. Counts include repetitions. This was an additional function-level comparison outside the controller and did not expand an approved scope.

```python
from itertools import product

numbers = [
    "".join(chars)
    for length in range(5)
    for chars in product("0.1eE+-x9 a", repeat=length)
]
numbers += [
    "0xFF", "0o77", "0b10001", "1e309", "1e-405", "-Infinity", "Nan",
    "1e+120", "0.0000", "   34\t", "-0x1", "+1.00", "1" * 400,
]
urls = [
    prefix + scheme + suffix
    for prefix in ("", " ", "\t", "\n")
    for scheme in (
        "http", "hTTp", "HTTPS", "https", "HttPs", "http+v1", "file", "mailto",
        "custom", "c", "x.", "data", "ftp", "1", "//http", "httPss", "h ttp", "",
    )
    for suffix in (
        ":", ":/a", "://", "://EXAMPLE.COM", ":\\path", "::", "", ": abc", " :", "/", "//", ":\n",
    )
]
```

### Repeat the public inputs

To repeat Compare, prepare the reviewed dependency image from the trusted checkout using a shell with stdin redirection. The build downloads a pinned package, checks its SHA-512 and installs it offline with lifecycle scripts disabled. Subsequent jobs have no registry access. Review image contents before approving execution.

```sh
docker build -t bisim-numeric:trial - < runtime/toolchains/Numeric.Dockerfile
python -I scripts/workbench.py --catalog --target-image bisim-numeric:trial open --mode compare --source https://github.com/jonschlinkert/is-number/commit/98e8ff1da1a89f93d1397a24d7413ed15421c139 --target https://github.com/plotly/fast-isnumeric/commit/cfbfde259a7863d15c971586f171b0f192c020c0 --fetch --auto --json
```

Continue with [capture and approval](../engineering/automation.md) using the same launcher options. For C, use the first URL as source with `--mode migrate --language c` and the stock catalog. An independent author can produce different results.

## Real isolated controls

- The generated JavaScript to Python shipping comparison tested 99, 100 and 101. The implementation with a strict threshold failed at 100. Eight of nine checks agreed.
- Two Python services returned 204. The SQLite reader found the middle task still present on the candidate. The generated comparison reported a regression.
- [Database rehearsals](../engineering/repo-transfer.md) used synthetic data. Two related tables, four rows and two edits moved from SQLite to SQLite and PostgreSQL 17 with zero lost edits on recovery. Changing only the delivered column type stopped PostgreSQL setup.
- A combined HTTP comparison started two fresh source generations, a clean target and a migrated generation per case. All three deletes passed the correct implementation, including six history checks. A candidate that deleted another owner's record failed at commit while its responses matched. Recovery was unavailable before acceptance. The accepted control recovered with zero lost edits.
- A separate Migrate run started with an empty Python destination and a local synthetic HTTP service using SQLite. The author received the selected owner and 204 response as an explicit clarification. The resulting PostgreSQL 17 service and its exact export each matched 21 of 21 checks. Project CI returned 2. Both edits were recoverable. In an independent environment the delivered schema installed on an empty database. Four package tests passed. A live request to the exported service returned 200, two deletes for item 42 returned 204 and a separate SQL query confirmed that the other owner and neighboring item remained intact. This single-owner example has no authentication. Later changes add bounded status and synthetic key examples to the brief.
- A real Chromium counter comparison detected both changed values after one and two clicks. Four of six checks agreed. The [toolchain record](../engineering/toolchains.md) distinguishes 14 real small program launches from 196 planned language pairs. Most frameworks and language pairs have no migration evidence.

## Permanent audit controls

The final local Python discovery run passed 511 tests and skipped 55. Viewer Playwright passed 45 and skipped four. Opt-in worker checks ran separately during development, including the new blank PostgreSQL migration and exact export replay. These suites overlap. The viewer build, installed package dependency check, Ruff, documentation links and configured privacy marker scan passed.

The following suites adapt the diagnostic scripts from the review of `23d24a4`. Protocol doubles exercise failure paths in isolation. The application and database observations above came from actual executions.

| Diagnostics | Findings | Regression coverage |
| --- | --- | --- |
| A1–A4 | S3, S6, R1, R5 | [Decisions](../../tests/test_repo_decisions.py) covers replay CI and JUnit, retired components, stale badges and revoked acceptance after rechecking unchanged bytes. |
| A5–A7 | S5, S7–S9, R4 | [Decisions](../../tests/test_repo_decisions.py) covers timeouts, interruption, engine drift and uneven trees. [Viewer](../../viewer/tests/repo.spec.mjs) checks independent pagination. [Checkpointing](../../bisim/repo_results.py) separates durable progress and decision construction from orchestration. |
| A8–A10 | S1, S2, R6, R7 | [Effects](../../tests/test_repo_effects.py) checks the HTTP observer, tagged values, duplicate stimuli and missing committed effects. [Worker](../../tests/test_repo_driver.py) checks the pre-invocation barrier. |
| A11–A12 | S4, R2, R3 | [Combined checks](../../tests/test_repo_combined.py) cover invalid starts, identity, prior and final values and duplicates despite an unrelated gap. |
| Delivered DDL and recovery | R8, R9 | [Combined checks](../../tests/test_repo_combined.py), [automatic transfers](../../tests/test_repo_mapping.py) and [end-to-end move](../../tests/test_repo_auto_combined.py) cover schema drift and acceptance before kit export. |
| Shipping and deletion | Additional examples | [Automatic setup](../../tests/test_repo_auto.py) and [persistence](../../tests/test_repo_effects.py) include optional real worker runs. |

Follow the [local checks](../../CONTRIBUTING.md#local-checks). Enable `BISIM_REPO_AUTO_E2E=1` for shipping, `BISIM_REPO_SQLITE_E2E=1` for deletion and `BISIM_TRANSFER_E2E=1` for PostgreSQL. The combined service needs `BISIM_COMBINED_E2E=1` and its [prepared application image](../engineering/repo-transfer.md). Check the selected isolation mode and image identities first. Keep optional client sessions disabled unless specifically authorized.

The [manual qualification workflow](../../.github/workflows/repository-qualification.yml) includes mapping and schema tests in the PostgreSQL group. Enable `application_controls` on a disposable runsc worker prepared with reviewed Node 24 slim, Python 3.12 slim, PostgreSQL 17 and `bisim-psycopg:trial` images. The workflow also needs the existing independent operator pack. These local results do not attest to a hosted workflow run.
