# Supervised repair

When a migration changes a checkout outcome, ask a signed-in project client to propose one edit. Bisim checks the edit in a disposable copy and waits for your decision. The verifier, viewer and checkout tests work without an AI account.

## Try a repair

Use a trusted full clone, a [built viewer and runtime](../../README.md#open-the-viewer) and the installed `bisim` command. Sign in to [Codex](codex.md) or [Claude Code](claude-code.md) in its own client. Choose a single client or allow both for this viewer process.

```sh
bisim view --session codex --session claude
```

1. **Open project** uses the current Git root. **Choose folder** opens a separate tab for another trusted local clone. The [supported pilot](../product/compatibility.md) still requires its Next.js store, checkout contract and SQLite readers. Folder selection does not add adapters for unrelated applications.
2. Compare `4968138` with `1c9ef49` for the lost discount, or `bf82756` for the duplicate. Open the failing case and choose **More options → Supervised repair**. For changes already on disk, run `bisim compare --reference 4968138 --worktree` first, then open that result in the viewer.
3. Select the client and editable file. Expand **Session details** to review the exact failure, source and limits. **Start Codex session** or **Start Claude Code session** opens a visible terminal in the project. Confirm only the project and commands you expect. A fresh conversation has access to the project's files and instructions. For prior conversation context choose **Use existing chat** and **Copy task**, then paste into a signed-in chat in the same project and environment.
4. Leave the viewer process running. Bisim checks the original failure first and then both required flows. Select an attempt to inspect its diff, fingerprint and linked reports. Choose **Apply patch** and **Confirm apply** only after reviewing the code. Run a fresh comparison of the working copy before committing. Bisim never stages, commits, pushes or merges a proposed change.

To exercise application, use a disposable clone checked out at the candidate revision. Comparing historical revisions from the current branch still works. Applying that historical patch to another version of the store produces **Working copy changed**. Save the patch for separate review or discard it. Your existing edits are preserved.

## Attempt lifecycle

| Step | Behavior |
| --- | --- |
| R1 · Authorize | Repair is off by default. The authenticated viewer binds the preview to the project, parent run, immutable revisions, flow, client, file, attempt number and choice of new or existing session. A repeated submission of the same authorization returns the existing attempt. |
| R2 · Prepare | The [controller](../../bisim/repair.py) accepts a completed regression with both readers and complete case evidence. The [source filter](../../bisim/repair_patch.py) permits only reviewed synthetic contents of `lib/checkout.js` or `lib/orders.js` in the App Router store. Arbitrary local source is excluded from the handoff. |
| R3 · Propose | A project-local command returns the approved file and normalized difference. It accepts one complete UTF-8 replacement through standard input. The file path comes from the authorization. The controller builds the diff and immutable candidate in memory. A client cannot submit filenames, a shell command, a verdict or a rule change through this operation. |
| R4 · Verify | The same isolated runtime and independent reader check the failing flow, then wholesale and retail. Each flow starts with two clean references. Only two complete passing comparisons over the exact same proposal enable review. Repair checks are labeled as temporary copies, including in history and exports. |
| R5 · Stop | Stop, expiry, interruption or deletion closes the task. An insufficient change shows the new difference. Repeating a fingerprint with the same violation twice blocks further attempts. Discard removes the proposal bytes. The original comparison remains independent. |

## Client handoff

New Codex sessions with the agents extra use [two local tools](mcp.md#repair-tools) scoped to one authorized attempt. The tools work without asking the model to run shell commands. No client configuration file is changed. Claude Code, existing chats and the standalone CLI use the commands below.

The task describes the purchase sequence, including Back, and the expected wholesale and retail orders. It identifies the run, flow and attempt. The client runs these commands from the selected Git root with the same installed verifier and private state home. The returned source belongs to the candidate revision and may differ from the working copy. The second command reads the complete replacement on standard input. Keep the final newline. Do not pass source on the command line.

```sh
bisim proposal RUN_ID wholesale ATTEMPT_ID --json
bisim proposal RUN_ID wholesale ATTEMPT_ID --json --submit
```

The first CLI response contains `provider`, `file`, `source`, `failure` and `schema_version`. The failure identifies the flow, step, rule, expected value and actual value. Money uses USD cents. A receipt with `submitted: true` acknowledges delivery. Repeating the identical submission is safe. Verification continues in the viewer. There is no agent command for authorizing, accepting or applying a patch.

## Limits and recovery

- **Three attempts and fifteen minutes** per parent and failing flow, starting at first authorization. Waiting for the client counts. Changing client or reopening the viewer does not reset the limits. Every new attempt requires another decision. There is no unattended retry.
- **Client-owned usage.** Bisim has no provider billing integration, API-key option or dollar budget. Client subscription limits, account settings and client-side prompts still apply. Bisim does not measure token usage or claim zero cost. Use local verification alone if client usage is disallowed.
- **Project access.** The selected client is an ordinary signed-in tool with its own access to the working directory. The single-file restriction governs the Bisim proposal. The client may independently read other project files or request its own permissions. Use a trusted synthetic project, review client settings and decline direct edits. See the [security boundary](../security.md#interactive-repair).
- **Waiting for the client.** Check the newly opened terminal. A client might pause for project trust, hook review or tool permissions. Bisim does not require hooks. If Codex asks about unreviewed hooks, choose **Continue without trusting** for this demo. Check each tool request against the approved task. An open window alone does not establish that the client received the source.
- **Stop attempt** blocks further submissions and interrupts Bisim's checks. The terminal remains yours. Stop it separately to end client activity. Closing a dialog does not stop work. A lost controller heartbeat closes the attempt after 20 seconds on the next access. Reopen the original run to review history. If necessary, authorize a new attempt.
- **Conflicts.** Bisim recomputes the original and both verification decisions, rechecks the whole store and moves the current file into a private staging directory before checking its bytes. Installation refuses an occupied name. A concurrent save wins. If an interruption or another save prevents rollback, recover the displaced file from `.bisim-recovery-*/original` at the checkout root. Keep any recovery files and downloaded patches private. Resolve conflicts and run a fresh comparison.
- **Runtime unavailable or changed.** If the original checkout environment cannot be reproduced, verification stops. The diff stays available under **Patch details → Save patch**. Run `bisim doctor` and check the local Docker engine and trusted image. A different runtime needs a new comparison. An unchecked patch cannot be applied through Bisim.
- **Retention.** The [private registry](../engineering/state.md#current-local-storage) holds proposals until discard or parent evidence removal. A parent purge removes its proposal history. Independent child reports and client histories have separate lifetimes.

See the [A7 evidence](../product/acceptance.md#supervised-repair-results), [paired study](../product/measurements.md#repair-value) and [reproduction experiments](../engineering/comparison.md#shortening-a-reproduction-in-p1).
