# Run state, storage, and recovery

During the pilot, each project can run **one reference and candidate pair at a time**. Additional requests wait in a visible queue that supports cancellation. Store local metadata transactionally in SQLite. Keep evidence outside the repository and restrict access to the current user.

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
