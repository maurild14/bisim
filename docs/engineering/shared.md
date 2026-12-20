# Local shared checkout

Run this Python API only in a trusted full clone under **one trusted OS account**. The coordinator and workers have separate responsibilities and credentials. They share the account's privileges. Any process with unrestricted access to the account can bypass the API. **Remote execution is disabled**. There is no listener, hosted service, remote MCP endpoint or permission to publish a result.

## Try two organizations

Build the [local Linux runtime](../quickstart.md#start-from-a-trusted-clone) and activate a Python 3.10+ environment. Run these commands at the clone root.

```sh
python -m pip install ".[shared]"
python -m unittest discover -s tests -p test_shared.py -v
BISIM_SHARED_E2E=1 python -m unittest discover -s tests -p test_shared.py -k historical -v
```

On PowerShell, enable Docker for just the last test.

```powershell
$env:BISIM_SHARED_E2E = "1"
try { python -m unittest discover -s tests -p test_shared.py -k historical -v }
finally { Remove-Item Env:BISIM_SHARED_E2E }
```

The [integration test](../../tests/test_shared.py) provisions two synthetic organizations with the same project name and request key. It reopens each queue from a worker, exercises Chromium and SQLite, then retrieves the filtered report with a single-use token. The test uses a temporary state directory and a simulated sign-in verifier.

## Observed results

The December 12, 2026 rerun on Windows with local Linux containers passed 17 policy tests and the Docker integration test in 231.0 seconds total. The 12 fresh observations covered both flows and all required readers in both organizations against Pages `4968138`. The expected wholesale amount was 9,000 USD cents.

| Synthetic organization | Candidate | Stored wholesale amount in cents | Retail | Overall |
| --- | --- | ---: | --- | --- |
| North | App Router `1c9ef49` | 10,000 | Pass | Regression |
| South | Flask `224eceb` | 9,000 | Pass | Pass |

The workers ran sequentially. The policy tests exercised simultaneous claims separately. This check covers two fixtures under one account. It does not establish isolation between untrusted operators.

## Submit a checkout

The example exercises the Python boundary in a disposable process. Run it at the clone root with the image ready. The temporary session table stands in for a trusted sign-in verifier. Never expose this table as a sign-in service.

```python
import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from bisim.sandbox import Sandbox
from bisim.shared import LocalCoordinator
from bisim.shared_queue import Policy, digest
from bisim.shared_runner import run_once

root = Path.cwd()
scope = ("north", "store")
session = secrets.token_bytes(32)
sessions = {session: ("north", "reviewer")}
runner = secrets.token_bytes(32)
policy = Policy(frozenset({"reviewer"}), frozenset({digest(runner)}))

with TemporaryDirectory() as state:
    os.environ["BISIM_STATE_HOME"] = str(Path(state).resolve())
    pool = LocalCoordinator(
        root, {"north": secrets.token_bytes(32)}, {scope: policy},
        sessions.__getitem__, runtime=Sandbox().diagnose(),
    )
    job = pool.submit(scope, session, "control", "flask")
    with ThreadPoolExecutor(1) as workers:
        workers.submit(run_once, pool, scope, runner, root).result()
    if pool.status(scope, session, job) == "finished":
        token = pool.link(scope, session, job)
        result = pool.read(scope, session, job, token)["result"]
        print(result["verdict"], result["coverage"]["complete"])
```

The [coordinator](../../bisim/shared.py) accepts only the reviewed Pages reference `4968138` and four pinned fixtures. Use `flask` for the Python rewrite `224eceb`, `fix` for App Router `9944233`, `discount` for `1c9ef49` or `duplicate` for `bf82756`. Keep these commits reachable. The [runner](../../bisim/shared_runner.py) checks the runtime and snapshot digests, observes two fresh references per flow, then exercises the candidate only when the baseline qualifies. The coordinator recomputes both cases with the checkout comparator and applies the privacy filter. A finished job can still have a regression or missing evidence.

## Operation and limits

- **Access.** A trusted sign-in verifier must return the exact tuple `(organization, subject)` for the current corporate session on every user call. Both values must be nonempty strings without surrounding whitespace. The operator supplies the verifier and project memberships. The policy takes an immutable copy of member and runner sets. Only the submitting member may inspect a job, issue an access token or redeem it. A new token supersedes the previous token. A token expires after 60 seconds, one successful read or evidence deletion, whichever happens first. Keep sessions and tokens out of logs.
- **Runners.** Provision a separate random 32-byte secret for each runner and register only its SHA-256 digest in one project. Workers receive a pinned plan and a random lease. They cannot read reports or set a verdict through this API. A worker may hold one job. It renews during the checkout. A lease expires after 60 seconds without renewal. An unclaimed job expires after 15 minutes. Replace all coordinator instances together when changing policy. The next project transaction interrupts pending work for removed members and active work for removed runners.
- **Limits.** The [SQLite queue](../../bisim/shared_queue.py) uses one private database per organization and project in the [local state directory](state.md#current-local-storage). Defaults allow one active job and four waiting. Admission reserves a fixed one-cent charge against a ten-cent UTC daily budget. Configure positive integer limits with `concurrency`, `pending`, `price_cents` and `daily_cents`. These are local accounting units. No payment service is contacted. Failure or interruption consumes the reservation. Repeating an identical request for the same owner and plan returns the same job until metadata deletion. A different plan needs a new key.
- **Data.** Supply a distinct random 32-byte encryption key per organization from protected storage. Reopening a queue requires the same keys. AES-256-GCM authenticates the encrypted plan and filtered report against the organization, project, submitter, job and object type. The database retains operational metadata, hashes and audit records in clear text. No raw session, runner key, lease, link or checkout archive belongs in SQLite. On the next authorized project transaction, evidence expires after seven days and metadata after thirty. Shorten these limits with `evidence_ttl` and `metadata_ttl` in seconds. Keep separate deletion procedures for exports and backups.
- **Interruption.** An expired lease cannot publish a late result. Check for abandoned [local sandbox resources](../security.md#phase-1-boundary) after a crash. Retry with a fresh request key and clean volumes. The shared prototype has no automatic crash cleanup daemon.

## Reopen a queue

1. Stop all previous coordinators and workers together. Retain the same private state directory, organization keys and project identities. The coordinator authenticates a project-specific AES-GCM tag before opening each queue, even an empty one. A wrong key or a database copied from another project blocks access before any job can consume budget or change a link. Restore the original configuration. Early prototype databases without this tag are rejected. Keep them separate and start in a fresh private directory if needed.
2. Start the trusted version with its reviewed runtime. Every job records its engine version. A version change interrupts waiting and active jobs from other versions and blocks outstanding leases from renewing or publishing. Previously completed reports retain their original version. Deploy comparator changes with a new engine version.
3. Inspect interrupted jobs and submit a new request key for each comparison that still needs evidence. The previous reservations count against the daily budget. The new work can start immediately without waiting for old leases to expire.

## Review boundary

The policy tests exercise concurrent admission and claims, budgets, restart, revocation, expired leases, single-use links, reader gaps, runtime changes, wrong keys, swapped ciphertext and shortened retention. The trusted worker can still fabricate observations. No real corporate identity provider or independent cross-organization isolation review has been exercised. A hosted deployment requires both, separate OS and service identities, key management, authenticated transport and the [remote protocol controls](github.md#shared-execution-in-p2). The API rejects `remote=True`.
