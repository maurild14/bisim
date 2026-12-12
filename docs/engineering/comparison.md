# Behavior contract

A contract specifies a business operation, initial data, permitted steps, and the outcomes the customer needs to observe. Each rule has an owner, version, severity, and evidence source. An agent may propose rules. An authorized person approves them.

## Wholesale checkout

In the [pilot](../product/pilot.md), the final checkpoint is **Save**. The wholesale customer receives a 10% discount on USD 100. Both versions must persist exactly one order for USD 90, with the agreed items and currency.

An authorized reader might see integer cents in one store and decimal dollars in another. Both readers must report USD 90.00 as 9000 cents with currency `USD`. The displayed symbol alone cannot establish currency.

| Both screens show | Reference stores | Candidate stores | Conclusion at Save |
| --- | --- | --- | --- |
| USD 90 | One order for USD 90 | One order for USD 100 | Amount regression. A display-only fix still fails. |
| USD 90 | One order for USD 90 | Two orders for USD 90 each | Order count regression, even though both amounts are correct. |
| USD 90 | One order for USD 90 | Unknown because the reader is unavailable | Persistence is unverified. The result is inconclusive unless another violation is confirmed. |
| USD 90 | One order for USD 90 | One order for USD 90 | Check currency, items, and all other mandatory rules before reporting a pass. |

## Comparison procedure

1. **Prepare.** Pin both revisions and their respective dependencies. Fix browser version, locale, time zone, clock, seed, and external services. Create independent copies of the same initial business state. [Playwright browser contexts](https://playwright.dev/docs/browser-contexts) isolate cookies and browser storage. Isolate databases, queues, and services separately. Run the reference twice from clean data to establish stability.
2. **Replay.** Resolve the agreed action on each side. For example, Save and Confirm purchase can represent the same step. Use [Playwright locators](https://playwright.dev/docs/locators) by role, accessible name, or agreed identifier, or map the step to an authorized [HTTP operation](https://playwright.dev/docs/api-testing). If the mapping is ambiguous, stop the case and record incomplete coverage.
3. **Observe.** Wait for a specified observable condition with a timeout. At each checkpoint, record the relevant screen state, navigation, and business outcome. After a write, read the saved state independently. A stub that always returns the expected amount invalidates a persistence check. Screenshots alone establish only partial visual coverage.
4. **Normalize.** Declare variable fields and allowed tolerances. Convert money to integer minor units with explicit currency. Preserve item identity, operation identity, counts, and meaningful ordering. Retain duplicate orders so the count check can detect them.
5. **Decide.** Evaluate both the approved contract and the approved reference. Report the first observable difference, rule, and permitted values. This identifies where the discrepancy became visible. Establishing its cause requires further investigation. Apply the [coverage rules](state.md#verdict-and-coverage) even when a regression is confirmed.

For a [cross-language migration](../product/compatibility.md), the two adapters supply equivalent actions and normalized evidence to this same procedure. [A8](../product/acceptance.md) requires a real rewritten flow and an unchanged comparator before announcing support for a language pair.

## Playback evidence

The [trusted observer](../../runtime/observer.cjs) records each side's completed steps in order. Match on `step` across versions. The two visits to Review have distinct IDs. Elapsed milliseconds use the observer's monotonic clock starting at navigation. They are independent of the fixed wall clock in the page.

| Step | Displayed total in USD cents | Additional evidence |
| --- | --- | --- |
| `select_customer` | After choosing a customer | |
| `review_initial` | First review | |
| `back` | After returning to checkout | |
| `review` | Second review | Mandatory Review checkpoint |
| `save` | Last reviewed total | First matching `POST` response as `create_order` plus HTTP status, when observed |
| `confirm` | Confirmation total | Final screen digest when available |

The viewer uses these normalized values for playback. A step's `network` field is null when no response was recorded. A missing step stays missing. Older runs may have no `trace` at all. The sequence contains no page text, requests, URLs, headers, images or executable content. Payment evidence comes from the separate SQLite reader.

The [comparator](../../bisim/comparison.py) validates each step's exact fields, order, elapsed time, amount, network shape, and agreement with the checkpoint totals. Unexpected data drops the whole trace and marks evidence invalid. A partial trace may explain an interrupted run but cannot establish a pass. Timing differences and additional HTTP calls do not decide the verdict.

## Unstable references and exceptions

If the reference changes between clean runs or violates the contract, leave approval pending. Correct the reference or review the rule with its owner. Never update a reference automatically after a failure.

An intentional change requires an approved exception naming the rule, rationale, scope, and expiration. Run a new comparison and show the exception in the report. Ignore expired exceptions and those outside the case's scope.

## Shortening a reproduction in P1

Remove actions and repeat from the same seed. Keep the shortest sequence found that reproduces the same violation twice. If reduction fails, preserve the original flow. This procedure cannot guarantee a mathematically minimal sequence.
