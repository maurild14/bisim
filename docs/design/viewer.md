# Review interface

**Let the design speak for itself.** Lead with the first confirmed difference. Put the step, the two values, and the action to inspect them in view. Move secondary details behind that action. Keep warnings, permission scope, and accessible labels visible where a decision depends on them.

## Launch

[Build and install](../../README.md#open-the-viewer) from a full trusted clone. Run `bisim view` in that clone or select another compatible project with `bisim --project PATH view`. The launcher opens a tab for that project only. Keep the process running during review. Ctrl+C closes the server. Reopen with `bisim view RUN_ID --flow wholesale` to jump directly to one case.

**View example** works with the local assets alone. To make a real purchase in the synthetic store, start the [trusted checkout runtime](../quickstart.md#start-from-a-trusted-clone), choose **Open project** and keep the suggested revisions for the lost discount. Run both flows, then compare with `9944233` for the fix. **Pin for agents** saves both revisions for future client setup.

**Choose folder** opens the native picker. Selecting another trusted Git project opens a separate tab and preserves this tab’s revisions and history. Cancelling leaves everything in place. Outside a Git checkout, `bisim view` offers the picker at launch. If the picker is unavailable, supply `--project PATH` before `view`.

## First visit

![The blue ASCII infinity ribbon above Bisim, Open project and View example, with the pause control in the lower right.](figures/opening.png)

Center the content on both axes. Show the brand once, one sentence of up to eight words, and a single white primary button. Omit the navigation bar. Use **Pause background** to freeze the blue ASCII loop. **Open project** opens the revision and flow selector. **View example** opens a synthetic purchase without an account or repository access.

On return, open the project's latest run, skipping temporary repair checks. Select the Bisim mark to return home. Open history with Ctrl+K or ⌘K to find prior runs. A [PR status](../engineering/github.md) links to a separate, sanitized GitHub summary. Local browser sessions are private.

## Views and actions

| ID | View | Reviewer task |
| --- | --- | --- |
| V1 | Project | Select reference, candidate, and required flows. Confirm origin and stability. Show what can be verified and which reader is missing **on each side**. In P2, choose the target language and framework before proposing a plan. |
| V2 | Integrations | Identify client, version, mode, scope, and latest diagnostic. Connect, check, or disconnect without losing history. |
| V3 | Run | See progress, completed cases, failures, and omissions. Cancel work. Mark stale data on disconnect and [recover by run ID](../engineering/state.md#safe-retries). |
| V4 | Comparison | Jump to the first disagreement. Step through both versions together and inspect screen state, sanitized network data, saved order, rule, and observation time. |
| V5 | Repair | Opt in to a signed-in client. Choose a file, inspect the task, compare attempts and review the verified patch before applying it locally. |
| V6 | Report | Inspect revisions, coverage, exceptions, results, and reproduction steps. Export a sanitized report. Open an individual case from the run report. |

## Plan a migration

![The Python and Flask target is selected for wholesale checkout. Retail is a required check and each side has a SQLite reader.](figures/migration-plan.png)

From **Open project**, select **Plan migration**. Choose Python with Flask or JavaScript with Next.js. Changing the flow updates the required check. The review dialog pins both commits and shows exactly which file the agent can propose changing. Turning off a reader leaves only a diagnostic run.

After approval, **Check candidate** verifies the existing revision. **Copy task** hands an approved task to a project chat. Submitting a replacement starts both checks automatically. Open either result row for the evidence at Save, then choose **Migration review** to return. **Full patch** shows the proposed change with context. [Accept or reject the results](../agents/migration.md#decide-from-both-results) before opening a new plan. The local decision and candidate source stay out of exported reports.

![A proposed edit gives every buyer the wholesale price. The retail regression blocks acceptance even though wholesale passed.](figures/migration-review.png)

## Connect an agent

![Connection dialog for an example store with a client selector and separate choices for the agent skill and local MCP server.](figures/integrations.png)

1. **Choose.** Keep each client's choices separate. Let people select the project skill and local MCP server independently. For Claude Code, default to local scope and require an explicit choice to share settings.
2. **Review.** **Review changes** opens a preview without writing files. Show paths, changes, conflicts, and effective permissions. If both Codex options are selected, include the skill and `.codex/config.toml`. Allow Back and Cancel. Write only after confirmation.
3. **Test.** Distinguish **Installed**, **Tools detected**, and **Test completed**. The last state requires a verified call during the [connection test](../agents/connection.md). [Supervised repair](../agents/repair.md) needs separate authorization.

## Read a regression

![Both screens show $90. At Save the reference stores $90 and the candidate stores $100. An underline marks the first difference.](figures/review.png)

Center V4 within **840 px**. Use two equal columns separated by **16 px**, with the reference on the left. The arrows move both sides by semantic step ID even when timings differ. Mark missing steps explicitly. A direct case link starts at the first difference.

**View evidence** opens the exact revisions, rule, order, step timings and the Save response method and status. Screens are reconstructions from the recorded observations. Raw page content, images and unrestricted browser traces stay out of the viewer. Restore the previous position on close. If the order cannot be read, show **Total unverified** and apply the [coverage rules](../engineering/state.md#verdict-and-coverage).

**More options** groups rerunning in fresh environments and exporting a sanitized report. Choose **Run report** for overall coverage, omitted flows, reproduction commands and parent runs. The HTML export works offline with embedded fonts and no scripts. JSON carries the normalized record. Fresh exports of live runs require the local server to check authorization and retention.

Playback is read-only. Scrubbing must never resubmit a purchase. The separate [Save preview](../engineering/comparison.md#shortening-a-reproduction-in-p1) checks whether both stores can perform the same action and stops before submitting either order.

## Review a repair

Repair is off by default. Use `bisim view --session codex`, `bisim view --session claude` or both flags for a trusted project. Sign in through the installed client. Your plan and client permissions apply. The client can read project context beyond the file selected in Bisim.

1. Open a completed regression and choose **More options → Supervised repair**. The example stays read-only. Check the current and expected values, revisions and editable file. Expand **Session details** to inspect the failure, exact source, client access, attempt count and remaining time.
2. **Start Codex session** or **Start Claude Code session** opens a terminal in the project with the task. For a chat you already have open, choose **Use existing chat**, then **Copy task**. Paste it in the same project. If the terminal cannot open, copy the displayed task instead.
3. Keep the viewer server running. **Stop attempt** closes submissions and stops verification. The terminal stays under your control. Closing the dialog leaves the attempt running. Reopen it from the original regression to follow progress or compare attempts.
4. Inspect the diff, the original case and the required suite. Each run ID opens its report. **Apply patch** requires both checks to pass and a separate **Confirm apply**. This updates the matching working copy without committing or merging. If local edits conflict, **Save patch** downloads a separate file. **Discard** leaves local edits alone.

**Repair check** in history identifies evidence from a temporary candidate copy. A passing check can remain in history after you discard the patch. Its comparison, report and offline export describe that copy. Open **Verification details** to find the original run. To verify the files on disk, start a fresh comparison after applying changes.

The [browser tests](../../viewer/tests/repair.spec.mjs) simulate client handoff and verification with synthetic responses. They cover keyboard focus, read-only behavior, launch failure, disconnection, cancellation, conflict recovery and narrow displays. See [supervised repair](../agents/repair.md) for the execution boundary and limits.

## Mobile and accessibility

![Mobile comparison with both saved totals visible and a focus ring around View evidence.](figures/review-mobile.png)

At **760 px and below**, switch between observations while keeping both totals and the step visible. Leave **16 px** on each side. A persistent underline distinguishes the mismatch without relying on color. The verdict is announced to assistive technology and printed in the report.

Support all operations by keyboard, announce state changes, and present differences as text values. Explain unavailable or expired links without exposing the report. Apply the [design system](system.md) and run [D1–D5](../product/acceptance.md#design-tests).
