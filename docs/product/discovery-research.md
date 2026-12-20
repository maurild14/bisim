# How to discover flows worth preserving

**Research recommendation · Proposed.** Give the team a short list of operations it can replay, the evidence behind each suggestion and the gaps that still need an owner. Freeze the approved cases before an agent starts the rewrite. Discovery can begin with the reference alone.

The [local cross-language exercise](acceptance.md#cross-language-results) checked two predefined purchases on the bundled store. Both implementations [used the same SQLite schema](compatibility.md#field-paper-rewrite). The [implementation plan](../implementation.md#phase-5) leaves assisted discovery and broader compatibility open. The following decisions describe a pilot.

## Separate project inspection from execution

[GitHub Linguist](https://github.com/github-linguist/linguist/blob/main/docs/how-linguist-works.md) classifies files and reports language shares by byte count. [Cloud Native Buildpacks](https://buildpacks.io/docs/for-platform-operators/concepts/lifecycle/detect/) runs detection scripts to select a build plan. Neither result establishes which service owns an order.

Start locally with bounded, read-only inspection of a pinned revision. Group manifests, lockfiles, route declarations, existing tests, API descriptions and storage migrations by component. Record supporting sources and contradictions. A repository with a large frontend, a small order service and a worker should yield three hypotheses. Leave unknown components visible. Skip external references, project imports, hooks and install commands.

Ask the operator to confirm the components involved in one operation. For each, propose how to prepare, start, check readiness, reset data and stop. Offer a manual adapter when no template fits. Reserve every executable probe for an authorized [isolated environment](../security.md#required-pilot-controls). If a worker cannot be reset, identify the affected flows and stop before replay.

## Turn clues into reviewable steps

An [OpenAPI Link](https://spec.openapis.org/oas/v3.1.2.html#link-object) describes a possible transition whose invocation can still fail. [Arazzo](https://spec.openapis.org/arazzo/v1.1.0.html#step-object) expresses step dependencies and outputs, and distinguishes sending a message from confirmed delivery. Import these relationships as suggestions. If an API declares order creation followed by a lookup, ask which independent observation would establish that the purchase actually settled.

When declarations are sparse, let an operator demonstrate the operation on an isolated synthetic reference. [Playwright can record interactions](https://playwright.dev/docs/codegen), and its [traces can contain complete DOM snapshots and network details](https://playwright.dev/docs/trace-viewer). Use a fresh [browser context](https://playwright.dev/docs/browser-contexts) and separate disposable services. Enforce permitted actions and destinations outside the page. Stop before an unapproved write.

Capture only approved action IDs, fixture references, checkpoints and typed outcomes. Keep raw traces, authentication state and free text out of storage, exports and model requests. Block disclosure if filtering fails. For each proposed step, show whether it came from a declaration, test or demonstration. Track successful replay and owner approval separately.

## Preserve histories that reach the same screen

In [Bisim's reduction experiment](../engineering/comparison.md#shortening-a-reproduction-in-p1), removing the first Review and Back preserved the duplicate order but made the lost discount disappear. Merging paths by final screen would discard a decisive case.

Borrow [Hypothesis stateful testing](https://hypothesis.readthedocs.io/en/latest/stateful.html) techniques for chaining actions, restricting them by preconditions and reusing generated values. Model each transition with its actor, required state, action, expected effect and next state. Give each new resource a logical handle. Resolve that handle independently on each side so a later lookup uses the ID created there.

Vary one factor at a time initially. Compare direct checkout with a return to Review, wholesale with retail, and a completed purchase with a cancellation before Save. Prioritize owner-designated critical outcomes and unexplored transitions. Bound sequence length, writes and run time. Save the seed, ordered actions and unexplored branches. An uncertain write ends that attempt under the [recovery rules](../engineering/state.md#recover-after-an-interruption).

## Challenge inferred rules before migration

[Daikon's authors](https://plse.cs.washington.edu/daikon/faq.html) describe two limits of dynamic inference. The language of possible assertions can miss real properties, and narrow samples can suggest false ones. For each proposed rule, show its scope, supporting cases and attempted counterexamples.

One wholesale order at USD 90 fits both a fixed price and a 10% discount on USD 100. Try a held-out USD 200 subtotal and a retail control. Present the observed values to the process owner. Only that owner can decide whether a discount is required, limited by a cap or a legacy defect. Withhold unstable or contradictory references under the [behavior contract](../engineering/comparison.md#unstable-references-and-exceptions).

Before handing off the candidate, pin the approved rules, fixtures and dependencies outside the author's control. Require independent review of subsequent mappings and readers. A single Save may require two candidate actions. Preserve every required checkpoint and stop on [ambiguous controls](https://playwright.dev/docs/locators#strictness). A service call alone leaves any required browser step uncovered. Compare exact amounts, currency, item identity and multiplicity through [independent readers](compatibility.md#a-worked-example). If evidence is missing, withhold a pass even when the rewrite matches every observed screen.

Test each reader against known synthetic records before evaluating the rewrite. Include two identical orders and an unrelated order. A reader that collapses duplicates or includes another customer's purchase would distort the verdict. Keep a separate set of inputs with the verifier to challenge a patch that hardcodes the demonstrated values.

## Pilot tests that could change the decision

[Inozemtseva and Holmes](https://www.cs.ubc.ca/~rtholmes/papers/icse_2014_inozemtseva.pdf) found low to moderate correlation between code coverage and mutation detection after controlling for suite size across five Java systems. That study leaves business-flow recall unmeasured. Test discovery and discrepancy detection separately.

| Question | Proposed experiment | Reason to reject the approach |
| --- | --- | --- |
| Does demonstration add value? | Have owners privately list critical flows in three synthetic projects. Compare inspection alone with inspection plus one demonstration at equal review time. Divide the number of listed flows replayed twice from clean data by the frozen list size. Exclude the demonstrated flow from both counts in both groups. | No gain on unseen flows, or a gain that requires reviewing more suggestions than the agreed budget allows. |
| Does history matter? | Give direct replay and stateful generation equal run budgets. Hide a Back-dependent fault and a duplicate from the author. Include a harmless redesign and remove each reader in turn. | Miss either fault, fail the redesign on appearance alone or pass with missing evidence. |
| Is capture safe enough to continue? | Place synthetic private markers in fields and simulated responses. Include an unauthorized destination and an ambiguous Save. Inspect every retained record and attempted disclosure. | Any leaked marker, unauthorized request or ambiguous write. |

Publish per-project counts, review time, blocked cases and untested branches. Keep newly discovered operations outside the frozen denominator until independent review. These trials cannot qualify a stack pair for [A8](acceptance.md#delivery-tests).
