# Supervised repair

Managed repair is an optional P1 capability. Keep it off by default and let each project disable it. Assign one controller to each attempt. An incoming verification request from an agent must never trigger another agent.

## Attempt lifecycle

| ID | Action | Required behavior |
| --- | --- | --- |
| R1 | Authorize | Let the user choose the agent and review the flow, revisions, editable files, data sent to the provider, and budget. Bind permission to that scope. For uncommitted changes, use an explicitly authorized private copy and preserve pending work. |
| R2 | Prepare | Isolate a disposable candidate copy from the reference and tests. Give the adapter the approved task and a sanitized failure summary. Before authorization, explain that code and files the agent reads may also reach the provider. |
| R3 | Propose | Record start, progress, permission requests, changes, available usage data, and completion. Collect a reviewable patch. Reject out-of-scope files, links that escape the root, and edits to protected policies or tests. |
| R4 | Verify | Fingerprint each patch. Rerun the failing case first, then the required suite. On failure, report the specific difference. On a pass, present the patch, evidence, and cost for human review. |
| R5 | Stop | Keep the last reliable comparison after cancellation, incomplete output, lost permissions, or two attempts with the same patch and difference. Let the user inspect the proposal, discard it, or authorize another attempt. |

Permission to repair never authorizes a merge. Before applying an approved patch, check the project fingerprint again. If concurrent changes invalidate the fingerprint, stop and offer a separate copy for conflict resolution. Discarding a proposal must preserve the user’s own edits.

## Proposed initial limits

- Allow up to **three attempts and fifteen minutes per repair**. The owner sets a spending cap before work begins. A provider’s limit may be advisory. If a hard cap is required and no external control can enforce it, disable unattended repair.
- On cancellation, stop the process and its children, block further requests, and flag any usage awaiting confirmation. Keep independent verification available even if both providers fail.
- Link each attempt to its parent run, session, and revision in the [private record](../engineering/state.md). Apply the provider-specific rules for [Codex](codex.md) and [Claude Code](claude-code.md).

Before expanding access, pass A7 and measure [repair value](../product/acceptance.md#repair-value) on held-out cases.
