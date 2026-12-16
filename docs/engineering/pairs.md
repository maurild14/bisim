# Compare the public CLI and HTTP pairs

These test recipes exercise four actual upstream trees at the revisions in the [acquisition manifest](../../tests/qualification-inputs.json). The [preparation script](../../scripts/prepare_pairs.py) builds artifacts. The [trial script](../../scripts/qualify_pairs.py) calls the same public Bisim commands that drive the viewer. Neither script is included in the product runtime.

## Prepare a Windows controller

Use the [installation steps](repositories.md) in a trusted full clone. Use a local Docker Desktop Linux engine with its default seccomp profile, working cgroup v2 limits and no client proxy credentials. These recipes opt in to the [desktop driver](repository-driver.md) only for the four reviewed public inputs. They assume AMD64, the Windows materialization of file modes, and Python 3.12. A different materialization requires a new review. Do not run on a machine containing sensitive workloads. Docker containers here share the Linux VM kernel.

Review the scripts, inputs, dependency pins and output location before confirming. Start a fresh PowerShell session in the checkout. Keep the operator files outside Bisim, both input trees and the private registry. Use a new directory on each independent build. Retain the engine, script and image bytes until replay is complete.

```powershell
$work = Join-Path $env:TEMP ("bisim-pairs-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory $work | Out-Null
$env:BISIM_STATE_HOME = Join-Path $work "state"
$env:BISIM_REPO_ISOLATION = "desktop"
$env:BISIM_REPO_DRIVER = Join-Path $work "repository_driver.py"
Copy-Item scripts/repository_driver.py $env:BISIM_REPO_DRIVER
$env:BISIM_REPO_RELEASE = (Get-FileHash $env:BISIM_REPO_DRIVER -Algorithm SHA256).Hash.ToLower()
docker build -t bisim-checkout:1 runtime
$env:BISIM_OBSERVER_IMAGE = docker image inspect --format '{{.Id}}' bisim-checkout:1
$inputs = Join-Path $work "prepared"
foreach ($project in "jq","gojq","httpbin","go-httpbin") {
    python -m scripts.prepare_pairs $project --fetch --out $inputs --confirm
    if ($LASTEXITCODE) { throw "Preparation failed for $project" }
}
foreach ($project in "gojq","go-httpbin") {
    python -m scripts.prepare_pairs $project --fetch --out $inputs --fault --confirm
    if ($LASTEXITCODE) { throw "Fault build failed for $project" }
}
```

You can replace `--fetch` with the path of an existing Bisim snapshot for that pin. Public acquisition and dependency resolution use the network. No upstream Dockerfile, CI workflow or remote demo is used. Local receipts contain absolute paths and task details. Keep them private.

- The Go 1.26.12 toolchain downloads gojq modules with the upstream checksum file and verifies the module cache. The Go HTTP server has no external module requirement. Both compile offline with CGO disabled.
- The C toolchain uses signed Alpine packages and system Oniguruma 6.9.10-r0. The build creates an empty directory for the unpopulated submodule and supplies the version from the pin because the materialization lacks Git metadata. The original source stays unchanged.
- The Flask service runs from source with its hashed Python requirements on Python 3.14. The only source distribution, flasgger, is fetched by digest and built offline. The installed environment must pass `pip check`.
- Native builds run as an unprivileged user without network, host directory mounts or capabilities. The ELF outputs have separate SHA-256 receipts. Bisim installs a prepared binary from an immutable image for each fresh job. The script compares the complete tree digest at open and binds the per-file hashes into each runner profile. Mutations affect separate copies and produce separate binary digests. Review local image IDs and rescan after any change. The signed Alpine package index can evolve, so retain the toolchain image for exact replay.

## Run the trials

Review `scripts/qualification_pack.py` and the selected rules in the trial script. Confirmation authorizes these synthetic local trials, including reference capture, scope approval, verification and CI projection. The negative tests expect the ordinary `run` and `ci` commands to exit 1. The wrapper succeeds only when the expected discrepancy is present and all requested observations are complete.

