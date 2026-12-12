# Review interface

**Let the design speak for itself.** Lead with the first confirmed difference. Put the step, the two values, and the action to inspect them in view. Move secondary details behind that action. Keep warnings, permission scope, and accessible labels visible where a decision depends on them.

## First visit

![Opening screen with two intersecting blue ASCII paths above Bisim, Open project, and View example.](figures/home.png)

Center the content on both axes. Show the brand once, one sentence of up to eight words, and a single white primary button. Omit the navigation bar. **Open project** starts local selection. **View example** opens a synthetic purchase without an account or repository access.

On return, open the project's latest run. A link from the CLI, an agent, or a PR takes the reviewer directly to the requested evidence.

## Views and actions

| ID | View | Reviewer task |
| --- | --- | --- |
| V1 | Project | Select reference, candidate, and required flows. Confirm origin and stability. Show what can be verified and which reader is missing **on each side**. In P2, choose the target language and framework before proposing a plan. |
| V2 | Integrations | Identify client, version, mode, scope, and latest diagnostic. Connect, check, or disconnect without losing history. |
| V3 | Run | See progress, completed cases, failures, and omissions. Cancel work. Mark stale data on disconnect and [recover by run ID](../engineering/state.md#safe-retries). |
| V4 | Comparison | Jump to the first disagreement. Step through both versions together and inspect screen state, sanitized network data, saved order, rule, and observation time. |
| V5 | Repair | In P1, select a provider and scope. Inspect the context to be shared, permissions, and budget. Compare attempts and review a patch. Permission to repair never authorizes a merge. |
| V6 | Report | Inspect revisions, coverage, exceptions, results, and reproduction steps. Export a sanitized report. Open an individual case from a PR check. |

## Connect an agent

![Connection dialog for an example store with a client selector and separate choices for the agent skill and local MCP server.](figures/connection.png)

1. **Choose.** Keep each client's choices separate. Let people select the project skill and local MCP server independently. For Claude Code, default to local scope and require an explicit choice to share settings.
2. **Review.** **Review changes** opens a preview without writing files. Show paths, changes, conflicts, and effective permissions. If both Codex options are selected, include the skill and `.codex/config.toml`. Allow Back and Cancel. Write only after confirmation.
3. **Test.** Distinguish **Installed**, **Tools detected**, and **Test completed**. The last state requires a verified call during the [connection test](../agents/connection.md). [Managed repair](../agents/repair.md) needs separate authorization.

## Read a regression

![Both screens show $90. At Save the reference stores $90 and the candidate stores $100. An underline marks the first difference.](figures/comparison.png)

Center V4 within **840 px**. Use two equal columns separated by **16 px**, with the reference on the left. The arrows move both sides by semantic step ID even when timings differ. Mark missing steps explicitly. A PR link starts at the first difference.

**View evidence** opens the exact revisions, rule, order, sanitized traffic, and [trace for the selected step](https://playwright.dev/docs/trace-viewer). Restore the previous position on close. If the order cannot be read, show **Total unverified** and apply the [coverage rules](../engineering/state.md#verdict-and-coverage).

**More options** groups rerunning in fresh environments and exporting a sanitized report. Show repair separately when authorized.

P0 playback is read-only. Scrubbing must never resubmit a purchase. A future interactive P1 mode may translate a user action into an intent and run it in two disposable environments. Stop before any ambiguous or unauthorized action.

## Mobile and accessibility

![Two 390 px layouts. The opening screen stays centered. The comparison lets a reviewer switch images while keeping both saved totals in view.](figures/mobile.png)

At **760 px and below**, switch between screenshots while keeping both totals, the step, and verdict visible. Leave **16 px** on each side. Preserve the compared application's own colors.

Support all operations by keyboard, announce state changes, and present differences as text values. Explain unavailable or expired links without exposing the report. Apply the [design system](system.md) and run [D1–D5](../product/acceptance.md#design-tests).
