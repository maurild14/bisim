# Bisim 0.7 automatic jobs

This is an engineering preview for private, authorized rehearsals. Read the [qualification record](../product/autonomous-results.md) before relying on a result. Automatic jobs cannot issue a project-wide approval. Do not enable remote production operation before independent security review.

## First run

Use Python 3.12, Node 24 and Git in a trusted checkout outside the inputs. Create a fresh virtual environment and activate it. Set `BISIM_STATE_HOME` to an absolute, owner-only directory outside every project. The default is under local application state. A wheel with a built viewer can replace the first three steps. Install it with the same extras.

```sh
npm ci --prefix viewer --ignore-scripts --no-audit --no-fund
npm run build --prefix viewer
python -m pip install ".[repo,agents,shared]"
bisim repo jobs capabilities --json
bisim repo view
```

Open **Migrate**. Enter a public GitHub URL, select a destination and review the summary by the button. With no connected provider, **Inspect repository** fetches public source into a private copy. It runs no project code. For example, try the [pinned newline library](https://github.com/sindresorhus/strip-final-newline/commit/4e80ba16dc381d4b86f5fb686cf66805d83a9c12) and Python. The inspected file count, languages and component hypotheses describe the snapshot. They confer no execution or licensing approval. The viewer URL grants access to the local session. Keep it private.

For execution, provision the [isolated worker](repository-driver.md) and [agent connections](../agents/auto.md) as the runner owner. Use a dedicated Linux Docker host with runsc. Load reviewed images by digest once. The first command below downloads images and checks the installed catalog. Subsequent launches reuse that cache. The launcher binds the trusted observer, driver digest and language images only for that process.

```sh
python -I scripts/workbench.py --install js,python jobs capabilities --json
python -I scripts/workbench.py --catalog view
```

Docker Desktop with Linux containers is a separate lab option for reviewed, low-risk fixtures. After reviewing each snapshot, set `BISIM_REVIEWED_PINS` to a comma-separated list of its `inventory.source_pin` values, including both sides for Compare. Add `--desktop` before `--catalog`. A Git commit and an on-disk tree digest are different identifiers from this pin. Do not automatically trust whatever the inspector returns.

**Migrate** authorizes GitHub fetch, disposable executions, disclosure of approved public source and synthetic examples to the displayed providers, and the selected private export policy. A ready connection can incur charges. Auto selects the first ready provider. Set explicit provider, model and effort or override individual roles under Agent settings. The default viewer export is on. Preferences and drafts live in the tab. A new job requires its own Start. No push, publication, live database edit or registry install is part of Start.

**Compare** takes two URLs or local folder handles in the local viewer. It contacts no model. **Repair with AI** requires a separate grant and a supported public pair. It retains the pinned target, differences and checks. Use **Guided mode** for the existing manual author, approvals, transfer and recovery workflow. The hosted preview accepts only public URLs.

## Compatibility

| Input | Automatic behavior | Limit |
| --- | --- | --- |
| Supported GitHub project, commit or subtree | Passive inventory, ranked components, stores, entry points and gaps | Hosted inspection without a runner reads GitHub metadata only. Large, ambiguous or truncated roots can require a narrower URL |
| Pure JavaScript package with a single default export, dependency-free runtime | Repeated typed calls, optional arguments, binary inputs, exception categories, reviewer extensions and private delivery | Root package up to 512 files and 512 KiB. Python 3.12 wheel or Node 24 package from erasable TypeScript. See [API and controls](auto-library.md) |
| Two compatible CLI, HTTP or browser profiles | Provider-free capture and Compare through the existing isolated driver | Requires a supported recipe and prepared images. No automatic rewrite or release for this profile |
| SQLite and PostgreSQL 17 | [Guided synthetic transfers](repo-transfer.md) and [combined rehearsal](stateful-rehearsal.md) | The automatic controller does not infer and deliver a complete application plus database migration |
| Other frameworks, multi-root products, unavailable dependencies or unsupported targets | Inspect and report gaps | No arbitrary network acquisition, full upstream test execution or project verification. [Fourteen languages](toolchains.md) yield 196 planning combinations |

## Commands and evidence

For prepared workers prefix the `jobs` commands below with `python -I scripts/workbench.py --catalog` in place of `bisim repo` to supply the same driver configuration as the viewer. Use a fresh random key of 16–96 letters, digits, underscores or hyphens per intended job. Reuse it only to recover an identical request. CLI Start waits for a terminal state. A second terminal can inspect or stop a job.

```sh
bisim repo jobs start SOURCE --mode inspect --json
bisim repo jobs start SOURCE --mode compare --target TARGET --json
bisim repo jobs start SOURCE python --key REQUEST_KEY --export --provider codex --effort medium --json
bisim repo jobs recent --json
bisim repo jobs status JOB --json
bisim repo jobs repair JOB --export --json
bisim repo jobs stop JOB --json
bisim repo jobs resume JOB --json
bisim repo jobs download JOB --out private.zip --json
bisim repo jobs ci JOB --project --json
bisim repo jobs mcp JOB
```

Replace the uppercase placeholders. Choose only values offered by capabilities. The migration example authorizes inference on the runner owner's account. CLI export requires `--export`. Role flags include `--analyst-model`, `--author-effort` and `--reviewer-provider`. MCP offers `read_report` only. The other scoped author bridge remains under [manual connections](../agents/connection.md). CLI and MCP refer to the local namespace. The hosted runner owns a separate namespace per device.

A shortened example from the [scripted browser exercise](../../tests/test_auto_journey.py) follows. The actual report also contains ordered events, provider attempts, prior findings, limitations, installation steps and a receipt with SHA-256 digests.

```json
{
  "state": "verified",
  "starts": 5,
  "interventions": 0,
  "project_verified": false,
  "counts": {"inputs": 198, "options": 100, "typed": 10, "sealed": 140, "differences": 0}
}
```

A matched result covers the checked calls. A verified download additionally passed clean installation and fresh withheld calls. Save the report beside the ZIP and compare its `receipt.artifact_digest` to the file's SHA-256 before following `INSTALL.txt` in a disposable environment. Keep notices with the artifact. A policy receipt records `accepted_by=policy`. It does not replace a required human approval. Large reports use `summary_only` on MCP to retain the receipt within the protocol limit. Use status for the full event list. CI returns 0 for a current scoped match, 1 for a difference, 2 for missing proof including `--project`, 3 for invalid requests or permissions, 4 for internal failure and 5 for cancellation. Administrative success alone is no verdict.

## Private Vercel preview

Use a dedicated, access-restricted test project. Keep the deployment disabled until a trusted operator configures it. The [Vercel Python handler](https://vercel.com/docs/functions/runtimes/python) is in `api/auto.py`. The [build configuration](../../vercel.json) builds the hosted UI from the repository root. Install the pinned handler dependencies in `requirements.txt`. Check the project's [function limits](https://vercel.com/docs/functions/limitations) against the configured 45-second function and 3.2 MB request ceiling. No provider secret or application execution belongs in the function.

1. Provision private PostgreSQL with TLS. Apply [the additive migration](../../scripts/relay.sql) once with a migration role. Give the runtime role table access only for the three preview tables. Protect the database and its backups as sensitive. Use connection pooling and limit ingress, request rates and concurrency outside the preview.
2. Set server secrets `DATABASE_URL`, `BISIM_ORIGIN` (exact HTTPS origin without a trailing slash), `BISIM_RELAY_KEY` (fresh Fernet key) and `BISIM_RELAY_ACCOUNTS`. The last is a JSON object keyed by an opaque account name. Each entry has `password_hash` and `enrollment_hash`, lowercase SHA-256 hex of two distinct randomly generated secrets of at least 32 characters each. Use high-entropy machine-generated values, never human passwords. Add `"assigned": true` only for an administratively managed account. Never prefix secrets with a client-exposed environment name.
3. Set `BISIM_PRIVATE_PREVIEW=1` for the approved test deployment only. Verify HTTPS, origin checks and the single `POST /api/auto` route. The browser sends the application sign-in per request and keeps it in memory. The runner must be able to reach the handler without unrelated interactive access challenges. Use authenticated network controls compatible with both clients.
4. On the dedicated runner install the same release and set `BISIM_ENROLLMENT` to the enrollment secret. Provision local image, driver and connection variables in the service environment as above. Run one of the following with the real host, account and full approved lowercase commit SHA. Repeat `--allow` for additional approved inputs. The default is deterministic only. Add `--inference` solely to authorize one migration per allowed source on this device. Each can use its profile's start limit, seven for libraries and 17 for web applications, with no currency cap. An approved URL names a full commit, as `/commit/SHA` or as `/tree/SHA/FOLDER` for one folder. Branches and tags are refused.

```sh
python -m bisim.auto_runner paired --profile preview --account NAME --origin https://HOST --allow https://github.com/ORG/REPO/commit/SHA
python -m bisim.auto_runner assigned --profile managed --account NAME --origin https://HOST --allow https://github.com/ORG/REPO/commit/SHA
```

5. For pairing, sign in as the same account, open **Pair a runner** and enter the one-time code within five minutes. An assigned runner skips that code. Refresh connections. Use the exact approved URL. The device polls outbound over HTTPS. It listens on no inbound port. Remove enrollment secrets from the service environment after setup. Restart the existing profile with `python -m bisim.auto_runner serve --profile preview`. Pairing expires after seven days. Only one device per account is supported.
6. Verify inspection first. For a separately approved live trial use [the browser harness](../../viewer/trial.mjs) with `node viewer/trial.mjs hosted`. It requires `BISIM_AUTHORIZE_TRIAL=one-public-migration`, `BISIM_TRIAL_SITE`, `BISIM_TRIAL_ACCOUNT`, `BISIM_TRIAL_PASSWORD`, `BISIM_TRIAL_PROVIDER`, `BISIM_TRIAL_MODEL` and `BISIM_TRIAL_EFFORT`. Use a fresh dedicated profile and reviewed public pin per authorized trial. Never run this in ordinary CI.

### Rehearse the hosted path without deploying

[The live harness](../../tests/live_hosted.py) runs the same handler, viewer, relay and paired runner on loopback with an ephemeral PostgreSQL. Prepare the runner environment above, build the viewer, then run it from the repository root. `--rehearse` stops before Migrate and starts no agent. Without it a real migration spends the signed-in account.

```sh
PYTHONPATH=.:tests python tests/live_hosted.py OUTPUT https://github.com/ORG/REPO/tree/SHA/FOLDER --provider codex --effort medium --rehearse
```

## Interruption, retention and rollback

- The [local store](../../bisim/repo_store.py) initializes the SQLite namespace and additive observation journal on first use. One 90-second renewable worker lease owns a generation. A role reservation precedes launch. The 30-minute wall limit, seven total starts, up to three author starts and five minutes per client bound a job. A start may contain multiple requests. There is no hard token or currency ceiling.
- On a lost response, reopen the job or repeat the identical request. A stale revision requires refresh. After lease expiry a safe checkpoint can offer Resume. An uncertain paid start stays reserved and blocks automatic retry. Check usage with the provider before authorizing a new job. Stop prevents further dispatch and cannot guarantee a refund. A disputed receipt needs a fresh job. Restoring bytes cannot revive it. Keep the worker version fixed during a trial.
- The relay holds only short RPC requests and responses encrypted with the deployment key, device metadata and sanitized offline inspections. Execution, evidence and artifacts live on the runner. A request expires within 32 seconds and a device grant within 25. Loss of heartbeat fences new worker progress after 30 seconds. Disconnect runners removes the account's device, mail and previews. Stop running jobs first. Revoke provider credentials separately. No relay action can erase an already downloaded copy.
- Keep the runner's private state on encrypted storage. Evidence expires after seven days and audit metadata after thirty. Local cleanup occurs on store initialization and hourly on a running device. For inactive deployments schedule [expiry cleanup](../../scripts/relay_cleanup.sql) as well. After stopping and disconnecting a retired device, securely purge its dedicated state directory, profile, private exports and any controlled backups under owner policy. Deleting the database alone leaves files behind.
- To roll back, stop active jobs, set `BISIM_AUTONOMOUS=0` and restart the local service. Inspection and existing reports remain accessible on that version. Choose **Guided mode** for manual operations. Disable `BISIM_PRIVATE_PREVIEW` on the host, disconnect devices and revoke the enrollment credentials. Preserve the matching engine and evidence together for audit. Downgrading or changing code can invalidate current results. The three relay tables can be retired after retention and backup review, mail first. Earlier workspace tables do not require reversal.
