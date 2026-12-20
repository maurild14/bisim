# Managed control plane

The [control service](../../bisim/control.py) accepts migration jobs for several tenants. Leased workers run them. It implements S01, S02 and S06 of the [application PRD](../product/application-migration-prd.md#phase-3--distributed-operation-and-reversible-transition) in the laboratory. No public deployment has been exercised.

## Components

| Component | Owns | Cannot do |
| --- | --- | --- |
| [HTTP service](../../bisim/control_http.py) | Requests, grants, artifacts | Run repository code |
| [PostgreSQL schema](../../scripts/control.sql) | Jobs, commands, events, observations, starts, outbox | Expose rows across tenants to the service roles |
| [Coordinator](../../bisim/control_temporal.py) | Lease recovery, deadlines, retention | Decide a result |
| [Worker](../../bisim/control_worker.py) | One leased job in a disposable local store | Change a committed decision |
| [Object store](../../bisim/control_objects.py) | Encrypted checkpoints and bundles | Read another tenant's object |

The managed service and the local SQLite jobs share one [lifecycle reducer](../../bisim/control_state.py).

## Recovery rules

- An identical request with the same `Idempotency-Key` returns the same job. A changed body returns 409.
- Commands need the revision that the person saw. A newer revision returns 409.
- A lease lasts 60 seconds. A replacement gets a new generation, and the service refuses messages from the old one.
- A worker uploads its checkpoint before it settles a start. It records a start as dispatched before launching the client.
- A start lost between those two records becomes `uncertain`. The job waits until its owner checks provider usage and resumes with an acknowledgement. Bisim never repeats it silently.
- Two different results for one observation mark the job as disputed. It cannot be released afterwards.
- Resume, repair and added cases need the `operate` and `start` scopes. They give the job a new time limit. A refused action leaves the current result untouched.
- A job keeps the engine version that started it. Keep a worker on the old version until those jobs end. The `queue_age` alert reveals jobs without a matching worker.

## Run it in the laboratory

Install the extra, apply the schema as the database owner, then create a login for the service. The service login must not own the tables. `orchestrate` needs Python 3.11 or later. On 3.10, use `coordinate`.

```sh
python -m pip install -e ".[managed]"
psql "$BISIM_CONTROL_OWNER_URL" -f scripts/control.sql
# CREATE ROLE bisim_service LOGIN NOINHERIT PASSWORD '…' IN ROLE bisim_app, bisim_scheduler;
```

Set secrets in the environment. No command accepts them as an argument.

| Variable | Used by | Content |
| --- | --- | --- |
| `DATABASE_URL` | Service, coordinator | The non-owner login |
| `BISIM_CONTROL_OWNER_URL` | Operator only | The schema owner |
| `BISIM_OBJECTS` | Service, coordinator | Absolute path of the object directory |
| `BISIM_TENANT_KEYS` | Service, coordinator | JSON object with one base64 AES-256 key per tenant |
| `BISIM_WORKER_TOKEN` | Worker | The token printed at registration |
| `BISIM_GITHUB_APP_ID`, `BISIM_GITHUB_APP_KEY_FILE` | Service | Optional [GitHub App](../../bisim/github_app.py) for private sources |

```sh
bisim control tenant north
bisim control grant north reviewer --scope read --scope start --scope operate
bisim control worker --runtime runsc --capability migrate --provider codex
bisim control serve
bisim control orchestrate 127.0.0.1:7233   # or: bisim control coordinate
bisim control work https://control.example.test
```

Tokens are printed once. The database stores a verifier. Grants and workers expire after seven days unless `--days` changes it. `bisim control revoke ID` takes effect on the next request, including during a running job.

The service speaks plain HTTP and listens on loopback. Put a TLS proxy in front. The client refuses plain HTTP for any other host.

The hosted viewer handler, `api/auto.py`, uses this service when `BISIM_MANAGED=1`. Each account then needs a `grant` token. Its other behavior is unchanged.

## Private repositories

Register each one with `bisim control repository TENANT OWNER/NAME INSTALLATION`. A worker then receives a GitHub token limited to that repository with read access to contents. The service refuses a broader token. Automatic jobs that send code to a model reject private sources. Inspection stays available.

## Operate

| Command | Result |
| --- | --- |
| `bisim control metrics` | Queue age, stalled work, outbox lag, overdue erasure, starts with unknown spend and the cost per success of the last seven days. Exits 1 on an alert |
| `bisim control funnel` | Every accepted job by outcome and blocker. Needs the owner login, because blocker text belongs to tenants |
| `bisim control sweep` | Applies retention once. Coordinators also run it every hour |

Working copies last 24 hours, bundles seven days and receipts 30 days. Eligibility expires before a bundle is erased. A waiting job without a working copy ends after 24 hours. The cost per success includes failed jobs and counts only starts with a reported cost.

`BISIM_AUTONOMOUS=0` refuses new jobs. Existing receipts, downloads and the guided mode remain.

## Verify

```sh
BISIM_CONTROL_E2E=1 BISIM_TEMPORAL_E2E=1 PYTHONPATH=.:tests python -m unittest test_control test_control_worker
PYTHONPATH=.:tests python scripts/qualify_capacity.py capacity.json
```

The suites need Docker with PostgreSQL 17 and the Temporal development server already pulled. Their agent roles are scripted, so they spend nothing.

## Limits

- The object store is a directory. Several service hosts need one shared volume.
- The service does not enforce outbound network rules. Apply them at the worker host and keep `runsc` there. Neither was tested.
- Tenant keys come from one environment variable. Rotation and an external key service are not implemented.
- The Temporal trial used a development server without TLS or authentication.
- An independent person has not reviewed the tenant boundary.
