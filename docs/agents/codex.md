# Codex

[Install and test the project connection](connection.md). Explicit invocation uses `$bisim`. Keep the separate `bisim worker codex` terminal open while the client requests comparisons. The [native acceptance adapter](../../tests/live_codex.py) runs Codex App Server in a temporary trusted project, checks skill expansion, and verifies client-side approval and denial.

## P0 · Codex requests verification

**CX1 · Project skill.** Install the [Codex skill](https://developers.openai.com/codex/skills/) at `.agents/skills/bisim/SKILL.md` in the selected project. Generate its shared instructions from the same source as the [Claude Code skill](claude-code.md). Explain how to select a flow, invoke the [CLI](../engineering/cli.md), interpret errors, and summarize the first confirmed difference. Let the user invoke the skill explicitly. CI must run independently of the model’s choice to use the skill.

**CX2 · Local MCP connection.** Register a pinned version of the installed [MCP server](mcp.md) over `stdio`. For a trusted project, preview the path, scope, and proposed changes to the [MCP configuration](https://developers.openai.com/codex/mcp/) in `.codex/config.toml`. Ask for confirmation before writing. Check the tool inventory and verify a test call. If policy blocks MCP, offer the CLI only when policy independently allows it.

**CX3 · Permissions.** The [non-interactive mode guide](https://developers.openai.com/codex/noninteractive/) explains that project MCP servers can run commands outside the agent’s sandbox. The server must independently validate the caller, restrict access to the authorized project root, and accept only declared operations. Keep Codex [approval and sandbox controls](https://developers.openai.com/codex/agent-approvals-security/) in effect.

## P1 · Bisim requests a patch

From a trusted project with `bisim` on the search path, run `bisim view --session codex`. Open [supervised repair](repair.md), review the file and failure, and choose **Start Codex session**. The [launcher](../../bisim/session.py) opens a new interactive terminal in the project and supplies the task as the initial prompt.

Install the official Codex CLI outside the project. The launcher checks [`codex login status`](https://developers.openai.com/codex/cli/reference/) for an existing ChatGPT login. It suppresses the status output and selects the built-in OpenAI provider for this session. API-key logins and unrecognized status responses block automatic launch. Manage your account directly in Codex.

The launcher asks the installed Codex app server for `model/list` and uses the signed-in account's default model and recognized reasoning effort. This lookup starts no conversation and includes no repair task. If the lookup fails or returns no usable default, the launcher leaves the terminal closed. This avoids inheriting a custom model that the ChatGPT account cannot run.

The new session requests a read-only sandbox and on-request approvals. With the agents extra installed, the launcher supplies a temporary [stdio server](mcp.md#repair-tools) using [Codex configuration overrides](https://developers.openai.com/codex/mcp/). Codex calls `read_repair` for the approved source and normalized failure, then `submit_repair` with one complete replacement. Neither tool runs a shell command or edits the checkout. Review the client's trust prompts, instructions, enabled tools and account limits before use. Other files it reads can reach the provider.

Look for **Bisim – Codex repair** when [Windows Terminal](https://learn.microsoft.com/en-us/windows/terminal/command-line-arguments) is available. The launcher keeps the title fixed and uses TOML literal strings so a second round of argument parsing preserves paths. A plain console is used when the terminal alias is unavailable or the command contains a separator or a double quote. No project or global configuration is saved.

If Codex asks to review hooks, the checkout demo works with **Continue without trusting**. Unapproved plugins can still display warnings. A successful `submit_repair` receipt means Bisim has the suggestion. Return to the viewer to see the test results and review the diff.

Automatic launch also supports a Linux desktop with GNOME Terminal, Konsole or xterm. **Use existing chat** and installations without the agents extra use the [proposal commands](repair.md#client-handoff). These require the client to have shell access and the installed verifier on its search path. If shell commands are unavailable, choose a new session with the agents extra. Keep the viewer open during verification. Stopping the attempt closes the proposal in Bisim. Stop the interactive client separately.

The [client tests](../../tests/test_repair_providers.py) use an isolated Codex profile with a scripted loopback response. The [launcher tests](../../tests/test_session.py) simulate account checks and terminal creation. Neither uses a personal account. See the [native test environment](../../CONTRIBUTING.md#test-native-clients).

```sh
BISIM_CLIENT_E2E=1 python -m unittest discover -s tests -p test_repair_providers.py -k codex -v
```
