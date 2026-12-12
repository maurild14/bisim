# Claude Code

[Install and test the project connection](connection.md). Explicit invocation uses `/bisim`. Keep the separate `bisim worker claude` terminal open while the client requests comparisons. The [native acceptance adapter](../../tests/live_claude.py) exercises Claude Code with a temporary home, a project-local MCP registration, and a scripted loopback response.

## P0 · Claude Code requests verification

**CL1 · Project skill.** Generate `.claude/skills/bisim/SKILL.md` from the instructions shared with [Codex](codex.md). Use [Claude Code’s native skill activation](https://code.claude.com/docs/en/skills) and verify explicit invocation in a fresh session. Opening a project must never start a repair.

**CL2 · Local MCP connection.** Register the same [MCP server](mcp.md) over `stdio` with local scope for the selected project. Sharing the [MCP configuration](https://code.claude.com/docs/en/mcp) through `.mcp.json` requires an explicit choice. Preview the resolved path, arguments, file changes, and broader scope before writing. Exclude credentials and personal paths. Bisim’s own repository ignores this file by default.

**CL3 · Diagnostics.** Use [MCP status and tool discovery](https://code.claude.com/docs/en/agent-sdk/mcp) to distinguish four states. The server can be absent, awaiting approval, connected without tools, or operational. Record a verified tool call separately. If permission is denied, end the operation and explain why. Never retry through a channel with broader access.

## P1 · Bisim requests a patch

Enable [supervised repair](repair.md) only on a trusted host with the approved Claude Code executable on an absolute search path. Supply an authorized service credential to the launcher through `BISIM_ANTHROPIC_API_KEY`. Keep the user's interactive account separate. Review [Anthropic's SDK policy](https://code.claude.com/docs/en/agent-sdk/overview) before offering access to others. The project skill and MCP connection grant no repair access.

The [adapter](../../bisim/repair_providers.py) starts [`claude --print`](https://code.claude.com/docs/en/headless) in an empty working directory with a temporary home. It uses bare and restricted modes, an empty tool list, strict MCP configuration, and no project settings or session persistence. Review any machine-wide managed policies before use. The client receives the task on standard input and a single-use token for a loopback relay.

The relay uses the service key only for `https://api.anthropic.com/v1/messages`. It sends the fixed instruction, approved file path and contents, and normalized failure with a [structured output schema](https://platform.claude.com/docs/en/build-with-claude/structured-outputs). It omits client metadata, tool definitions and local paths. Redirects and tool requests stop the attempt. The adapter requires a successful result and exit, token counts, and one replacement matching the approved path. It hashes the session identifier for the private record. An interrupted session requires fresh authorization.

The client receives the remaining dollar budget. The adapter limits a turn to 180 seconds and 8,192 output tokens. It estimates cost from [Claude Sonnet 4.6 standard rates](https://platform.claude.com/docs/en/models/overview) of USD 3 per million input tokens and USD 15 per million output tokens, rounding up to cents. A single request can exceed the remaining budget. Use an external spending control if a hard limit is required. Confirm any pending usage with the provider.

To test the [pinned client](../../tests/clients/package.json) without an account or Docker, run the following in the [test environment](../../CONTRIBUTING.md#test-native-clients). The scripted upstream exercises client behavior and error handling. Hosted model quality and billing remain untested.

```sh
BISIM_CLIENT_E2E=1 python -m unittest discover -s tests -p test_repair_providers.py -k claude -v
```
