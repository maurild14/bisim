# Codex

[Install and test the project connection](connection.md). Explicit invocation uses `$bisim`. Keep the separate `bisim worker codex` terminal open while the client requests comparisons. The [native acceptance adapter](../../tests/live_codex.py) runs Codex App Server in a temporary trusted project, checks skill expansion, and verifies client-side approval and denial.

## P0 · Codex requests verification

**CX1 · Project skill.** Install the [Codex skill](https://developers.openai.com/codex/skills/) at `.agents/skills/bisim/SKILL.md` in the selected project. Generate its shared instructions from the same source as the [Claude Code skill](claude-code.md). Explain how to select a flow, invoke the [CLI](../engineering/cli.md), interpret errors, and summarize the first confirmed difference. Let the user invoke the skill explicitly. CI must run independently of the model’s choice to use the skill.

**CX2 · Local MCP connection.** Register a pinned version of the installed [MCP server](mcp.md) over `stdio`. For a trusted project, preview the path, scope, and proposed changes to the [MCP configuration](https://developers.openai.com/codex/mcp/) in `.codex/config.toml`. Ask for confirmation before writing. Check the tool inventory and verify a test call. If policy blocks MCP, offer the CLI only when policy independently allows it.

**CX3 · Permissions.** The [non-interactive mode guide](https://developers.openai.com/codex/noninteractive/) explains that project MCP servers can run commands outside the agent’s sandbox. The server must independently validate the caller, restrict access to the authorized project root, and accept only declared operations. Keep Codex [approval and sandbox controls](https://developers.openai.com/codex/agent-approvals-security/) in effect.

## P1 · Bisim requests a patch

The coordinator starts Codex through an authorized automation interface during [supervised repair](repair.md). In an interactive session, the user retains control of their identity in the client. For automation, use an [authorized Codex identity](https://developers.openai.com/codex/auth/) and narrowly scoped service credentials. Never copy a personal session.

| Interface | When to use it | What to retain |
| --- | --- | --- |
| [Codex SDK](https://developers.openai.com/codex/sdk/) | Preferred way to start a thread in the candidate copy, send the task, and resume by thread ID. | The link between the attempt, provider, revision, and thread. |
| [Non-interactive mode](https://developers.openai.com/codex/noninteractive/) | Short tasks in an isolated process. Read one JSON event per line. | Confirmation that the process finished and the patch for independent verification. |
| [App Server](https://developers.openai.com/codex/app-server/) | Clients that need conversation, interactive approvals, or interruption. Use local transport and validate the installed version’s schema. | Conversation state, approval decisions, and the reason the thread closed. |

If the event stream ends without confirmation, mark the attempt as interrupted, retain the thread ID and state, and check for a partial patch. Reopening the report must preserve the evidence. If the thread no longer exists, offer to create another on the recorded revision and obtain fresh authorization.