```powershell
foreach ($pair in "C1","C2") {
    foreach ($mode in "strict","compatible","fault","swapped") {
        $extra = @()
        if ($mode -eq "strict") { $extra = @("--replay") }
        python -m scripts.qualify_pairs $pair $mode --prepared $inputs --out "$work/$pair-$mode" --confirm @extra
        if ($LASTEXITCODE) { throw "Check $pair $mode evidence before continuing" }
    }
}
$result = Get-Content "$work/C2-strict/run.json" -Raw | ConvertFrom-Json
bisim repo show $result.id
node scripts/verify_pair_viewer.mjs "$work/C1-strict" "$work/C2-strict"
bisim repo view $result.id
```

The first trial for each pair creates the private challenge inputs once. The other trials reuse them. Each trial uses three cases, plus a fourth single-result control for the C1 fault test. Each case has separate fresh source, repeat source and candidate generations. The scope and checks are available in the private `scope.json`, `capture.json` and `run.json` receipts. A replay checks the same difference on fresh generations. The CI projection omits details.

| Mode | C1 | C2 |
| --- | --- | --- |
| strict | Compare stdin and file filters, Unicode, null, a large integer, invalid JSON and the sorted-key switch. | Require the exact JSON type and value at the query field, ordered repeats and typed POST values. |
| compatible | Narrow the claim to the shared filter contract for stdin and files. | Permit singleton projection only at the tag field. Keep the POST contract unchanged. |
| fault | Rebuild a copy of the Go program with an array truncation defect. Require a length discrepancy. | Rebuild a copy of the Go handler dropping later query values. Require the repeated-value failure under singleton projection. |
| swapped | Run the shared filter contract in reverse. | Reverse the strict contract, requiring the Go source's array representation. |

These are scoped checks. Intentional command or query compatibility differences do not establish an upstream bug. A worker gap, mismatched tree, stale scope or unexpected outcome fails the trial. Inspect the named step before retrying in a new output directory.

