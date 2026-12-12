# Codex

[Install and test the project connection](connection.md). Explicit invocation uses `$bisim`. Keep the separate `bisim worker codex` terminal open while the client requests comparisons. The [native acceptance adapter](../../tests/live_codex.py) runs Codex App Server in a temporary trusted project, checks skill expansion, and verifies client-side approval and denial.

## P0 · Codex requests verification

**CX1 · Project skill.** Install the [Codex skill](https://developers.openai.com/codex/skills/) at `.agents/skills/bisim/SKILL.md` in the selected project. Generate its shared instructions from the same source as the [Claude Code skill](claude-code.md). Explain how to select a flow, invoke the [CLI](../engineering/cli.md), interpret errors, and summarize the first confirmed difference. Let the user invoke the skill explicitly. CI must run independently of the model’s choice to use the skill.

**CX2 · Local MCP connection.** Register a pinned version of the installed [MCP server](mcp.md) over `stdio`. For a trusted project, preview the path, scope, and proposed changes to the [MCP configuration](https://developers.openai.com/codex/mcp/) in `.codex/config.toml`. Ask for confirmation before writing. Check the tool inventory and verify a test call. If policy blocks MCP, offer the CLI only when policy independently allows it.

**CX3 · Permissions.** The [non-interactive mode guide](https://developers.openai.com/codex/noninteractive/) explains that project MCP servers can run commands outside the agent’s sandbox. The server must independently validate the caller, restrict access to the authorized project root, and accept only declared operations. Keep Codex [approval and sandbox controls](https://developers.openai.com/codex/agent-approvals-security/) in effect.

## P1 · Bisim requests a patch

From a trusted project with `bisim` on the search path, run `bisim view --session codex`. Open [supervised repair](repair.md), review the file and failure, and choose **Start Codex session**. The [launcher](../../bisim/session.py) opens a new interactive terminal in the project and supplies the task as the initial prompt.

Install the official Codex CLI outside the project. The launcher checks [`codex login status`](https://developers.openai.com/codex/cli/reference/) for an existing ChatGPT login. It suppresses the status output and selects the built-in OpenAI provider for this session. API-key logins and unrecognized status responses block automatic launch. Manage your account directly in Codex.

The prompt instructs Codex to fetch the approved source and normalized failure using `bisim proposal`, then pipe one complete UTF-8 replacement to the same command with `--submit`. The handoff gives Codex no permission to edit the checkout or approve the result. The interactive client retains its normal project access. Review its trust prompts, instructions, enabled tools, and account limits before use. Other files it reads can reach the provider.

Automatic launch supports a Windows console or a Linux desktop with GNOME Terminal, Konsole, or xterm. Choose **Use existing chat** or copy the task into a signed-in project session if launch fails. Keep the viewer open during verification. Stopping the attempt closes the proposal in Bisim. Stop the interactive client separately.

The [client tests](../../tests/test_repair_providers.py) use an isolated Codex profile with a scripted loopback response. The [launcher tests](../../tests/test_session.py) simulate account checks and terminal creation. Neither uses a personal account. See the [native test environment](../../CONTRIBUTING.md#test-native-clients).

```sh
BISIM_CLIENT_E2E=1 python -m unittest discover -s tests -p test_repair_providers.py -k codex -v
```
