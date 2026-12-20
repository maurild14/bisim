# Claude Code

[Install and test the project connection](connection.md). Explicit invocation uses `/bisim`. Keep the separate `bisim worker claude` terminal open while the client requests comparisons. The [native acceptance adapter](../../tests/live_claude.py) exercises Claude Code with a temporary home, a project-local MCP registration, and a scripted loopback response.

## P0 · Claude Code requests verification

**CL1 · Project skill.** Generate `.claude/skills/bisim/SKILL.md` from the instructions shared with [Codex](codex.md). Use [Claude Code’s native skill activation](https://code.claude.com/docs/en/skills) and verify explicit invocation in a fresh session. Opening a project must never start a repair.

**CL2 · Local MCP connection.** Register the same [MCP server](mcp.md) over `stdio` with local scope for the selected project. Sharing the [MCP configuration](https://code.claude.com/docs/en/mcp) through `.mcp.json` requires an explicit choice. Preview the resolved path, arguments, file changes, and broader scope before writing. Exclude credentials and personal paths. Bisim’s own repository ignores this file by default.

**CL3 · Diagnostics.** Use [MCP status and tool discovery](https://code.claude.com/docs/en/agent-sdk/mcp) to distinguish four states. The server can be absent, awaiting approval, connected without tools, or operational. Record a verified tool call separately. If permission is denied, end the operation and explain why. Never retry through a channel with broader access.

## P1 · Bisim requests a patch

From a trusted project with `bisim` on the search path, run `bisim view --session claude`. Open [supervised repair](repair.md), review the file and failure, and choose **Start Claude Code session**. The [launcher](../../bisim/session.py) opens a new interactive terminal in the project and supplies the task as the initial prompt.

Install the official Claude Code CLI outside the project. The launcher checks [`claude auth status --json`](https://code.claude.com/docs/en/cli-reference) for an existing Claude.ai login. It suppresses the status output. API keys, third-party providers, and unrecognized status responses block automatic launch. Sign in directly in Claude Code and review [Anthropic's authentication guidance](https://code.claude.com/docs/en/legal-and-compliance).

The prompt instructs Claude Code to fetch the approved source and normalized failure using `bisim proposal`, then pipe one complete UTF-8 replacement to the same command with `--submit`. The handoff gives Claude Code no permission to edit the checkout or approve the result. The interactive client retains its normal project access. Review its trust prompts, instructions, enabled tools, and account limits before use. Other files it reads can reach the provider.

On Windows, look for **Bisim – Claude Code repair** when Windows Terminal is available. A plain console is the fallback. Automatic launch also supports a Linux desktop with GNOME Terminal, Konsole, or xterm. Choose **Use existing chat** or copy the task into a signed-in project session if launch fails. Keep the viewer open during verification. Stopping the attempt closes the proposal in Bisim. Stop the interactive client separately.

The [client tests](../../tests/test_repair_providers.py) use an isolated Claude Code profile with a scripted loopback response. The [launcher tests](../../tests/test_session.py) simulate account checks and terminal creation. Neither uses a personal account. See the [native test environment](../../CONTRIBUTING.md#test-native-clients).

```sh
BISIM_CLIENT_E2E=1 python -m unittest discover -s tests -p test_repair_providers.py -k claude -v
```
