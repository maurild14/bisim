# Compare a real bookmark service

This [C3 recipe](../../scripts/qualify_state.py) runs the pinned [Linkding source](https://github.com/sissbruecker/linkding/tree/33a9c58f57225a81d820ebd47bae653264fcbc59) in independent offline containers. It checks the API, the server-rendered UI and persisted SQLite rows. It uses two fabricated owners and one synthetic URL. Keep the private work directory outside every checkout. No running Linkding instance or cloud account is needed.

## Prepare the images

Install the current [Bisim checkout](repositories.md) with its repository and agent extras. Start from that trusted root. Use a local Linux Docker engine on x86-64 and review the [worker requirements](repository-driver.md). The PowerShell commands below select the optional Docker Desktop policy. The default policy requires a reviewed `runsc` installation. Use the Desktop option only if the project and its pinned dependencies have been reviewed for local testing. Docker Desktop containers share the Linux VM kernel. Use a test environment free of sensitive workloads and proxy credentials. Both modes run without egress or host bind mounts in the workload.

```powershell
$trial = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ("bisim-state-" + [guid]::NewGuid()))
$src = Join-Path $trial.FullName 'source'
python -I scripts/qualify_state.py $src --fetch
if ($LASTEXITCODE) { throw "Input verification failed" }
python -I scripts/state_images.py "$src/uv.lock"
if ($LASTEXITCODE) { throw "Runtime preparation failed" }
python -I scripts/state_images.py "$src/uv.lock" --observer
if ($LASTEXITCODE) { throw "Observer preparation failed" }
```

The [image preparation script](../../scripts/state_images.py) uses the reviewed lock digest, Python 3.15 and Microsoft's Python Playwright image. It requests package metadata from PyPI, rejects yanked versions and reported vulnerabilities, and checks wheel bytes against the lock and PyPI digests. The browser uses one separately pinned Python 3.12 wheel for the same greenlet version. Each image build receives only the verified wheels, generated requirements and a trusted Dockerfile. Installation runs offline. The application image excludes uWSGI and Supervisor because the trial starts Django's local HTTP server directly. Image preparation writes local tags `bisim-state:1` and `bisim-browser:1`. Review the resulting image IDs and dependency list before proceeding. Integrity checks cannot rule out malicious code.

## Run the comparison

```powershell
$env:BISIM_STATE_HOME = Join-Path $trial.FullName 'private'
$env:BISIM_REPO_DRIVER = Join-Path $trial.FullName 'driver.py'
Copy-Item scripts/repository_driver.py $env:BISIM_REPO_DRIVER
$env:BISIM_REPO_RELEASE = (Get-FileHash $env:BISIM_REPO_DRIVER).Hash.ToLowerInvariant()
$env:BISIM_STATE_IMAGE = docker image inspect bisim-state:1 --format '{{.Id}}'
$env:BISIM_OBSERVER_IMAGE = docker image inspect bisim-browser:1 --format '{{.Id}}'
$env:BISIM_REPO_ISOLATION = 'desktop'
python -I scripts/qualify_state.py $src "$trial/clean"
python -I scripts/qualify_state.py $src "$trial/lost" --scenario lost --api-only
python -I scripts/qualify_state.py $src "$trial/controls" --scenario focused --api-only
```

Starting a trial authorizes that bounded synthetic comparison. It creates a new candidate directory, runs the public service through profile, plan, doctor, source capture, scoped approval and comparison, then repeats detected archive defects on fresh generations. Each worker runs Django migrations, starts on loopback and creates its own fixture. The reference is verified twice for each case before approval and twice again during comparison. The challenge varies the title and includes Unicode. The trial exercises creation, duplicate submission, listing, denial of a second owner's write, archive, archived listing, unarchive and deletion. The clean run also signs in through Chromium, archives from the real page and reads the archived title and available action. Browser coverage is limited to server-rendered forms. The optional frontend asset pipeline, remote integrations and production deployment are outside this trial.

The lower-level `focused` option takes a shorter path through the real worker and evaluator. It freezes the five-step sequence through the archive write, runs a fresh pair of source observations and checks each candidate separately. This repeats the lost-write discrepancy on a shorter sequence and adds the wrong-owner and missing-reader controls. Use `--scenario owner` or `--scenario missing` with separate new output directories for complete service runs instead.

| Scenario | Required observation |
| --- | --- |
| Clean | The archived row changes, its tag remains attached, and the other owner's bookmark stays unchanged. |
| Lost write | A disposable copy still returns HTTP 204. Alice's stored archive flag is false at `/bookmarks/0/4`. |
| Wrong owner | A different mutation changes both owners' rows. Bob's flag changes at `/bookmarks/1/4`. |
| Missing reader | Removing both independent candidate readers makes the result inconclusive. |

The outer script returns success when the expected outcome is observed, including an expected regression. Inspect `run.json` and `replay.json` in a failed candidate's trial directory for the underlying verdict and evidence. Keep the files private. For example, open the lost-write result in the local viewer with the following commands.

```powershell
$report = Get-Content "$trial/lost/run.json" -Raw | ConvertFrom-Json
bisim repo show $report.id
bisim repo view $report.id
```

## Reuse the contract

The `source(image)` and `scope(browser=False)` helpers expose the API-only source profile and logical cases for a separate migration trial. The `write_seed(path)` helper writes an independent synthetic projection with the protected bookmark and tag edge. It refuses an existing file. This projection contains no login data. It covers one historical bookmark and one tag, so a transfer study needs additional history. The SQL reader checks both the bookmark and edge tables after every action. It does not certify the absence of transient writes between checkpoints.

For a hermetic check of the recipes, run `python -m unittest discover -s tests -p test_state_rehearsal.py -v`. These unit tests use no public code and earn no external coverage.

## Measured trial on 15 December 2026

The Windows controller verified 441 files from revision `33a9c58f57225a81d820ebd47bae653264fcbc59` with materialized SHA-256 `ee415093ec5faf5e2e673b15bd8ed4a406b36f7c3a1328039f4e2d2fec6990b6`. The reviewed image build checked 24 application wheels and two browser wheels. A separate Windows Defender scan reported no threats in the acquired source and those wheel files. The Docker Desktop Linux trial used frozen driver SHA-256 `74bf95a7b08a72b176b48c4c8d2879fe9f0ffeb84ee6be66c4603b647497149a` and application image ID `sha256:4ce41f06991813f2d5a49cae7c12d4e0e3f10e682d55bc6bd0157c33fda97ee8`. Browser checks used observer image ID `sha256:dcdf71c6f5eabd01fa7784c1729f8fe80bff750a55f60dbfd55392ac14c500ac`. The API-only fault checks used the existing trusted observer image ID `sha256:d1489df78fe86a4d9a29c0760401383b4c1a420c2541d38ad28710ecef2e2cf9`.

| Trial | Decision SHA-256 | Observations |
| --- | --- | --- |
| Clean | `5589c5d6ddda0aeae497e2464beec8c40adb79307c5979b7bbb06bcb65b01291` | Pass across 129 checks including three browser cases. No evidence gaps. |
| Lost archive write | `c589a705e62362e3fbfbfa87579b6a06d36c1ab3d3be4297b0d1fb9d5303b036` | Regression across 120 checks. All nine archive responses returned 204. Alice's flag stayed false. Nine expected downstream fields were unavailable because the archived result had no row. |
| Fresh replay | `9b32869e3114fc8ce97023fe426085b4be41184e72450aeab746970600cc9224` | Same committed discrepancy across 40 checks on the selected case, with three unavailable downstream fields. Generation and reset receipts were distinct from the first run. |

The focused worker checks repeated the lost-write regression at `/bookmarks/0/4` and caught the cross-owner mutation at `/bookmarks/1/4`. Both five-step comparisons completed 27 checks with zero gaps. The reader removal returned inconclusive with 24 gaps. These controls used separate candidate generations and a common fresh reference pair.

The clean trial took about 715 seconds from workspace creation through comparison. The fault trial took about 591 seconds plus 124 seconds for replay. The three focused controls took about 149 seconds together. These runs overlapped on a shared test machine. Durations exclude image preparation. Each new verifier or driver revision requires a fresh qualification run before making a release claim.
