# Maintaining project context

The agent harness manages sessions, tools, and permissions. The repository holds the decisions and checks a new contributor or session needs to resume work.

## Read by task

1. Start with [AGENTS.md](../AGENTS.md) or [CLAUDE.md](../CLAUDE.md). Check Git status and choose one outcome in the [implementation plan](implementation.md).
2. Open the relevant contract and [acceptance criterion](product/acceptance.md). For a duplicate after interruption, start with [recovery](engineering/state.md) and A5. For a new language pair, start with [compatibility](product/compatibility.md) and A8. Read [security](security.md) when an action or data boundary changes.
3. Check a synthetic example and its control. Record the outcome, limits, next step, and link to the change in the existing plan item. Use Git history for chronology.
4. Keep unresolved decisions open. Once resolved, update the owning document and link it from the plan. Keep session notes and raw artifacts outside the public tree.

## Where to edit

| Change | Authoritative location |
| --- | --- |
| Expected behavior | The relevant page in the [PRD index](README.md). Link it wherever else the rule applies. |
| Evidence needed for a release | The matching [acceptance row](product/acceptance.md). Preserve its ID. |
| Progress or pending choices | The existing [phase or decision](implementation.md). Documenting a feature leaves its implementation checkbox open. |
| Instructions shared by both clients | Edit only [AGENTS.md](../AGENTS.md), sync the mirror, and review the diff. |
| Temporary state, traces, sessions, private evidence | Restricted storage outside the repository, subject to the retention policy. |

The root files follow the discovery conventions of [Codex](https://developers.openai.com/codex/guides/agents-md) and [Claude Code](https://code.claude.com/docs/en/memory). Each file stands on its own. A byte-identical mirror makes privacy, language, and design visible to both clients even without imports or symlinks.

## Check the guides

From the repository root, first review any direct changes to `CLAUDE.md`. To regenerate the mirror after changing `AGENTS.md`, run the following command.

```sh
python -I scripts/context.py --sync
```

The command only writes the mirror if it is missing or different. The [CI workflow](../.github/workflows/ci.yml) runs the [standard checks](../CONTRIBUTING.md#local-checks) on GitHub. The isolated checkout pilot and native Codex and Claude Code suites run only on pushes to `main`.

Use inline Markdown links with exact-case relative paths and unique headings for local destinations. The checker verifies the opening principles, identical guides, links, headings, direct index coverage, and five ordered phase headings. It does not judge translations, validate external services, or detect every disclosure. Review content, public metadata, and screenshots manually against the [security policy](../SECURITY.md).

## Design rationale

- [OpenAI on harness engineering](https://openai.com/index/harness-engineering/) informs the small entry points, versioned documentation, and mechanical checks.
- [Anthropic on context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) informs task-specific retrieval using descriptive file paths.
- [Anthropic on long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents) informs small verifiable increments and continuity through progress records and Git.
