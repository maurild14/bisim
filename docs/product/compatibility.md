# Comparing different web stacks

**The unit of comparison is a business operation.** One team might move wholesale checkout from Python and Django to TypeScript and Next.js. Another might keep the UI and rewrite just the order service from Java to Go. These are intended use cases. Neither pair has passed the real-project acceptance test.

## What makes two versions comparable?

| Requirement | What each side supplies | What must match |
| --- | --- | --- |
| Lifecycle | Its own dependencies and instructions for preparation, startup, readiness, data reset, and shutdown. | The same logical starting state, recreated independently. |
| Actions | A mapping from each step ID to a UI control or HTTP operation. | The user's intent and the observable checkpoint. |
| Evidence | An authorized reader for the actual outcome in that version's storage. | Normalized values, units, currency, item identity, and order count. |

A step called **Save** can map to a “Save” button on the reference and “Confirm purchase” on the candidate. It can also map to an HTTP operation for an API-only flow. Use [Playwright locators](https://playwright.dev/docs/locators) to identify controls by role and accessible name, or [API requests](https://playwright.dev/docs/api-testing) to exercise an authorized endpoint. Stop on ambiguity.

## A worked example

An illustrative contract expects one order for the synthetic item `SKU-01`. Each reader converts its own representation before the [comparator](../engineering/comparison.md) sees the result.

| Field | Reference | Candidate | Comparable value |
| --- | --- | --- | --- |
| Amount | 9,000 cents | 90.00 dollars | 9,000 minor units |
| Currency | USD | USD | USD |
| Item | One unit of `SKU-01` | One unit of `SKU-01` | Same item and quantity |
| Orders | One row | One order object | One order |

Use exact monetary conversion with an explicit currency. Two USD 90 orders violate the count rule even when both amounts match. A USD 100 write breaks the amount rule even when both screens show USD 90. If a required reader is unavailable, record the coverage gap and withhold approval. Without a confirmed violation, the result is **inconclusive**.

## What the cross-language trial established

The PRD describes two hand-built synthetic stores. Python 3.12 persisted orders in SQLite. TypeScript on Node.js 24 used JSON files. Playwright drove both interfaces in Chrome. An external program read and compared the saved orders. Each case started from independent data and ran three times.

| Case | Candidate evidence | Observed verdict |
| --- | --- | --- |
| Correct wholesale discount | One USD 90 order | Pass, 3/3 |
| Lost discount | One USD 100 order despite showing USD 90 | Regression, 3/3 |
| Duplicate | Two USD 90 orders | Regression, 3/3 |
| Missing read | No evidence of the write | Inconclusive, 3/3 |
| Retail control | One USD 100 order without a discount | Pass, 3/3 |

This trial leaves three questions open. Can an agent rewrite a real project, can the integration support its dependencies, and will other flows keep working? The [earlier experiments](experiments.md) have separate limits.

## When to advertise support

In P2 the team selects the destination language and framework and approves a plan per flow. The agent edits only the candidate. After each change, Bisim reruns that flow and its dependencies. The team reviews the results before proceeding.

Before listing a combination as supported, pass [A8](acceptance.md#delivery-tests) on a real rewrite with the comparator unchanged. Publish the exact versions, flows tested, and limitations. A synthetic trial alone cannot qualify a stack pair.
