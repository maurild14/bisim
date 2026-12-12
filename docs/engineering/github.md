# Verifying a pull request

P0 must produce a reproducible decision for the exact change under review. The checks below apply to applications being migrated. Bisim's [own CI](../../.github/workflows/ci.yml) checks the repository, unit tests, and installed CLI on Python 3.10 and 3.12. On pushes to `main` it runs the [isolated checkout suite](../quickstart.md#run-the-acceptance-suite) and [native client tests](../../tests/test_clients.py) on separate Linux runners. The client jobs use pinned binaries and scripted local model responses. They need no provider accounts. Jobs use read-only repository access and checkout without persisted credentials. This workflow has no authority to approve a migration.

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

Start in advisory mode. Once the [pilot criteria](../product/acceptance.md) are met, make the check required on a pilot branch and verify CI5. If an engine update fails, restore the validated version and rerun verification. Suspending the check requires a human decision with a reason and expiration. Record the suspension without reporting a pass.

## Shared execution in P2

Separate the coordinator from the runner pool. Use a queue with expiring leases, transactional storage, and encrypted objects isolated by organization. Limit concurrency and spending per project. Require corporate sign-in, per-resource authorization on every query, a distinct identity for each runner, and short-lived links.

Remote MCP requires HTTPS, audience validation, and the [protocol's security controls](https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices). Prevent indiscriminate credential forwarding across services. Require an independent review of isolation between organizations before offering remote execution.
