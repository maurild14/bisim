# Run a reviewed rewrite with Codex

Use a trusted Bisim checkout, the [installed wheel and extras](repositories.md) and a signed-in Codex CLI. Check `codex login status` locally. The subscription route requires ChatGPT sign-in and a model available to that account. Leave API keys and credentials out of the profile. The [workbench launcher](../../scripts/workbench.py) selects the reviewed driver and installed images for this process. It does not change the account configuration or launch an author on startup.

## Prepare the offline workers

These examples are for already reviewed public code on a local Docker Desktop Linux VM. Read the [isolation tradeoffs](repository-driver.md). Use the default policy on a dedicated runsc worker for unfamiliar inputs. Never build a Dockerfile from an imported project on the controller.

Prepare the trusted `bisim-browser:1` observer using the [Linkding image instructions](stateful-rehearsal.md#prepare-the-images). The service exercise also uses that guide's `bisim-state:1` and the [PostgreSQL prerequisites](transfer.md#disposable-postgresql), including the Python reader extra. Check the image IDs against your reviewed installation. Skip preparation for images you already reviewed and installed.

The [Node](../../tests/rewrite-images/node/Dockerfile), [Python](../../tests/rewrite-images/python/Dockerfile) and [Go](../../tests/rewrite-images/go/Dockerfile) builders contain no source trees. Run the following in PowerShell from the Bisim checkout. Use a private disposable directory outside the checkout to assemble dependencies. Stop on any failed download, audit, digest or build. Review and scan the downloaded content before using the images. Only preparation needs registry access.

```powershell
$trial = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ("bisim-rewrite-" + [guid]::NewGuid()))
$node = Join-Path $trial.FullName 'node'
Copy-Item tests/rewrite-images/node $node -Recurse
npm ci --prefix $node --ignore-scripts --no-fund
if ($LASTEXITCODE) { throw "Dependency installation failed" }
npm audit --prefix $node
if ($LASTEXITCODE) { throw "Audit failed" }
npm audit signatures --prefix $node
if ($LASTEXITCODE) { throw "Signature check failed" }
docker build --network none -t bisim-live-bytes:1 $node
if ($LASTEXITCODE) { throw "Node build failed" }
docker build -t bisim-live-python:1 tests/rewrite-images/python
if ($LASTEXITCODE) { throw "Python build failed" }
docker build -t bisim-live-go:cached tests/rewrite-images/go
if ($LASTEXITCODE) { throw "Go build failed" }
```

The Python installer checks three wheel digests. The Go builder verifies the PostgreSQL driver through the checksum database and caches compilation before disabling module downloads. Keep these images separate from the observer. Rebuilding an image may produce a different local ID. Generate the plan after provisioning.

## Start a private draft

Run the following in the same terminal. Set `$case` to `M1` for the formatter or `M2` for the bookmark API. A fresh run requires a new output folder. The case generators live outside the verifier and contain the reviewed example bindings and synthetic task instructions. Inspect their output before approval. The ordinary viewer supports your own inputs without using these recipes.

```powershell
$case = 'M1'
$folder = Join-Path $trial.FullName $case
$release = (Get-FileHash scripts/repository_driver.py).Hash.ToLower()
$worker = @('-I','scripts/workbench.py','--desktop','--observer','bisim-browser:1','--workers','2','--codex-model','gpt-6.2-sol')
function Invoke-BisimTrial {
    $output = python @worker @args --json
    if ($LASTEXITCODE) { throw (($output | ConvertFrom-Json).reason) }
    $output | ConvertFrom-Json
}
if ($case -eq 'M1') {
    $src = docker image inspect bisim-live-bytes:1 --format '{{.Id}}'
    $dst = docker image inspect bisim-live-python:1 --format '{{.Id}}'
    python -m scripts.qualify_rewrite --source $src --target $dst --release $release --out $folder
    if ($LASTEXITCODE) { throw "Recipe creation failed" }
    $ws = Invoke-BisimTrial open --mode migrate --language python --source https://github.com/sindresorhus/pretty-bytes-cli --source-ref d14fb2b09027d211975bba9111f3e182466f5f2c --fetch
} else {
    $src = docker image inspect bisim-state:1 --format '{{.Id}}'
    $dst = docker image inspect bisim-live-go:cached --format '{{.Id}}'
    python -m scripts.qualify_service --source $src --target $dst --release $release --out $folder
    if ($LASTEXITCODE) { throw "Recipe creation failed" }
    $ws = Invoke-BisimTrial open --mode migrate --language go --data move --store postgres --source https://github.com/sissbruecker/linkding --source-ref 33a9c58f57225a81d820ebd47bae653264fcbc59 --fetch
    $preview = Invoke-BisimTrial transfer $ws.id --source "$folder/seed.db" --import "$folder/transfer.json"
    $preview.preview
}
```

For a partial migration add `--target DIR` when opening the workspace. Inspect existing files and adapt the allowed paths and instructions. For M2 review the two-owner scenario and the synthetic seed, then confirm only the displayed mapping.

```powershell
if ($case -eq 'M2') {
    Invoke-BisimTrial transfer $ws.id --source "$folder/seed.db" --import "$folder/transfer.json" --digest $preview.digest --confirm
}
Invoke-BisimTrial profile $ws.id --import "$folder/profile.json"
Invoke-BisimTrial plan $ws.id --import "$folder/scope.json"
python @worker view $ws.id
```

In the [viewer](guided.md) check the worker, capture the reference twice and inspect the planned operations and files. Capture is free of model calls. Review the scope, synthetic disclosure and any exclusions before approving. Selecting **Codex** on the approved run authorizes a subscription turn. These recipes cap the run at one start with low reasoning effort. Usage depends on the account and model. There is no monetary or token ceiling. The author receives the synthetic instructions, filenames, operation identifiers, byte allowance and any bounded feedback. It does not receive the input checkout, held-out cases, database, approval or a shell. It returns complete files. Bisim validates the paths and preimages and runs the checks independently. Use manual exchange for deletes and situations that need local source access. Keep the observer, model, isolation mode, inputs and controller bytes stable throughout a run.

To use the CLI instead, run the commands below one at a time after reviewing each result. The run command spends subscription usage. If it returns a regression or a gap, inspect `status` and `show` before any new authorization. A failed or interrupted launch can consume the reserved start.

```powershell
Invoke-BisimTrial doctor $ws.id
$baseline = Invoke-BisimTrial capture $ws.id --confirm
$baseline
Invoke-BisimTrial approve $ws.id --digest $baseline.digest --confirm
$run = Invoke-BisimTrial run $ws.id --client codex --confirm
$run
Invoke-BisimTrial accept $run.id --digest $run.digest --confirm
$delivery = Invoke-BisimTrial export $run.id --out "$folder/output"
Invoke-BisimTrial verify $delivery.id --confirm
```

Review notices and packaging separately before distribution. For M2, [export a private recovery kit](repo-transfer.md#combined-application-checks) using the workspace ID. For an independent local check open a new Compare workspace against the output, repeat the M2 transfer when needed and reuse the application rules with `tasks=[]`, `client="cli"`, `max_starts=0` and `share_context=false`. The new workspace needs its own approval. See [observed results and exclusions](../product/repository-results.md).
