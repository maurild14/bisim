# Run state, storage, and recovery

During the pilot, each project can run **one reference and candidate pair at a time**. Additional requests wait in a visible queue that supports cancellation. Store local metadata transactionally in SQLite. Keep evidence outside the repository and restrict access to the current user.

## Current local storage

The [project settings](../../bisim/project.py) use an absolute `BISIM_STATE_HOME` when set. The default base is `LOCALAPPDATA` on Windows or `XDG_STATE_HOME` on Linux, falling back to `.local/state` under the home directory. Defaults add a `bisim` subdirectory. Each project gets a directory keyed by a digest of the canonical root. Keep it outside the repository and accessible only to your account.

- `project.json` holds optional pinned revisions and the store directory. A run stores its own plan, independent of later profile edits.
- `runs.sqlite3` holds the queue, hashed request keys, parent IDs, effective plan, timestamps, state, stage, and sanitized result. A unique index permits a single running row. A transaction claims the oldest queued request.
- Workers refresh their leases during queue polling and stage changes. On the next registry transaction, 15 minutes of inactivity expire an abandoned request. A late worker cannot turn that record into a pass.
- Local states are `queued`, `running`, `finished`, `cancelled`, `error`, and `purged`. A request to cancel an active run holds its slot until the worker finishes or expires. Inspect the case gaps and unfinished flows before repeating.
- New runs retain sanitized evidence for seven days and metadata for thirty days after finishing. On the first registry operation after each deadline, SQLite clears expired results with secure deletion enabled, then eventually removes the plan, request hash, events, agent ownership, and audit entries. This runs before access checks, including requests for an expired ID. A newer child keeps its independent decision when its parent ages out. Its parent ID is cleared.
- `bisim purge ID --confirm` removes a terminal result early. A purged or expired result cannot certify a pass. The same request key still returns that terminal record until metadata expires. Use a new key for a new request. Records created before this policy retain their original manual purge behavior. Exports, copies, filesystem snapshots, and backups require separate deletion. SQLite secure deletion does not promise forensic erasure on every storage device.
- The local operator can inspect `Registry.history(run_id)` for fixed actor roles, engine versions, outcomes, destinations, and timestamps. The audit trail records registration, retries, state transitions, and instrumented evidence access. Audit entries expire after thirty days at the latest. No free-form request keys, prompts, evidence, paths, or credentials belong in this table.

## Agent runs and worker leases

Every [client grant](../security.md#agent-access) owns a private run history. The terminal operator retains access to all local runs for the project. A client sees at most its ten latest records through `list_runs`. It can still request an older run by ID within its authorized scope. Cross-client lookups and repeats of another grant's runs fail.

SQLite records stage transitions in the same transaction as the run update. Local `Registry.status` and the client's `get_status` accept an exclusive `after` sequence and return up to 16 ordered events with a consistent run snapshot. Use the last received sequence to fetch the next page. An MCP status call may wait up to ten seconds. Between reads it releases the database transaction and rechecks the grant. Status requests never replay a checkout.

The foreground worker renews its registration every two seconds while responsive. It refreshes all its waiting entries each minute, including jobs behind a long-running comparison. After ten seconds without renewal it cannot accept new requests. A replacement cancels abandoned queued entries. A new grant after revocation has no access to its predecessor's history.

The following sections describe the full target record and recovery behavior.

## Minimum private record

| Entity | Required fields |
| --- | --- |
| Project and contract | Canonical root, owner, approved policy, connectors, versions, mandatory flows, and active exceptions. |
| Run | ID, origin, actor, effective reference and candidate revisions, environment fingerprint, plan, engine version, and timestamp. |
| Attempt | Parent run, provider, session, limits, patch fingerprint, timing, available usage data, and reason for stopping. |
| Step and evidence | Flow, semantic step, observations from each version, rule, sanitized values, file fingerprint, and deletion date. |
| Decision | Verdict, coverage, reasons, verifier identity, human approvals, and publication history. |

An export contains only authorized, sanitized fields from this record. Apply [data minimization and retention](../security.md) to identifiers and paths as well.

## Operational state

A run moves from registered to prepared, running, evaluating, and finished. It may pause for approval. Record cancellation, interruption, and infrastructure failure even if some steps succeeded. The viewer and agents must present the operational reason separately from the functional verdict.

## Verdict and coverage

Check for confirmed violations first. Then account for missing evidence and incomplete work.

| Condition | Verdict | What to report |
| --- | --- | --- |
| At least one confirmed violation | Regression | Show the failure and any gaps in coverage together. |
| No confirmed violation, but required evidence is missing, results are unstable, or the run is incomplete | Inconclusive | Identify the unverified steps and explain why. |
| All mandatory rules passed with valid evidence | Pass | Only a complete, trusted, current run can satisfy the [CI gate](github.md). |

If either version lacks a required order reader, identify the affected side and leave persistence unverified. A matching screen cannot fill this gap.

## Safe retries

- Check identity and project access on every request. The same request key and authorized plan return the original run. Reject reuse of the key with a different plan. An explicit repeat uses a fresh key and creates a linked attempt.
- Number events. The viewer stores the last acknowledged sequence and requests later events when reconnecting. Mark the display as stale until progress catches up.
- Renew each runner's lease. On expiry, invalidate that runner and prevent it from committing a late result. Restart the case from clean data. Never resume a write whose outcome is unknown.
- When the coordinator restarts, release abandoned resources, preserve valid evidence, and record the reason for interruption. Repeated cancellation has the same effect as a single cancellation.

[A5](../product/acceptance.md) interrupts Save to check that recovery neither duplicates an order nor certifies an incomplete step.
