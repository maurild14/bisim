# Run state, storage, and recovery

During the pilot, each project can run **one reference and candidate pair at a time**. Additional requests wait in a visible queue that supports cancellation. Store local metadata transactionally in SQLite. Keep evidence outside the repository and restrict access to the current user.

## Current local storage

The [project settings](../../bisim/project.py) use an absolute `BISIM_STATE_HOME` when set. The default base is `LOCALAPPDATA` on Windows or `XDG_STATE_HOME` on Linux, falling back to `.local/state` under the home directory. Defaults add a `bisim` subdirectory. Each project gets a directory keyed by a digest of the canonical root. Keep it outside the repository and accessible only to your account.

- `project.json` holds optional pinned revisions and the store directory. A run stores its own plan, independent of later profile edits.
- `runs.sqlite3` holds the queue, hashed request keys, parent IDs, effective plan, timestamps, state, stage, and sanitized result. A unique index permits a single running row. A transaction claims the oldest queued request.
- A waiting request expires after 15 minutes without a poll. The coordinator claims the oldest request and renews its own lease every three seconds, independently of stage changes. The next registry transaction interrupts the run after 15 seconds without renewal. No late result can replace an interrupted record.
- Local states are `queued`, `running`, `finished`, `cancelled`, `error`, and `purged`. A request to cancel an active run holds its slot until the worker finishes or expires. Inspect the case gaps and unfinished flows before repeating.
- New runs retain sanitized evidence for seven days and metadata for thirty days after finishing. On the first registry operation after each deadline, SQLite clears expired results with secure deletion enabled, then eventually removes the plan, request hash, events, agent ownership, and audit entries. This runs before access checks, including requests for an expired ID. A newer child keeps its independent decision when its parent ages out. Its parent ID is cleared.
- `bisim purge ID --confirm` removes a terminal result early. A purged or expired result cannot certify a pass. The same request key still returns that terminal record until metadata expires. Use a new key for a new request. Records created before this policy retain their original manual purge behavior. Exports, copies, filesystem snapshots, and backups require separate deletion. SQLite secure deletion does not promise forensic erasure on every storage device.
- The local operator can inspect `Registry.history(run_id)` for fixed actor roles, engine versions, outcomes, destinations, and timestamps. The audit trail records registration, retries, state transitions, and instrumented evidence access. Audit entries expire after thirty days at the latest. No free-form request keys, prompts, evidence, paths, or credentials belong in this table.

## Migration decisions

The [library handoff](../agents/application.md) keeps its own bounded task history in `applications`. Its seven-day deadline starts at authorization. Preview, grant, read, submission, verification and review events use a separate thirty-day `application_audit` table. The first repair on an older checkout comparison now sets an independent seven-day proposal limit. Stored attempts predating this change use their original creation time. This leaves the parent's retention policy intact.

The private `migrations` table links an approved [flow plan](../agents/migration.md) to at most one `mode=migration` run. A transaction reserves the run and its proposed contents together. Retrying the same submission reuses the check. Competing changes cannot overwrite it. The state advances from ready through checking and review to accepted or rejected. Discarding a ready plan also closes it.

Reopen **Plan migration** for a pending decision. From history, open **Migration review** on an older case or report. A cancelled or interrupted run needs rejection and a new authorization. A rejected proposal loses its source and diff. Each plan expires seven days after creation, even if verification happened later. Purging or expiring the linked evidence also deletes the decision and proposal. Downloaded patches remain with the operator. [Shared queues](shared.md) have their own access, lease and deletion rules.

The local project, discovery and data review directories remove seven-day-old evidence files and challenge seeds on the next access to that namespace. Adapter registrations remain separate. Transfer audit entries record destination and outcome for thirty days. An older entry keeps `unknown` for fields that were never captured.

## Repair attempts

The private `repairs` table stores a JSON history per parent run and failing flow. The [controller](../../bisim/repair.py) updates attempt state, authorization, fingerprint, proposed contents, diff and linked check IDs transactionally with audit events. An active attempt expires after twenty seconds without a heartbeat on the next access, or at the shared fifteen-minute deadline. Reopening the viewer preserves the attempt count. Stopping an attempt revokes the task while leaving the user's terminal open.

Discard clears the proposed contents and diff. Purging or expiring parent evidence removes its repair history. Client-side conversations and downloaded patches have separate retention. Review those copies independently. Normal report exports omit proposals and the authorization record.

Each verification creates an independent child run with `mode=repair`. The original failure must pass before the required suite starts. Temporary reports carry a repair marker and cannot be repeated from the working copy. A child can outlive its parent, but its result describes only the temporary candidate. Run a new comparison after applying a patch to verify the files on disk.

## Agent runs and worker leases

Every [client grant](../security.md#agent-access) owns a private run history. The terminal operator retains access to all local runs for the project. A client sees at most its ten latest records through `list_runs`. It can still request an older run by ID within its authorized scope. Cross-client lookups and repeats of another grant's runs fail.

SQLite records stage transitions in the same transaction as the run update. Local `Registry.status` and the client's `get_status` accept an exclusive `after` sequence and return up to 16 ordered events with a consistent run snapshot. Use the last received sequence to fetch the next page. An MCP status call may wait up to ten seconds. Between reads it releases the database transaction and rechecks the grant. Status requests never replay a checkout.

The foreground worker renews its registration every two seconds while responsive. It refreshes all its waiting entries each minute, including jobs behind a long-running comparison. After ten seconds without renewal it cannot accept new requests. A replacement cancels abandoned queued entries. A new grant after revocation has no access to its predecessor's history.

## Recover after an interruption

Before starting a new comparison, the [coordinator](../../bisim/coordinator.py) looks up expired leases in this project's private registry. A new foreground worker also checks on startup. The [sandbox](../../bisim/sandbox.py) removes the orphan browser, application, and data volume in that order. Removal requires the pilot and lease labels on the local engine and a matching generated name. Keep the original Docker engine selected for recovery. If cleanup fails, verification stops and retains the lease for another attempt.

Each finished case creates a checkpoint in the same transaction as its evaluation event. An interrupted checkout retains earlier cases with incomplete coverage and any confirmed regression. Before the first completed case, the result stays absent. A process can disappear after writing to SQLite but before receiving confirmation. The verifier never retries that write in place.

1. Inspect the original ID with `bisim inspect RUN_ID --json`. Look for stage `interrupted` and exit code 4, or 5 if cancellation was already requested.
2. Use `bisim repeat RUN_ID --request-id NEW_KEY` to create a linked attempt on fresh volumes. Reusing the original request key cannot start a second purchase.
3. Compare the new ID and parent ID. Check the stored order count and required coverage before relying on a verdict.

Run the [A5 integration test](../../tests/test_recovery.py) against the trusted runtime with `BISIM_E2E=1 python -m unittest discover -s tests -p test_recovery.py -v`. It delays the fixture's response after committing, checks one saved order through the read-only mount, stops the coordinator, and waits for a real lease expiry. The linked comparison must remove the old resources, use a clean database, and save exactly one order. See the [lifecycle tests](../../tests/test_lifecycle.py) for stale workers, retained regressions, and deletion deadlines.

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
