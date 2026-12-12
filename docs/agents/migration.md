# Review a migration one flow at a time

Use a trusted full clone with the [viewer, installed CLI and local runtime](../../README.md#open-the-viewer). Start `bisim view` in the project. You can check an existing candidate without an AI account.

## Choose and approve a plan

1. Choose **Open project → Plan migration**. Keep `4968138` as the Next.js Pages Router reference. Select a target and the flow you are changing.
2. Choose **Review plan**. Check the two resolved commits, candidate file, independent SQLite readers and required second flow. Wholesale requires one USD 90 order. Retail requires one USD 100 order. [The checkout contract](../engineering/comparison.md) also requires the expected item, currency, quantity and displayed totals.
3. Choose **Approve plan** to authorize a single comparison. **Check candidate** starts it on the pinned revision. Alternatively, use **Copy task** to request a single candidate edit. The first submission starts verification automatically. **Discard plan** closes an unused authorization.

| Target | Candidate revision | File eligible for the task |
| --- | --- | --- |
| Python · Flask | `224eceb` | `examples/python-store/checkout.py` |
| JavaScript · Next.js App Router | `9944233` | `examples/store/lib/orders.js` |

Bisim compares these specific checkout implementations. See the [compatibility limits](../product/compatibility.md) before trying another project. Only exact reviewed file contents qualify for the agent task. If either reader is disabled, you can run a diagnostic comparison. Bisim withholds the task and blocks acceptance.

## Hand off a candidate edit

Paste the copied task into a trusted project chat using the same installed verifier and private state directory. Explain the desired change. For example, ask the client to extract the Flask order insert into a helper while preserving the existing transaction and both prices. Review the client's commands and decline direct edits to the project.

```sh
bisim migration PLAN_ID --json
bisim migration PLAN_ID --submit --json
```

The first command returns the approved candidate file and source, selected flow, dependencies, steps and expected values. The second reads the **complete replacement** on standard input as UTF-8 with a final newline. Limit the change to 32,768 characters. A receipt with `submitted: true` confirms delivery. Retrying the same submission while the plan is open returns the same receipt. Another replacement needs a fresh approval.

The [handoff](../../bisim/migration.py) selects the path itself. It provides no command to edit the reference, choose a different file, change the contract, approve results or merge. These limits govern the Bisim operation. An independent client with shell access still has its own permissions. Keep task IDs, conversations, local state and downloaded patches private. Read the [account and project security limits](../security.md#agent-access) first.

## Decide from both results

The detached worker restores both pinned revisions and any submitted edit. It checks the selected flow first, then the other flow. Each check uses two fresh references before replaying the candidate. Review the linked reports and the complete diff. Closing the viewer leaves that work running. Reopen **Plan migration** in the same project to recover the current decision.

- **Accept results** records a human decision only after both flows pass with complete evidence against the verified candidate. **Save patch** downloads the reviewed change if there was one. Apply it separately and verify your working copy before committing. Bisim leaves project files and Git history untouched.
- **Reject results** removes the proposal and allows a new plan. Regressions, missing evidence, cancellations and interrupted runs cannot be accepted. Inspect the coverage gaps and resolve them before another attempt.

The [private registry](../engineering/state.md#current-local-storage) retains unused approvals for up to seven days. Once a run exists, purging or expiring its evidence also removes the task, decision and proposal on the next registry operation. Run reports omit the proposal and task ID. The [migration tests](../../tests/test_migration.py) cover stale approvals, concurrent submission, changed evidence, recovery and an isolated missing-reader checkout.

## Verify a downloaded patch

Inspect **Full patch** before acceptance. Save the patch outside the project. Use a clean, disposable clone containing the same candidate files. For the bundled Flask rewrite, run the following at its root with the installed verifier and the downloaded file in the parent directory.

```sh
git apply --check ../bisim.patch
git apply ../bisim.patch
git diff --name-only
bisim compare --reference 4968138 --target flask --worktree --json
```

Stop if the check fails or the diff includes any file other than `examples/python-store/checkout.py`. Compare `plan.candidate.sha256` in the new result to the accepted run's JSON export. The digest covers the complete candidate. A different digest means the files on disk differ from what the reviewer saw. Check both verdicts and coverage before deciding whether to keep the change.
