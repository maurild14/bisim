# Experiments before the pilot

The PRD records two independent experiments in section 1 and a [cross-language trial](compatibility.md#what-the-cross-language-trial-established) in section 2.1. These are historical observations. They do not establish accuracy on real projects, a complete migration, or the value of automated repair.

## Tool discovery

A temporary MCP server exposed a read-only tool over standard input and output. It returned synthetic values. Both clients used isolated configurations, separate from personal accounts. The test sent no tasks to a model.

| Client tested | Observation | Limit |
| --- | --- | --- |
| Codex CLI 0.166.0 via App Server | Listed the tool, invoked it explicitly in an ephemeral thread, and received 90 and 100. | Whether a model would choose the tool remains unknown. |
| Claude Code 2.1.345 via Agent SDK 0.3.346 | Reported a live connection and listed the same tool. | Claude neither invoked the tool nor generated code. |

The versions identify the test environment. See [MCP compatibility](../agents/mcp.md) for the protocol revisions and checks still required.

## Identical screens, different orders

Two local services used synthetic HTML forms and separate SQLite databases. Playwright 1.44.0 and Chrome 158 exercised checkout, review, back navigation, and saving. Each case ran six times against a reference that stored one order for 90. The experiment compared final PNGs and persisted records.

| Case | Identical PNGs | Violations detected |
| --- | ---: | ---: |
| Reference against itself | 6/6 | 0/6 |
| Shows 90, stores 100 | 6/6 | 6/6 |
| Stores two orders for 90 each | 6/6 | 6/6 |
| Fix stores one order for 90 | 6/6 | 0/6 |

## Open question

[Google's modernization walkthrough](https://codelabs.developers.google.com/automating-modernization-with-antigravity) and [Meticulous custom checks](https://app.meticulous.ai/docs/custom-checks) provide background on browser comparison and custom checks. The [P1 evaluation](acceptance.md#repair-value) will measure the combined value of approved business rules, persisted evidence, and supervised repair across providers.
