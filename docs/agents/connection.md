# First connection on a clean machine

Run this acceptance procedure separately for [Codex](codex.md) and [Claude Code](claude-code.md) in a synthetic project. Use the same revisions and case for both clients. Keep both sanitized diagnostic reports as private compatibility evidence.

## Who starts each operation

| Mode | Call sequence | What the user should see |
| --- | --- | --- |
| Terminal | Developer → CLI → new or existing project coordinator | A verifiable result without an AI session or provider key. |
| Agent with terminal access | Agent → project skill → CLI with structured output | A failure summary in the conversation and a local link to the same report. |
| Agent with MCP | Client → local MCP server → coordinator | Available tools, authorized scope, progress, and the same result as the terminal. |
| Managed repair in P1 | Coordinator → SDK with fresh context → patch → new comparison | Provider, attempt, permission, remaining budget, and differences from the previous attempt. |

## P0 acceptance procedure

1. **Install.** Choose a client and connection method. Preview the changes through [CLI operation C3](../engineering/cli.md), cancel, and verify that no files changed. Then confirm installation and repeat it. Compare against the original configuration. Installing twice must preserve unrelated files and settings without duplicate entries or unintended global registration.
2. **Verify.** Start a fresh session if the client requires it. Ask the agent to “Compare the wholesale checkout flow and explain the first difference.” Confirm that exactly one run starts, the agent receives the saved amount, and the report opens at **Save**. Check installation, tool discovery, and a verified call separately. Explicitly repeat the case and check the link to the original run.
3. **Recover.** Close the session during a run. Start another session, retrieve the run ID from history, and resume inspection. Revoke project access and confirm that the client receives no evidence. Also test permission denial and an incompatible protocol version.
4. **Disconnect.** Remove only the registrations Bisim created. A new session should no longer offer those tools. The standalone CLI must still verify the flow, and existing reports must retain their original retention policy.

For each client, record the versions, connection method, scope, outcome of each step, and reason for any interruption. Phase 2 checks [A2](../product/acceptance.md). In Phase 3, verify that the viewer opens the same step and agrees with the CLI and MCP on the verdict, coverage, and first difference for A1.
