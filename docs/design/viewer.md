# Review interface

**Let the design speak for itself.** Lead with the first confirmed difference. Put the step, the two values, and the action to inspect them in view. Move secondary details behind that action. Keep warnings, permission scope, and accessible labels visible where a decision depends on them.

## Launch

[Build and install](../../README.md#open-the-viewer) from a full trusted clone. Run `bisim view` in that clone or select another compatible project with `bisim --project PATH view`. The launcher opens a tab for that project only. Keep the process running during review. Ctrl+C closes the server. Reopen with `bisim view RUN_ID --flow wholesale` to jump directly to one case.

**View example** works with the local assets alone. To make a real purchase in the synthetic store, start the [trusted checkout runtime](../quickstart.md#start-from-a-trusted-clone), choose **Open project** and keep the suggested revisions for the lost discount. Run both flows, then compare with `9944233` for the fix. **Pin for agents** saves both revisions for future client setup.

## First visit

![The blue ASCII infinity ribbon above Bisim, Open project and View example, with the pause control in the lower right.](figures/opening.png)

Center the content on both axes. Show the brand once, one sentence of up to eight words, and a single white primary button. Omit the navigation bar. Use **Pause background** to freeze the blue ASCII loop. **Open project** opens the revision and flow selector. **View example** opens a synthetic purchase without an account or repository access.

On return, open the project's latest run. Select the Bisim mark to return home. Open history with Ctrl+K or ⌘K to find prior runs. A [PR status](../engineering/github.md) links to a separate, sanitized GitHub summary. Local browser sessions are private.

## Views and actions

| ID | View | Reviewer task |
| --- | --- | --- |
| V1 | Project | Select reference, candidate, and required flows. Confirm origin and stability. Show what can be verified and which reader is missing **on each side**. In P2, choose the target language and framework before proposing a plan. |
| V2 | Integrations | Identify client, version, mode, scope, and latest diagnostic. Connect, check, or disconnect without losing history. |
| V3 | Run | See progress, completed cases, failures, and omissions. Cancel work. Mark stale data on disconnect and [recover by run ID](../engineering/state.md#safe-retries). |
| V4 | Comparison | Jump to the first disagreement. Step through both versions together and inspect screen state, sanitized network data, saved order, rule, and observation time. |
| V5 | Repair | Unavailable in this build. In P1, select a provider and scope. Inspect the context to be shared, permissions, and budget. Compare attempts and review a patch. Permission to repair never authorizes a merge. |
| V6 | Report | Inspect revisions, coverage, exceptions, results, and reproduction steps. Export a sanitized report. Open an individual case from the run report. |

## Connect an agent

![Connection dialog for an example store with a client selector and separate choices for the agent skill and local MCP server.](figures/integrations.png)

1. **Choose.** Keep each client's choices separate. Let people select the project skill and local MCP server independently. For Claude Code, default to local scope and require an explicit choice to share settings.
2. **Review.** **Review changes** opens a preview without writing files. Show paths, changes, conflicts, and effective permissions. If both Codex options are selected, include the skill and `.codex/config.toml`. Allow Back and Cancel. Write only after confirmation.
3. **Test.** Distinguish **Installed**, **Tools detected**, and **Test completed**. The last state requires a verified call during the [connection test](../agents/connection.md). [Managed repair](../agents/repair.md) needs separate authorization.

## Read a regression

![Both screens show $90. At Save the reference stores $90 and the candidate stores $100. An underline marks the first difference.](figures/review.png)

Center V4 within **840 px**. Use two equal columns separated by **16 px**, with the reference on the left. The arrows move both sides by semantic step ID even when timings differ. Mark missing steps explicitly. A direct case link starts at the first difference.

**View evidence** opens the exact revisions, rule, order, step timings and the Save response method and status. Screens are reconstructions from the recorded observations. Raw page content, images and unrestricted browser traces stay out of the viewer. Restore the previous position on close. If the order cannot be read, show **Total unverified** and apply the [coverage rules](../engineering/state.md#verdict-and-coverage).

**More options** groups rerunning in fresh environments and exporting a sanitized report. Choose **Run report** for overall coverage, omitted flows, reproduction commands and parent runs. The HTML export works offline with embedded fonts and no scripts. JSON carries the normalized record. Fresh exports of live runs require the local server to check authorization and retention.

P0 playback is read-only. Scrubbing must never resubmit a purchase. A future interactive P1 mode may translate a user action into an intent and run it in two disposable environments. Stop before any ambiguous or unauthorized action.

## Mobile and accessibility

![Mobile comparison with both saved totals visible and a focus ring around View evidence.](figures/review-mobile.png)

At **760 px and below**, switch between observations while keeping both totals and the step visible. Leave **16 px** on each side. A persistent underline distinguishes the mismatch without relying on color. The verdict is announced to assistive technology and printed in the report.

Support all operations by keyboard, announce state changes, and present differences as text values. Explain unavailable or expired links without exposing the report. Apply the [design system](system.md) and run [D1–D5](../product/acceptance.md#design-tests).
