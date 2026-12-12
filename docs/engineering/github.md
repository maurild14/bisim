# Verifying a pull request

P0 must produce a reproducible decision for the exact change under review. The checks below apply to applications being migrated. Bisim's [own CI](../../.github/workflows/ci.yml) checks the repository, unit tests, and installed CLI on Python 3.10 and 3.12. Pull requests also build the viewer and run its browser tests. On pushes to `main` it runs the [live browser and parity checks](../../CONTRIBUTING.md#test-the-viewer), [isolated checkout suite](../quickstart.md#run-the-acceptance-suite) and [native client tests](../../tests/test_clients.py) on separate Linux runners. The client jobs use pinned binaries and scripted local model responses. They need no provider accounts. Jobs use read-only repository access and checkout without persisted credentials. This workflow has no authority to approve a migration.

## Run the checkout advisory

[Checkout advisory](../../.github/workflows/advisory.yml) verifies the bundled store. On a pull request to `main` a [request workflow](../../.github/workflows/checkout-request.yml) runs without repository permissions or a checkout. Its [workflow request event](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run) starts the independent advisory from the default branch. The advisory uses GitHub metadata only. It tests the exact base and head store trees against the approved checkout contract. The [status](https://docs.github.com/en/rest/commits/statuses) named `Bisim / advisory` links to the [run summary](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands#adding-a-job-summary), where the first two rows show the wholesale and retail cases. A pass covers those two flows only. The advisory has no authority to merge or approve a policy change.

To exercise the same verifier on GitHub without creating a PR, open **Actions → Checkout advisory → Run workflow** on `main`. The defaults select the original Pages store and the genuine App Router fix. Alternatively, run this command from the repository.

```sh
gh workflow run advisory.yml --ref main -f reference=4968138589ce6ce2147d1168fc5ed8fe22587bc8 -f candidate=994423313e840a6bf1331ee2197fb993ae1cd762
```

Manual runs use read-only permissions. The **Publish advisory status** job is intentionally skipped. **Validate checkout evidence** must run and succeed for a pass. Supply full commit IDs with `-f reference=SHA -f candidate=SHA` to exercise other fixtures. Keep `main` fixed until validation finishes.

| Reference | Candidate | Expected summary | Job outcome |
| --- | --- | --- | --- |
| `4968138` | `9944233` | Both flows pass with complete coverage | Success |
| `4968138` | `1c9ef49` | Wholesale diverges at Save, 9000 versus 10000 cents | Failure |
| `4968138` | `bf82756` | Wholesale creates two orders | Failure |
| `4968138` | `fcccaeb` | Ambiguous control, incomplete evidence | Failure |

For example, this historical regression should produce a **failed** advisory.

```sh
gh workflow run advisory.yml --ref main -f reference=4968138589ce6ce2147d1168fc5ed8fe22587bc8 -f candidate=1c9ef4974a7130da15570a503ce5e9c1de97f43a
```

## Live verification

The [historical control](https://github.com/maurild14/bisim/actions/runs/48993748813) passed both mandatory flows. The first [draft PR](https://github.com/maurild14/bisim/pull/3) event was blocked by GitHub's public repository policy. The revised workflow uses an unprivileged request and independent default branch verification. No repository protection was relaxed.

With `6fb9188` as the trusted base, the draft exercised the lost discount and its fix. Updating the head during comparison [cancelled the run for `54f3c1e`](https://github.com/maurild14/bisim/actions/runs/48994149469). The superseded head received no advisory status. For `4fe4978`, [verification, independent validation and publication succeeded](https://github.com/maurild14/bisim/actions/runs/48994229216). Only this corrected revision received `Bisim / advisory` success. The draft was closed without merging and its temporary branch was removed. This test covers supersession and publication. Required branch enforcement remains pending.

## Implementation boundaries

1. **Select controls.** The [GitHub adapter](../../scripts/github_advisory.py) requires the workflow path, checkout commit, workflow commit, repository, and live `main` tip to agree. It verifies the request workflow path, source event, repository and head against exactly one linked PR. It then checks the live base, head and open state. Missing or ambiguous PR links, including fork events without a linked PR, cannot publish a status. No files, caches, or outputs from the request workflow enter verification. The base must be `main`. Maintain independent review of the trusted branch, verifier, and policy. The workflow cannot protect that branch itself.
2. **Resolve reviewed data.** The PR supplies object IDs through [Git tree metadata](https://docs.github.com/en/rest/git/trees). Only an exact `examples/store` tree in the [reviewed list](../../scripts/advisory.py) maps to executable bytes from trusted history. Unknown trees, missing subtrees, incomplete API replies, and unapproved baselines block verification. To add a tree, review a trusted fixture and its immutable source commit separately. Never check out PR code, load its actions, or build its proposed Dockerfile in this workflow.
3. **Verify.** A read-only job builds the protected runtime, records its Docker image ID, and runs the coordinator in a temporary registry. The comparison step receives no API token. The protected history supplies both routers and the two mandatory SQLite readers. The [privacy filter](../../bisim/disclosure.py) runs before projection. Only a bounded manifest and normalized checkout observations cross the job boundary. Paths, traces, private run IDs, raw browser data, and images stay out.
4. **Validate.** A fresh runner independently resolves the event, approved trees and archive digests. It verifies the repository, run ID and attempt, engine revision, comparator and policy fingerprint, image identity, job state, and exact set and order of cases. It recomputes every verdict and coverage flag from observations. A mismatch, skip, cancellation, stale change, or missing output cannot produce a successful validation. Use **Re-run all jobs** to obtain fresh evidence after a failure.
5. **Publish.** Only the PR status job has `statuses: write`. It reads the validation job outcome and attempt number, rechecks current revisions, and posts to the exact head commit. It receives no evidence or candidate code. On stale or inaccessible metadata it withholds the status. If the workflow itself is cancelled, GitHub can stop jobs before the final status runs. Treat absent or outdated checks as unverified.

Concurrency supersedes a previous run for the same PR. An identical PR event can link to an already successful workflow with the same trusted revision, PR number and head. The lookup checks the 20 most recent matching successful runs twice. An explicit rerun always recomputes. A new main commit invalidates prior evidence even if the store is unchanged. Updating the branch requires fresh verification. The advisory has no merge queue support. A commit status alone cannot establish the current policy or attest to the status writer.

## Reproduce the checks locally

Use the full clone and [trusted Docker runtime](../quickstart.md#start-from-a-trusted-clone). The [tests](../../tests/test_advisory.py) use disposable stores and simulate GitHub event changes and status writes. The opt-in historical test runs real Chromium and SQLite against the fix, lost discount and ambiguous control.

```sh
python -m unittest discover -s tests -p test_advisory.py -v
BISIM_ADVISORY_E2E=1 python -m unittest discover -s tests -p test_advisory.py -k historical -v
```

```powershell
$env:BISIM_ADVISORY_E2E = "1"
try { python -m unittest discover -s tests -p test_advisory.py -k historical -v }
finally { Remove-Item Env:BISIM_ADVISORY_E2E }
```

## Chain of trust

| ID | Requirement | Verification |
| --- | --- | --- |
| CI1 | When a PR opens or changes, resolve the exact base and candidate commits. Obtain the engine and policy from protected versions. Record the combined revision if the repository uses a merge queue. | The manifest identifies the tested change and the controls that determined its result. |
| CI2 | Run PR code in disposable environments without publication secrets. Separate privileged work. External contributions can use only the authorized verification profile and cannot start models with team credentials. | The candidate cannot access the publisher or replace the engine or rules. Follow [GitHub Actions security guidance](https://docs.github.com/en/actions/reference/security/secure-use). |
| CI3 | A required GitHub Actions job must validate the trusted process's result. The publisher must never execute candidate code. | If a dedicated GitHub App is needed, grant only read access to approved repositories and [check write access](https://docs.github.com/en/rest/checks/runs) using [scoped installation credentials](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app). |
| CI4 | Before publication, verify the current revision, policy, verifier identity, fingerprints, and full coverage. Invalidate results when the revision or policy changes. | A new commit cancels or supersedes the previous run. Duplicate events cause no extra work. A pass cannot transfer to another revision. |
| CI5 | Run a final check even if earlier steps failed. Only a complete, current pass may succeed. | Test failure, cancellation, skipped work, and missing evidence on the pilot branch. Every incomplete mandatory run must explicitly fail or leave the required check pending. |

[GitHub branch protection](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) can accept skipped or neutral checks. Test the actual branch configuration, including its merge queue when present. Link the PR check to the exact case in the sanitized report without disclosing private evidence.

## Rollout and recovery

Keep the status advisory until the [pilot criteria](../product/acceptance.md), independent review of branch protection, and a trusted publisher identity are in place. Before promotion, require a uniquely identified check on a disposable pilot branch. Verify successful merging of a current complete control and actual blocking of a regression, an incomplete run, a skipped verifier, a cancelled run, and a changed head or policy. Record the tested branch configuration, revisions and outcomes. These live branch checks remain pending.

To roll back, use a reviewed revert of the engine and policy on `main`. Launch the historical control and regression again with the restored engine, then refresh outstanding PRs against the new base. Check the new engine revision and fingerprint in the summary. Never reuse the earlier successful report. Suspending the check requires a human decision with a reason and expiration. Record the suspension without reporting a pass.

## Shared execution in P2

The [local shared checkout](shared.md) implements the queue, runner credentials, authorization, project limits, encrypted storage and expiring report access. It uses a caller-supplied sign-in verifier. Its tests use synthetic identities. Production identity integration and an independent isolation review are outstanding. The GitHub advisory continues to use the original reviewed Next.js fixtures.

Separate the coordinator from the runner pool. Use a queue with expiring leases, transactional storage, and encrypted objects isolated by organization. Limit concurrency and spending per project. Require corporate sign-in, per-resource authorization on every query, a distinct identity for each runner, and short-lived links.

Remote MCP requires HTTPS, audience validation, and the [protocol's security controls](https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices). Prevent indiscriminate credential forwarding across services. Require an independent review of isolation between organizations before offering remote execution.