The [Chromium check](../../scripts/verify_pair_viewer.mjs) needs the agents extra, [viewer dependencies](../../CONTRIBUTING.md#test-the-viewer) and a local Chromium installation for Playwright. Use the same environment and exact Bisim version for the CLI and browser. The script checks the real read-only MCP report over stdio against the CI projection. Then it starts a temporary private viewer on loopback and checks that the rendered decision, fields and first observed values match the original receipts. It sends no repository data to a provider.

## Observed results on 15 December 2026

These results use the [six-repository intake record](../product/repository-results.md) for the four comparison sources. The controller was a frozen development copy on Windows 11 AMD64 with Docker Desktop and Linux containers. The worker script SHA-256 was `74bf95a7b08a72b176b48c4c8d2879fe9f0ffeb84ee6be66c4603b647497149a`. The observer image ID was `sha256:d1489df78fe86a4d9a29c0760401383b4c1a420c2541d38ad28710ecef2e2cf9`. Fresh challenges, generation identifiers and timestamps produce new receipt digests on another run. These local trials have no independent reviewer.

| Trial | Matched checks | Finding | Decision SHA-256 |
| --- | --- | --- | --- |
| C1 strict | 33/42 | All three sorted-key probes differed on exit, stdout and stderr. jq exited 0. gojq rejected the flag and exited 2. Stdin, file, Unicode, null, invalid JSON and large-integer controls matched. | `1fc016854d3e84ebc8cc07e5d6f78befb1f9bd7ecf17e3b631041e05ab43019c` |
| C1 compatible | 18/18 | The original Go binary preserved both occurrences of the selected value through stdin and a file. | `24d9a8cdbd81489f1e6e75ad54c9161f72f7bae2d2e02ba0d92acfe3e6b332a4` |
| C1 fault | 20/24 | Recompiled filter dropped the second result in the repeated control and challenge through both input channels. All four failures were at `/stdout/length`. | `2fb33f3f2f7e76f20bf093afc008d20edc925216cf84333106931cc9c6bce461` |
| C1 swapped | 18/18 | The shared filter contract passed in the reverse direction with gojq as source. | `1b95dd24cca01457014237e2edf4961cadac739a42409b8f9dce74aef9b1f0f1` |
| C2 strict | 17/18 | Both services returned HTTP 200. At `/body/args/tag` Python returned `"blue"` and Go returned `["blue"]`. | `070e89bc08ad0902955d8d98c63cc028f888eb00f6d544e97c51a3321a093f93` |
| C2 compatible | 18/18 | Singleton projection passed without changing the held-out input. | `2b00687054ef2ea128e5902338a385aefd8aa0b20d01ec3d0786494bbb77d8df` |
| C2 fault | 16/18 | Recompiled handler lost later values. Both affected cases failed at `/body/args/tag/length`. | `8a7c7a0a69f05e5e41047d2ab5168673e8cbfbf4f840c4284c0bd742a3199d43` |
| C2 swapped | 17/18 | With Go as source, the same single query required an array. The Python target returned a string. | `348b35ffddb4155f3824137569a30aeca73446e6e5c1170de76ddbf62758810a` |

The initial three-case C1 mutation run retained four array-length regressions and two missing nonempty-control gaps. The mutated program truncated every nonempty repeated control, so the verifier could no longer validate the two cases expecting empty output. Receipt `c0ccd38228a2854f8a036eba78eac88576304ad651a8532af6fc8856d29d95da` remains incomplete. The expanded scope adds one nonrepeating control and keeps all original cases unchanged.

The CLI, CI projection, MCP report and Chromium viewer agreed on all eight complete decisions and the initial incomplete mutation run. Re-evaluating the private observations with the development checkout preserved each verdict, check, violation and first difference.

The strict replays reproduced the same first difference on fresh generations. C1 replay SHA-256 was `4a4e7455d6e02f1a3db73a7369004bfa216a3fd9f8307782d0aeeb70a9f39e07`. C2 replay SHA-256 was `34ebb67dab48af6cad70712897530ea40f0cb662d93fe986878980b60a1dce60`.

| Input | Runtime image ID, SHA-256 | ELF SHA-256 |
| --- | --- | --- |
| jq | `24559185ded724b0a0e8884b731ab6033a1b9e3147b6b7be2f8490b81d87a931` | `b550ad9ef108bbdd3972589bad622db3c914c39289fb1d31846652368a63c47e` |
| gojq | `32b438b5db08e3a65d2fa16e5bf5de36a8e3f8bc4717ceb960bb7dbb509085e9` | `043c8c6c4b22027c77439a2773e429cdb6457e23557c4aa07ed91c699929c836` |
| gojq fault | `6e36dd8054712b51454c1f76d72d336c96ce6c75ab103861227212346e541a4b` | `6dd703cb030702f4e071a9799245522403bd80781d2c413cc1f8922b48e7b4f8` |
| httpbin | `4db6eb81801dd5dee07a514a032d772a6cc9660dd7ba8863452ef5ba17938049` | Python source |
| go-httpbin | `43a07a5c8fd460417072d3a0eed18fcc4bdf3d599934b1557f5090eb6ca97c23` | `1d2a024a64795dd2a8601a2fc2b0d9c7ceb4d19e6b47e044ea87464f4801360b` |
| go-httpbin fault | `95b474101d4e6c0917718375f6c9f2077b0f57ea1949ca6c6817ad4458c85fd4` | `a1054fed6114aadbb1967ef0e38a8529c154dc9a3781aaa10261a445675dc805` |

Microsoft Defender reported no threats in two custom scans of the four materialized trees, five hash-checked ELF binaries and archives of the Go module cache, Python site packages and the Oniguruma library. This is a point-in-time detection check with the installed definitions. It cannot prove every file or image layer harmless.
