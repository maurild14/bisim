# What a migration must preserve

Bisim checks whether the same business operation produces the agreed outcome on two runnable versions of a web application. The team chooses the destination and approves the rules. A developer or a coding agent rewrites the candidate. Bisim runs both versions and identifies the first observable difference.

A pass covers the approved cases, rules, and environment recorded for that run. It leaves untested behavior explicitly uncovered. It cannot establish that two applications are equivalent in every respect.

## Who makes each decision?

| Role | What the evidence should tell them |
| --- | --- |
| Developer | Which step changed, how to reproduce it, and which flows to rerun after a fix. |
| Process owner | Which outcomes are mandatory and which differences the migration may introduce. |
| Technical reviewer | Which revisions and data were tested, and what remained unverified. |
| Platform and security teams | Which process executed code, which data left the environment, and who authorized each operation. |

## First pilot

The [runnable checkout](../quickstart.md) implements this sequence with the published synthetic order. Real teams supply their own approved rules and evidence sources.

The first test case follows a store migrating from Next.js Pages Router to App Router using the [incremental migration path](https://nextjs.org/docs/app/guides/migrating/app-router-migration). Other destinations must meet the [compatibility requirements](compatibility.md). A redesign or a different number of HTTP calls is acceptable for this flow.

1. **Agree on the order.** Sales and engineering select a synthetic wholesale customer. A 10% discount on a USD 100 subtotal must produce exactly one USD 90 order with the agreed items and currency.
2. **Establish a reference.** Choose a known revision and disposable test data. Start clean twice. If results differ or contradict the contract, hold the reference for human review.
3. **Compare both versions.** Review the order, go back, and confirm the purchase. Both screens show USD 90. If the candidate persists USD 100, the first confirmed difference is at **Save**. Give the developer the step and divergent field.
4. **Fix and review.** A display-only patch still fails. Once the stored order passes, CI reruns every required case on the exact proposed change. A human reviewer decides whether to merge.

The undiscounted retail purchase is a control. It should create one USD 100 order. A blanket fix that saves USD 90 for everyone fails this case.

## Delivery scope

| Priority | Commitment |
| --- | --- |
| P0 · Verification | An independent local CLI, Chromium, synthetic data, order readers, project skills for both clients, local MCP, a visual report, and CI verification. Screens and network traffic help investigate a result. |
| P1 · Supervised repair | Explicitly start Codex or Claude Code, review patches, preserve attempts, and shorten reproductions. Teams may agree on per-route limits for JavaScript transferred, accessibility, and search metadata. A performance gain cannot offset a functional failure. |
| P2 · Expansion | A team-approved plan for each flow to the chosen destination, additional languages, APIs and browsers, assisted flow discovery, and shared execution. Each advertised combination must pass [A8](acceptance.md#delivery-tests). |

The pilot starts with two executable versions. It excludes automatic rewrites of entire applications, real customer data, actual charges, and production deployment. See the [five implementation phases](../implementation.md).
