# Claude Code

[Install and test the project connection](connection.md). Explicit invocation uses `/bisim`. Keep the separate `bisim worker claude` terminal open while the client requests comparisons. The [native acceptance adapter](../../tests/live_claude.py) exercises Claude Code with a temporary home, a project-local MCP registration, and a scripted loopback response.

## P0 · Claude Code requests verification

**CL1 · Project skill.** Generate `.claude/skills/bisim/SKILL.md` from the instructions shared with [Codex](codex.md). Use [Claude Code’s native skill activation](https://code.claude.com/docs/en/skills) and verify explicit invocation in a fresh session. Opening a project must never start a repair.

**CL2 · Local MCP connection.** Register the same [MCP server](mcp.md) over `stdio` with local scope for the selected project. Sharing the [MCP configuration](https://code.claude.com/docs/en/mcp) through `.mcp.json` requires an explicit choice. Preview the resolved path, arguments, file changes, and broader scope before writing. Exclude credentials and personal paths. Bisim’s own repository ignores this file by default.

**CL3 · Diagnostics.** Use [MCP status and tool discovery](https://code.claude.com/docs/en/agent-sdk/mcp) to distinguish four states. The server can be absent, awaiting approval, connected without tools, or operational. Record a verified tool call separately. If permission is denied, end the operation and explain why. Never retry through a channel with broader access.

## P1 · Bisim requests a patch

- **Session.** Use the [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview) in TypeScript or Python to start a query in the candidate copy. Load only approved settings, servers, and tools. Record events, the session ID, and the result. When [resuming by ID](https://code.claude.com/docs/en/agent-sdk/sessions), revalidate the context if the project or revision changed. If the final result event is missing, reconcile the files and session state before retrying.
- **Permissions.** Combine [SDK rules and callbacks](https://code.claude.com/docs/en/agent-sdk/permissions) with process, filesystem, and network restrictions. A preauthorized tool may run without invoking a callback. In unattended mode, deny actions that need a human decision and record the reason.
- **Alternative.** [Non-interactive mode](https://code.claude.com/docs/en/headless) supports structured output. It can load directory settings and skip the usual trust prompts. Start in a clean environment, declare the allowed configuration sources, and follow [Claude Code’s security guidance](https://code.claude.com/docs/en/security).
- **Identity and cost.** The user’s interactive session stays in their client. Under [Anthropic’s SDK policy](https://code.claude.com/docs/en/agent-sdk/overview), third-party products need prior approval to offer access through claude.ai accounts or rate limits. Use authorized API credentials for managed runs. When the quota runs out, stop the [repair attempt](repair.md) and retain the results.
