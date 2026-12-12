# Codex

[Install and test the project connection](connection.md). Explicit invocation uses `$bisim`. Keep the separate `bisim worker codex` terminal open while the client requests comparisons. The [native acceptance adapter](../../tests/live_codex.py) runs Codex App Server in a temporary trusted project, checks skill expansion, and verifies client-side approval and denial.

## P0 · Codex requests verification

**CX1 · Project skill.** Install the [Codex skill](https://developers.openai.com/codex/skills/) at `.agents/skills/bisim/SKILL.md` in the selected project. Generate its shared instructions from the same source as the [Claude Code skill](claude-code.md). Explain how to select a flow, invoke the [CLI](../engineering/cli.md), interpret errors, and summarize the first confirmed difference. Let the user invoke the skill explicitly. CI must run independently of the model’s choice to use the skill.

**CX2 · Local MCP connection.** Register a pinned version of the installed [MCP server](mcp.md) over `stdio`. For a trusted project, preview the path, scope, and proposed changes to the [MCP configuration](https://developers.openai.com/codex/mcp/) in `.codex/config.toml`. Ask for confirmation before writing. Check the tool inventory and verify a test call. If policy blocks MCP, offer the CLI only when policy independently allows it.

**CX3 · Permissions.** The [non-interactive mode guide](https://developers.openai.com/codex/noninteractive/) explains that project MCP servers can run commands outside the agent’s sandbox. The server must independently validate the caller, restrict access to the authorized project root, and accept only declared operations. Keep Codex [approval and sandbox controls](https://developers.openai.com/codex/agent-approvals-security/) in effect.

## P1 · Bisim requests a patch

Enable [supervised repair](repair.md) only on a trusted host with the approved Codex executable on an absolute search path. Supply an [authorized service credential](https://developers.openai.com/codex/auth/) to the launcher through `BISIM_OPENAI_API_KEY`. Leave personal sessions in their own clients. The project skill and MCP connection grant no repair access.

The [adapter](../../bisim/repair_providers.py) launches [`codex exec`](https://developers.openai.com/codex/noninteractive/) with a fresh home, an empty working directory, a read-only sandbox and no project registration. It supplies the task over standard input. A single-use loopback relay holds the API key. It rebuilds the request for `https://api.openai.com/v1/responses` with `store=false`, the fixed instruction, approved file path and contents, and the normalized failure. It omits client metadata, tool definitions and local paths. The relay rejects redirects and tool requests.

The response must contain one [structured replacement](https://developers.openai.com/api/docs/guides/structured-outputs) for the approved file. The adapter requires a completed turn, a successful exit, and token counts. It hashes the thread identifier for the private record. Ephemeral threads cannot resume. An interruption requires fresh authorization. Check the provider account for any usage still pending.

The adapter limits a turn to 180 seconds and 8,192 output tokens. It estimates cost from [GPT-5.2 standard rates](https://developers.openai.com/api/docs/models/gpt-5.2) of USD 1.75 per million input tokens and USD 14 per million output tokens, rounding up to cents. A single request can exceed the remaining budget. Use an external spending control if a hard limit is required.

To test the [pinned client](../../tests/clients/package.json) without an account or Docker, run the following in the [test environment](../../CONTRIBUTING.md#test-native-clients). The scripted upstream exercises client behavior and error handling. Hosted model quality and billing remain untested.

```sh
BISIM_CLIENT_E2E=1 python -m unittest discover -s tests -p test_repair_providers.py -k codex -v
```
