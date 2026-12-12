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

Use the [local diagnostic](../../bisim/reproduction.py) from a trusted full clone after [building the current image](../quickstart.md#start-from-a-trusted-clone). It accepts only the six bundled App revisions by their seven-character IDs and fixes Pages at `4968138`. For an installed package, add `--project PATH` to select the full clone. Each command is independent of the run registry, agents and viewer. It prints a bounded JSON summary and cannot approve a patch.

```sh
python -m bisim.reproduction --candidate bf82756 --flow wholesale --reduce
python -m bisim.reproduction --candidate 1c9ef49 --flow wholesale --reduce
```

`--reduce` submits synthetic orders. It first runs the full sequence, then tries removing the initial Review and Back together. This is the only removable pair that preserves customer selection, Review, Save and confirmation in this checkout. Each trial uses the same frozen sources and seed, two fresh references and a fresh candidate. Each observation gets a separate browser, server and SQLite volume. Unstable references block candidate replay.

The four-step sequence is retained only when **two complete trials** reproduce the original first difference at the same checkpoint, field, expected value and actual value. Missing evidence, redacted identifiers, an interrupted trial or a changed difference keep the six steps. The exit code follows the original comparison, including exit 1 for both examples. Reduced observations never replace a normal trace or satisfy a required suite. Other apps may have different removable actions.

| Wholesale case | Full path | Direct path, two trials | Reproduction |
| --- | --- | --- | --- |
| Duplicate `bf82756` | Save stored two orders instead of one | Same count violation twice | Four steps |
| Lost discount `1c9ef49` | Save stored 10000 cents instead of 9000 | Both stored 9000 cents | All six steps, including Back |

## Save intent and route evaluation

```sh
python -m bisim.reproduction --candidate 9944233 --flow wholesale --preview-save
python -m bisim.reproduction --candidate fcccaeb --flow wholesale --preview-save
```

The [preview](../../runtime/reproduction.cjs) checks a single intent in two disposable environments in sequence. It runs through the second Review, blocks non-GET browser requests and uses a Playwright trial click to test each purchase control without submitting either order. The two sides must reach the same step with matching totals and unique, actionable controls. The fixed revision mapped Save to Confirm purchase (exit 0). Two matching candidate controls on `fcccaeb` blocked the intent (exit 2). Neither result verifies persistence. Keep interactive purchases disabled. A later session could change between the checks and the actual clicks, and one side could commit before the other fails.

The preview also tests a hypothetical ceiling for each signal on `/` using that run's reference as the limit. It samples after selecting the customer. `above_reference` lists increases or is null if either sample is unavailable. These signals have no effect on mapping, comparison or CI.

| Signal | Pages `4968138` | App `9944233` |
| --- | ---: | ---: |
| Script response body bytes | 1,953,132 | 3,319,028 |
| Buttons with no accessible name | 0 | 0 |
| Missing title or description fields | 1 | 1 |

This sample used Windows with Linux containers, Node 24.24.0 and Chromium 158.0.8127.107. Development bundles vary. Script bodies exclude inline code and headers. Button names and metadata presence provide limited checks of accessibility and search metadata. Keep limits advisory until a rule owner approves the route, production build, sampling procedure and thresholds. A faster route cannot offset a functional failure.

Run the [tests](../../tests/test_reproduction.py) with `BISIM_E2E=1 python -m unittest discover -s tests -p test_reproduction.py -v` or use the [PowerShell pattern](../quickstart.md#run-the-acceptance-suite).
