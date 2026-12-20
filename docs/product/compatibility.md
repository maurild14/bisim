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

## Field Paper rewrite

**Under evaluation · JavaScript / Next.js Pages Router → Python / Flask.** The [checkout exercise](../quickstart.md#compare-the-flask-rewrite) runs the bundled Field Paper store at `4968138` against its rewrite at `224eceb`. The [Flask server](../../examples/python-store/checkout.py) renders the order summary, computes prices and commits the order. [Browser JavaScript](../../examples/python-store/templates/checkout.html) handles selection, review, Back and submission. The [adapter](../../bisim/source.py) maps **Save** to **Place order**.

The [A8 tests](../../tests/test_python_store.py) ran six cases in 17 isolated browser sessions. Each case started with two clean reference purchases. Where the reference qualified, the candidate made its own purchase on a fresh volume. Both stores use the same SQLite schema, so the [read-only observer](../../runtime/reader.cjs) can inspect each database independently. The [comparator](../../bisim/comparison.py) stayed unchanged at Git blob `617675d82a0442b192f359a14b9726d2d2b0829e`.

| Case | Observed evidence | Verdict |
| --- | --- | --- |
| Wholesale | Review and confirmation showed USD 90. One unit of `SKU-01` persisted in one USD 90 order. | Pass |
| Retail | Review and confirmation showed USD 100. One unit of `SKU-01` persisted in one USD 100 order. | Pass |
| Lost discount | Confirmation showed USD 90. One order stored USD 100. | Regression at Save · amount |
| Duplicate | Confirmation showed USD 90. Two orders stored USD 90 each. | Regression at Save · count |
| Missing reference reader | No independent reference read. Bisim skipped the candidate. | Inconclusive |
| Missing candidate reader | Confirmation showed USD 90. The saved order remained unverified. | Inconclusive |

Both faults changed only the Python write in a disposable copy. All three confirmation screenshot hashes matched within each faulty case. The controls returned HTTP 201 for every purchase. Both missing-reader cases left coverage incomplete.

| Component | Tested versions |
| --- | --- |
| Windows host with Linux containers | Python 3.12.10, Docker Engine 29.8.1 |
| Reference | Node.js 24.24.0, Next.js 16.5.1, React and React DOM 19.3.1 |
| Candidate | Python 3.14.11, Flask 3.1.3 |
| Browser and storage | Playwright Core 1.66.0, Chromium 158.0.8127.107, SQLite 3.54.1 in Python and Node.js |

This covers the two synthetic flows, one item and one currency on local Docker. The [runtime build](../../runtime/Dockerfile) obtains Python, Flask and Chromium from Alpine, so rebuilds can change versions. An independent project with its own dependencies, authorized readers and approved isolation still needs to pass [A8](acceptance.md#delivery-tests) before this pair qualifies for broader support.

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
