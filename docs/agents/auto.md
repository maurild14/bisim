# Autonomous agent connections

The [automatic path](../product/autonomous-migration-prd.md) uses [one resolver](../../bisim/auto_agents.py) for the viewer, CLI and worker. The [manual connection](connection.md) and the low-effort 0.6 text author retain their existing grants. A ready connection only establishes that the runner can discover an authorized client and a compatible local Docker engine. It does not establish that a particular repository can run or that the provider will accept a request.

## Connect from the local viewer

Open **Agent settings** in `bisim repo view` on a trusted desktop with the official clients installed. Choose **Connect Codex** to sign in with ChatGPT through the [native CLI](https://developers.openai.com/codex/auth/). Choose **Connect Claude Code** to enter an [Anthropic API key](https://platform.claude.com/settings/keys) in a masked desktop prompt (requires Python Tk). API charges are separate from Claude subscriptions. The viewer follows [Anthropic's integration rules](https://code.claude.com/docs/en/legal-and-compliance).

Choose a model to see its supported effort levels. Preferences survive reload in this tab. Discovery does not start a model turn. You can prepare settings before Docker is ready. Migrations still require the isolated worker below.

The local server keeps the Claude key in memory and gives Codex a private temporary login directory. The browser sends only an action and provider to the local connection endpoint. **Disconnect** releases that viewer's connection for future work. Active jobs retain their original access. Stop the viewer process when finished. Closing a tab alone does not stop it. After an abnormal exit a temporary login directory may remain. Revoke credentials with the provider if necessary. Hosted viewers and operator-managed connections use runner provisioning below.

## Provision a private runner

1. Use one trusted OS account per runner owner. Install the official client outside the projects and use a trusted, absolute executable search path. Keep unrelated MCP servers, skills, plugins and hooks out of the runner account, including managed policy. Do not let a server choose environment variables, commands or local directories. Remote production operation requires independent review.
2. Install a reviewed local Linux image with Python 3, a POSIX shell, coreutils and any approved offline development tools. Set `BISIM_AGENT_IMAGE` to the output of `docker image inspect python:3.12-slim --format '{{.Id}}'` or the equivalent immutable ID of the prepared image. Do not embed credentials or project content in it. The Python image used in the lab lacks Node. The independent checker uses separate runtime images. The default runtime requires gVisor (`runsc`). Docker Desktop requires `BISIM_REPO_ISOLATION=desktop` and independently reviewed source pins in `BISIM_REVIEWED_PINS`. Restrict desktop use to low-risk approved projects.
3. Configure at least one of the following connections **on the runner only**. Avoid shell history, logs, repository files, client JavaScript and shared environments. Keep the default per-owner authentication and billing agreements intact.
4. Run `bisim repo jobs capabilities` to inspect the connection without starting a model turn. In the viewer choose **Refresh** after a policy or account change. Use a fresh authorized Start to change the account, disclosed material or charge route.

| Provider | Connection, discovery and billing |
| --- | --- |
| Codex | On the account holder's own machine create an empty private directory. Select it as `CODEX_HOME` for a native [Codex login](https://developers.openai.com/codex/auth/) with ChatGPT. Point `BISIM_AGENT_CODEX_HOME` to the same absolute directory. Do not move an existing login cache. Keep custom configuration and instruction files out of that directory. Bisim requires a subscription login and checks the account through the [App Server](https://learn.chatgpt.com/docs/app-server). It pages through visible models, requires one unique default and uses the supported reasoning efforts for each. [Codex exec](https://developers.openai.com/codex/noninteractive/) receives the model and reasoning setting. Windows requires MXC with split read restrictions. |
| Claude Code | Choose one connection per runner. **Subscription:** on the owner's machine run `claude setup-token` and provide the long-lived token as `BISIM_AGENT_CLAUDE_TOKEN` through the runner's secret manager. The client receives it only as `CLAUDE_CODE_OAUTH_TOKEN` in a temporary environment, never in arguments. Bare mode never reads OAuth, so subscription sessions run without `--bare` but with a fresh empty configuration directory, no setting sources, hooks or slash commands, no built-in tools, a strict MCP allowlist and `dontAsk`. Bisim asks the Models API with the token and otherwise falls back to pinned `claude-*` identifiers present in the installed binary, marked as a `cli` catalog. **API key:** provision `BISIM_AGENT_CLAUDE_KEY`; the client runs in bare mode and the [Models API](https://platform.claude.com/docs/en/api/models/list) lists active models. Setting both is refused. Bisim intersects each model's effort support with the installed [CLI](https://code.claude.com/docs/en/cli-reference) options. Use only under the [applicable integration conditions](https://code.claude.com/docs/en/legal-and-compliance). The connection owner pays. |

Auto selects the first ready connection in Codex, Claude Code order. An explicit pin cannot fall through to a different billing route. Role overrides inherit common values. A different provider resets model and effort, while a changed model resets effort. A repair inherits the author settings. Claude Auto omits the corresponding flags when no default is reported. The worker checks the approved roles again before each launch. It stops if the provider, model, effort, client version, connection or billing route changed. Other catalog changes do not stop a job. Discovery is uncached, which adds latency but avoids sharing capabilities between accounts.

The runner can restrict explicit choices using comma-separated `BISIM_AGENT_CODEX_EFFORTS` or `BISIM_AGENT_CLAUDE_EFFORTS`. If a default is unknown or excluded under such a cap, select a permitted explicit level. Set `BISIM_AGENT_REQUIRE_TELEMETRY=1` to reject results missing either observed field. Some client versions report token usage without model or effort. In normal mode those fields remain unreported. A contradictory observation blocks submission. CLI arguments document the requested setting only.

## Let the agent work out an unfamiliar application

The web application profile needs no per-project recipe. Agents solve the problem inside a frame that the controller keeps.

1. The analyst reads the source and [proposes](../../bisim/app_contract.py) how to start the application, synthetic rows and the user journeys to check.
2. The controller installs the original in a [container without host files](../../bisim/app_reference.py), removes its outside network and [runs every journey twice](../../bisim/app_proposal.py). Journeys that fail or change between runs return to the analyst with the reason, up to three proposals in total.
3. The stable journeys, rows and start command are frozen before any code is written. Later roles can read but never change them.
4. A refused submission returns to its author once with the public reason. Failed checks show the expected and the actual text, and a candidate that cannot start shows its own error.
5. Delivery repeats the journeys on the installed package, then varies the text entered in them so that memorized answers fail.

Corrections use ordinary starts under the same limit. An application that writes data needs at least one journey whose write can be repeated. The receipt lists `checks_proposed_by_agent` because no person agreed those obligations, and `routes_unchecked` when a route was never reached. Committed databases stay out of the snapshot. Only their table definitions are read, so all rows are synthetic.

The original must start with `node`, use one SQLite file, listen on every interface and install with npm. Styles, images and scripts that run in the browser are not compared by appearance. Desktop mode still requires the reviewed source pin. Candidates run as ordinary processes on the runner until cold installation.

## Disclosure and recovery

Each [role workspace](../../bisim/auto_agents_workspace.py) is a new, non-root, networkless container without host mounts. A [stdio MCP bridge](../../bisim/auto_agents_bridge.py) offers a single shell tool in that container. The client receives a short navigation prompt. Inside the workspace read `job/goal.md` and the public plan. The author writes `work/project`. The analyst and reviewer write `work/findings`. All roles can experiment in `work/scratch`. Only the assigned output is collected. Existing destination file deletion is denied. Never place private evidence or agent credentials in these views. A content filter checks approved inputs, shell output and submitted files, including local `BISIM_PRIVATE_MARKERS`. Addresses under reserved `example` domains count as synthetic. It cannot reliably recognize every sensitive string. Keep the approved source scope narrow and use only authorized synthetic inputs.

Each role may make 100 workspace calls, each allowing 20 seconds with up to 32 KiB of output. The view and submitted tree each allow 512 UTF-8 files and 2 MiB. The job controller caps role starts and elapsed time. Multiple inference requests can occur within one start. There is no enforceable monetary cap on these routes. Do not authorize them when a hard currency limit is required.

Stop the job before revoking credentials. Remove the runner connection and revoke authorization through the provider. Check the provider's usage report for interrupted calls. An ambiguous start can incur charges and must be reconciled before retry. On a hard crash, review isolated containers labeled `org.bisim.agent=1` and temporary client folders on that owner’s machine. Containers have a bounded lifetime and automatic removal. The controller keeps job evidence under the [data retention policy](../security.md). On guided comparisons, each completed case records the observing lease and per-side microsecond timestamps before the next progress poll. A late observation is a gap. Cancelled and expired decisions cannot approve a delivery.

## Reproduce the controls

Run `python -m unittest discover -s tests -p test_auto_agents.py -v` and `python -m unittest discover -s tests -p test_repo_case_boundary.py -v`. On a prepared Docker Desktop test machine with the image ID set, run the opt-in native suite in an isolated test shell.

```powershell
$env:BISIM_REPO_ISOLATION = "desktop"
$env:BISIM_AGENT_NATIVE_TEST = "1"
python -m unittest discover -s tests -p test_auto_agents_native.py -v
```

The Windows lab exercised Codex CLI 0.166.0 and Claude Code 2.1.347 with scripted loopback model servers, disposable client homes and real Python 3.12.16 containers. Each client sent the selected model and both medium and high effort in separate trials. Each executed the tool, saved a file, ran it and returned the expected snapshot. A third test removed all Codex session state, transferred the saved file into a new Claude reviewer container and confirmed that Claude could run the candidate and propose probes without write access to the candidate or access to the previous scratch directory. These tests demonstrate the client protocol and filesystem boundary for those versions. The [Phase 2 record](../product/application-results.md#phase-2) adds live journeys with both providers. Provider billing, independent security review and a public deployment remain unqualified.
