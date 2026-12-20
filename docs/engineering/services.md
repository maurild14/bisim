# Separate services

Use this exercise to check a rewritten API and background worker against the original when the client, API, queue and worker run separately. It covers requirement S03 of the [application migration PRD](../product/application-migration-prd.md). Use synthetic data only. A pass covers the journeys below on one machine. It says nothing about production traffic, scale or cutover.

## Run it

Install the development dependencies and the three reviewed store and runtime images. `bisim/services_stack.py` lists them by digest under `IMAGES`. Build the [browser image](toolchains.md) to cover the frontend. Runs never pull an image.

```python
from bisim import services

browser = "bisim-frontend-browser:1.65.3"
original = services.exercise("examples/orders/reference", browser=browser)
rewritten = services.exercise("examples/orders/python", browser=browser)
print(services.compare(original, rewritten))

bundle, manifest = services.package("examples/orders/python", "examples/orders/reference")
past = services.history("examples/orders/reference")
services.cold_install(bundle, services.sha(bundle), past, browser=browser)
```

Each stack needs about 200 MB, and about 600 MB during dependency retrieval or the browser step. Run one at a time. Containers, volumes and networks carry the label `org.bisim.services=1` and are removed when the call returns.

Run `python -m unittest tests.test_services` for the offline checks. Set `BISIM_SERVICES_E2E=1` to add the container journeys. Remove that variable to disable them.

## What the recipe reads

`services.recipe(folder)` reads a compose file, or a Procfile, package scripts and Python entry files when there is none. It executes nothing. Every component gets a role, its files, a start command, a port, dependencies and the files that justify them. With `original=` a component is `retained` only when its bytes match the original. Otherwise it is `rewritten`.

| Input | Result |
| --- | --- |
| Host mounts, the Docker socket, privileged mode, host networking, `env_file`, secrets | Refused with a fixed code |
| `${NAME:-default}` | The default. The host environment is never read, and a name without a default is refused |
| PostgreSQL, Node and Python images | Replaced with the reviewed digest. A version change is reported as a gap |
| Other images, multi-stage builds, shell build steps, ports below 1024 | Refused |
| Dependencies without a lockfile, exact pins or the public npm registry | Refused |
| Several replicas | One runs and the gap `replicas_reduced` is reported |

Dependency retrieval has network access, only sees the manifests and never runs install scripts. Project build steps run afterwards without a network. Services run as an unprivileged user on an internal network with a read-only file system, no capabilities and memory, process and CPU caps. The retrieval container uses Docker's ordinary bridge, so its egress is not limited to the registry.

## How the journeys work

The request that creates work comes from the client's own source. The live schema supplies field types and existing keys. When more than one request fits, pass a `work` proposal. It can name a path, fields and the queue table, and cannot carry commands or SQL. A receipt marks it as `work_proposed`.

Committed rows are read with `psql` inside the store container, without using the application. Two healthy runs establish the expected change. Later journeys must reach exactly that change, with no extra row or stock movement for three more seconds.

1. Create work twice, then submit two units together.
2. Submit the same request three times.
3. Kill the worker before its first business write.
4. Kill the worker after its commit and before it acknowledges the message, once for each message up to three.
5. Kill the API right after it answers.
6. Submit work while the worker is down, then start it.
7. Submit through the frontend in a real browser and wait for the result to appear.

For the crash, a temporary database trigger holds only writes that come from the worker's address. Bisim steps through them, confirms in the store that the business change is committed and the message is still there, then kills the container with SIGKILL. The trigger is removed before the worker restarts. No hook in the application is needed.

`passed` requires every journey. `incomplete` means that a reader, the browser or a derivation is missing. `compare` returns `blocked` for incomplete evidence and never reports it as equivalent.

## Second project

These rules were written on 20 December 2026 before any search.

1. Public GitHub repository with an MIT, Apache-2.0, BSD or ISC license, written by someone unrelated to Bisim.
2. One repository holds a JavaScript frontend, an HTTP API, a queue and a separately started background worker.
3. Every server component is Node or Python and has a lockfile or a requirements file.
4. Stores and queues are PostgreSQL or Redis. At most six components in total.
5. At most 300 tracked files and 5 MB. The main flow needs no account, key or outside service.
6. Candidates are taken in the order returned by GitHub search, sorted by stars. The first that passes rules 1 to 5 by reading is run. Stop after six candidates have been read.
7. Pin the default branch commit seen at selection. Never patch the project or add code for it to Bisim.

| Candidate | Decision |
| --- | --- |
| `VIJAYAPANDIANT/placement-portal-application` | Rejected. SQLite store, and registration needs a mailed code |
| `Het161/customer-list-management` | Rejected. MongoDB store |
| `Zain-Abbas-developer/FluxGrid` | Rejected. MongoDB store |
| `JugalGajjar/TaskForge` | Rejected. Twelve services |
| [`Hamza1239/doc-pipeline`](https://github.com/Hamza1239/doc-pipeline) | Selected at `e878820c8d7bb8f90b04118bd5cd36a68fda8dc2`, MIT, 27 files |

Several search queries were merged by stars, so the order across queries was a judgement. Five candidates were read. The file lists of four more were seen and not assessed, because the fifth candidate passed. Blockers counted: four rejected candidates and one failed journey.

The recipe, the request, the queue table and all eight journeys were derived with no proposal and no change to the project. Two gaps were reported: one worker replica ran where two were declared, and Node 24 replaced Node 22. Its client is built and served by the API process, and its queue shares one PostgreSQL database with the documents.

Result on both of two runs: `failed`. Seven journeys passed, including the browser upload and the crash after the second message commits. The crash after the first message commits does not recover. The restarted worker finishes the queued analysis. The first message is then delivered again when its 60 second lease expires, and `documents.status` never returns to the expected value. The source explains it: the repeated step sets the status back to `analyzing`, and a unique key stops it from queueing the analysis again. No patched copy was run to confirm the fix. This is a defect in the original project, and no rewritten version of it exists to compare.

## Limits

- Only PostgreSQL works as store and queue. The consumer must claim with `SKIP LOCKED`, or a proposal must name the table. The recipe refuses Redis and other brokers, including the Redis queues that the selection rules allowed.
- One API, one worker and one frontend, up to six components. Concurrent consumers are not tested.
- The crash holds an acknowledgement before the store applies it. It does not cut the network or kill the store during a commit.
- Dependencies are not in the bundle. A cold install retrieves them again from pinned versions and hashes. The bundle has digests and no signature.
- The wrapper checks read source text. The install without the original project is the stronger control.
- Both example servers share table names. `compare` reports a renamed table as a difference.
- Docker containers share the host kernel. Read unfamiliar code before running it.
