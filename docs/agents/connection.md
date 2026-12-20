# Connect Codex or Claude Code

For automatic jobs use the [private runner connection guide](auto.md). The manual integration below keeps its own permissions.

Use the [checkout quickstart](../quickstart.md) to build the image and verify a trusted full clone. The agent integration adds a project skill and a local MCP server. Each is optional. The standalone CLI continues to work without either.

## Install in one project

Activate a virtual environment and install from your trusted verifier clone. Keep that environment on `PATH` in every terminal that launches a client. The examples below use the synthetic store in that clone.

```sh
python -m pip install ".[agents]"
bisim init --reference 4968138 --candidate 1c9ef49 --write
bisim connect codex skill
bisim connect codex mcp
```

Replace `codex` with `claude` throughout to use Claude Code. Each preview describes one registration. Check the client, target, command, revisions, and permissions. `action` describes the client file and `access_change` describes the private grant. An unchanged file can accompany a permission change. Stop here to cancel. Confirm the changes you want.

```sh
bisim connect codex skill --confirm
bisim connect codex mcp --confirm
bisim worker codex
```

Leave the worker terminal open during comparisons. Its lifetime is independent of the agent session. It serves one project and client, using the private registry and local Docker engine. It has no listening network port. Closing a client leaves the worker running. Stopping the worker with Ctrl+C cancels pending work and requests cancellation of an active run. Restart the worker when you return.

In another terminal with the same environment, run `bisim doctor --client codex`. Look for a client version, `skill_installed`, `registered`, eight tools, `verified_call`, and `worker_ready`. The diagnostic launches the installed Bisim executable to test its stdio connection. The separate client check below verifies native discovery and permissions.

After upgrading Bisim, preview `bisim connect codex skill` again. An `update` replaces a previously installed copy only when its contents match the recorded version. Review the preview and append `--confirm` to apply it. Bisim leaves edited or unowned skills in place.

## Verify in a fresh session

Open the trusted project in your client and review its trust and tool prompts. Invoke `$bisim` in Codex or `/bisim` in Claude Code with this request.

> Compare the wholesale checkout flow and explain the first difference.

Expect one run and a difference at **Save**. The customer saw USD 90 and the order saved USD 100. Use `bisim inspect RUN_ID --json` to check the terminal record. Close the client during a second run, reopen it, and ask it to recover the run from history. Use the selected flows and verdict to identify the run. Reading history works with the worker stopped. An explicit repeat needs a worker and should produce a new ID linked to the original.

For the display-only patch, repeat setup in a separate clone with `--candidate 6e4c39e`. The same prompt should still report **Save**, USD 90 displayed, USD 100 stored, and retail omitted. Matching screenshots alone cannot establish that the saved amount is correct.

## Scope and removal

| Client | Project skill | MCP registration |
| --- | --- | --- |
| [Codex](codex.md) | `.agents/skills/bisim/SKILL.md` | Project `.codex/config.toml` |
| [Claude Code](claude-code.md) | `.claude/skills/bisim/SKILL.md` | Local project scope through the native Claude CLI. Explicit `--shared` selects `.mcp.json`. |

Shared registration contains a portable command and engine version. Each user must still approve access locally. Use the same `--shared` flag for removal. If both methods are installed, the skill prefers the authorized [MCP tools](mcp.md). With a CLI-only skill, shell permissions govern direct access to Bisim. Stop on a denial.

- To restrict an existing grant to its history, run `bisim connect codex mcp --read-only --confirm`. Existing pipes become invalid. New sessions can read that grant's runs. Five tools remain available. No worker is required for reads.
- To cut access immediately, use `bisim revoke codex --confirm`. The registration stays in place. Reauthorizing after revocation creates a fresh history scope. The terminal retains the original reports.
- Changing the approved revisions invalidates access. Review and confirm a new connection after `init --write`. Restart the worker and the client after changing permissions or versions.
- To preview removal, run `bisim disconnect codex mcp` and `bisim disconnect codex skill`. Append `--confirm` to apply each change. Bisim preserves unowned entries and refuses to overwrite edited ones. If cleanup is blocked, revoke access and review the conflicting entry manually.

## Troubleshooting

| Observation | Next action |
| --- | --- |
| `absent` | Check that the intended project and scope have a matching registration. |
| `awaiting_approval` | Review the pinned profile and local authorization. A revoked grant also produces this state. |
| `check_installation` or `unavailable` | Activate the trusted environment and check `bisim --version` and the installed agents extra. |
| `connected_without_tools` or `unverified` | Inspect the compatible client and server versions. Keep the comparison paused until the test call succeeds. |
| `operational` with `worker_ready` false | For new runs, start the worker in a separate terminal. Existing records remain accessible to authorized readers. |
| Client denies a call | Stop. The local diagnostic cannot override the client's approval policy. |

## First connection on a clean machine

Run this acceptance procedure separately for [Codex](codex.md) and [Claude Code](claude-code.md) in a synthetic project. Use the same revisions and case for both clients. Keep both sanitized diagnostic reports as private compatibility evidence.

## Who starts each operation

| Mode | Call sequence | What the user should see |
| --- | --- | --- |
| Terminal | Developer → CLI → new or existing project coordinator | A verifiable result without an AI session or provider key. |
| Agent with terminal access | Agent → project skill → CLI with structured output | A failure summary in the conversation and a local link to the same report. |
| Agent with MCP | Client → local MCP server → coordinator | Available tools, authorized scope, progress, and the same result as the terminal. |
| [Supervised repair](repair.md) | Reviewer → signed-in project session → one proposal → original case → full suite | Client, shared file, attempt history, differences, linked checks and a separate decision to apply. |

## P0 acceptance procedure

1. **Install.** Choose a client and connection method. Preview the changes through [CLI operation C3](../engineering/cli.md), cancel, and verify that no files changed. Then confirm installation and repeat it. Compare against the original configuration. Installing twice must preserve unrelated files and settings without duplicate entries or unintended global registration.
2. **Verify.** Start a fresh session if the client requires it. Ask the agent to “Compare the wholesale checkout flow and explain the first difference.” Confirm that exactly one run starts, the agent receives the saved amount, and the report opens at **Save**. Check installation, tool discovery, and a verified call separately. Explicitly repeat the case and check the link to the original run.
3. **Recover.** Close the session during a run. Start another session, retrieve the run ID from history, and resume inspection. Revoke project access and confirm that the client receives no evidence. Also test permission denial and an incompatible protocol version.
4. **Disconnect.** Remove only the registrations Bisim created. A new session should no longer offer those tools. The standalone CLI must still verify the flow, and existing reports must retain their original retention policy.

For each client, record the versions, connection method, scope, outcome of each step, and reason for any interruption. Phase 2 checks [A2](../product/acceptance.md). The [A1 parity test](../product/acceptance.md#review-and-recovery-results) checks that the viewer opens the same step and agrees with the CLI and MCP on the verdict, coverage and first difference.
