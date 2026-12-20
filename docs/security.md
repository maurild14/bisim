# Verifier security and data handling

For 0.7, read the [runner, disclosure, retention and rollback procedures](engineering/autonomous.md) and [agent isolation limits](agents/auto.md). Remote production execution remains blocked pending independent security review.

Protect the developer's machine, credentials, private code, evidence, and verdict. Treat candidate code, dependencies, web pages, images, instructions, traces, and model responses as untrusted input. Enforce permissions outside the model, starting before any unfamiliar code runs. The [repository security policy](../SECURITY.md) also covers documentation.

## Phase 1 boundary

Use the reviewed synthetic [checkout](quickstart.md) and a trusted local verifier, runtime image, Docker engine, Git installation, and project metadata. Keep the tool outside an unfamiliar candidate checkout. The pilot has no independent isolation assessment for arbitrary third-party applications or multi-user workloads.

- The Docker build has network access and uses an allowlisted build context, a digest-pinned base image, and a locked npm tree with install scripts disabled. The local operator controls the image tag. The worker checks its resolved ID. Image identity alone cannot prove that the builder is trustworthy.
- Application execution uses a non-root user, dropped capabilities, no new privileges, read-only container roots, resource limits, temporary storage, and a loopback-only network namespace. The controller joins that namespace and mounts the synthetic order volume read-only. Neither container receives a host directory or Docker socket.
- The CLI retains bounded normalized fields, revisions, environment identifiers, and hashes. Raw pages, screenshots, order databases, store code, and container logs are excluded from reports. A malicious fixture could encode sensitive data in apparently valid fields. Use synthetic inputs only and inspect exports before sharing them.
- Local state relies on account isolation. POSIX ownership and mode checks supplement the operating system. On Windows, use a directory protected by your account's access controls. The [current storage rules](engineering/state.md#current-local-storage) expire new records on access. Legacy records and downloaded exports need manual deletion. A hard process or engine failure can leave disposable resources behind. Inspect only resources labeled `org.bisim.pilot=1` after all workers stop.

The controls and acceptance tests below are the target for the complete pilot.

## Local review

The [viewer](../bisim/viewer.py) binds to an ephemeral IPv4 loopback port for one project. The launcher puts a random capability in the URL fragment. The page moves it into tab session storage and replaces the fragment. The server checks the exact Host, Origin and session header on JSON requests. Sessions expire after eight hours or when the process stops. Never forward the port or share a launch URL, browser profile, or session. Use a trusted local browser and OS account.

The [review API](../bisim/review.py) resolves revisions against the selected project. It requires a matching preview before applying integration changes. A [shared filter](../bisim/disclosure.py) rejects unfamiliar fields and invalid observations before report disclosure. Evidence playback uses normalized data. It cannot execute the original page. The offline HTML contains text, styling, and fonts. Review all exports before sharing, including the revision and run identifiers.

## Agent access

- [Install](agents/connection.md) from a trusted environment and launch each client with that environment on its search path. Review project trust and server commands. A project registration by itself cannot authorize a comparison.
- The OS account and private state directory are the local trust boundary. The client name selects a registration. Self-reported MCP identity cannot authenticate another user. A process with the same account and unrestricted shell access can operate the CLI or edit its settings. Do not use this setup for mutually untrusted users.
- The [grant](../bisim/connections.py) binds a connection to the project, permission level, pinned revisions, and verifier version. Each call checks the current grant. The registry isolates run history and request keys per grant. A permission change invalidates open pipes. Revocation also ends history access through that grant.
- The [worker](../bisim/worker.py) runs under the operator's account separately from the agent process. It rechecks the grant and executes only registered plans. The project, checkout code, and browser receive no model credentials. The MCP server cannot start a model, apply a patch, or approve its own result.
- A live coding client can send approved tool responses to its provider. Those responses can include commit IDs, run IDs, coverage, and normalized checkout values. Follow your project's provider policy. The automated client tests use local scripted responses and synthetic inputs.

## Interactive repair

[Supervised repair](agents/repair.md) requires an explicit client selection at viewer startup and a fresh, authenticated decision for each task. No MCP request can open a session. Bisim has no provider API client or billing settings. The [launcher](../bisim/session.py) checks the installed client's sign-in status without recording account details. A key-based or unknown login prevents automatic launch. A new session receives a fixed prompt directing it to the approved task in the current Git project.

Use only a trusted synthetic checkout. The interactive client runs under your account with its normal project permissions. Review client settings, hooks, tools and trust prompts before starting it. Bisim cannot confine an independent client with shell access, guarantee its provider settings, or retract data that it already read. A new terminal can load project instructions and send context to its provider. Forbid direct project edits in the session and inspect its commands. Stopping a Bisim attempt does not close your terminal or change account settings.

The [proposal command](../bisim/repair.py) returns only a reviewed synthetic file, its relative name, client and normalized failure. Its opaque task identifiers select a single open attempt in the local account's private registry. Keep them private. They do not authenticate another OS user. Only Bisim constructs the [one-file overlay](../bisim/repair_patch.py) and checks it in isolated containers. The proposal interface has no operation to set a verdict, apply, commit, or merge. The viewer verifies both linked reports and the current store before accepting a separate approval. A malicious proposal can still contain harmful code. Inspect the complete diff, including changes outside the failed behavior, before applying or sharing it.

For a fresh Codex launch, the agents extra enables a [temporary tool connection](agents/mcp.md#repair-tools). Its tool list is independent of the comparison grant. Both tools use the same scoped handoff as the CLI. The server cannot choose another project or attempt, change the allowed file, start a session or approve a result. The access check runs on every request. Keep local process arguments and any terminal screenshots containing task identifiers private.

## Flow migration and shared work

Only the authenticated local viewer can approve a [migration plan](agents/migration.md) or accept its two results. The preview binds the resolved source pair, target, active flow, required check, reader choices, file and project generation to the session. A client can read the approved synthetic file by task ID and submit one replacement. The verifier chooses the path, constructs an in-memory candidate and runs it under the same isolation profile. An unavailable reader blocks source handoff and acceptance. A diagnostic run can still show where evidence is missing.

Treat replacement code as untrusted. Review the full patch and both results. An accepted task allows a separate download and never changes a Git checkout. The task ID and proposed contents stay out of the report and MCP comparison tools. Keep the task within a trusted project chat. The same-account shell limitations in [agent access](#agent-access) apply here.

The [local shared API](engineering/shared.md) authorizes each operation, isolates project queues and encrypts plans and reports with organization keys supplied by the operator. Queue metadata and audit records remain visible to the account. Only a trusted runner may collect observations. The coordinator evaluates them, but cannot establish their authenticity against a dishonest runner. Use separate infrastructure and a verified identity provider before considering untrusted users. Remote execution is disabled pending independent review.

## Transfer rehearsals

The [library transfer](engineering/transfer.md) accepts only a reviewed synthetic grammar. Author tokens permit reading the previewed context and submitting one proposal. They cannot start a writer, change a reader, accept a result or export a kit. Keep tokens, logs and the local registry private. A local reviewer authorizes each execution. PostgreSQL experiments require a trusted local engine and preloaded images. The CLI requires explicit confirmation for container startup. The viewer names the target before a run or recheck.

The transfer kit contains synthetic evidence, a fixed reviewer role, digests and timings. Anyone can recompute an unsigned digest. Replay on a trusted verifier and make an independent decision. For a source distribution, build the viewer and run `python -I scripts/privacy.py --transfer-source bisim-transfer.zip` with private markers configured locally. The allowlist excludes Git history, private settings and local evidence. Review the archive separately from the account and metadata used to publish it.

## Required pilot controls

| Risk | Control | Acceptance test |
| --- | --- | --- |
| Project code | Install dependencies, build, and serve each version in isolated, disposable environments without elevated privileges, host credentials, or access to the [Docker daemon](https://docs.docker.com/engine/security/). | When isolation is unavailable, block unknown code before installation or compilation. |
| Real services | Deny outbound traffic by default. Separate dependency downloads, application execution, and provider access. Allow only authorized test destinations and validate redirects. | Use synthetic services to verify that the run triggers no real charges, deliveries, outbound messages, or requests to unapproved destinations. |
| Indirect instructions | Enforce process, file, destination, and operation limits independently of text and images. See [OWASP guidance on prompt injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/). | A synthetic page asking the agent to ignore policy gains no privileges. |
| Sensitive evidence | Exclude sensitive headers, unrestricted message bodies, private fields, and [authentication state](https://playwright.dev/docs/auth). Capture screenshots only on approved pages. | Place a synthetic private marker in the input and verify its absence from every output. Block export and model submission if sanitization fails. |
| Local viewer and MCP | Restrict access to the local machine. Validate viewer origin and session, authenticate changes, and check identity, project, operation, and path on the server. Isolate captured content and prevent its scripts from running. | Deny unauthorized requests, cross-project references, and paths outside the project. Confirm that inspecting evidence never replays actions. |
| Verdict integrity | Deny the agent and runners write access to the comparator, reference, approved rules, protected tests, and official results. Verify fingerprints before publication. | Reject an unauthorized policy change and a report for another revision. Confirm that the publisher never executes the candidate. |

## Data lifecycle

1. **Prepare.** Use synthetic data. Keep credentials in the operating system's secure store or the CI secret manager. Pass each process only the variables it needs. Never pass a provider key to the application, browser, or MCP server.
2. **Verify locally.** The core verifier must work without sending data to models. Keep the [private registry](engineering/state.md) and evidence outside the repository with user-only access. Separate the reference and candidate data. Restrict each authorized reader to its own evidence source.
3. **Connect an agent.** Apply both customer and provider policies in assisted and managed modes. If code must remain local, disable external integration and keep local verification available. Before requesting authorization, disclose the information and files that may leave the environment. Share only approved, sanitized context.
4. **Audit and delete.** Record the actor, authorization, destination, version, and outcome. Exclude secrets and full prompts. New local runs retain data for **7 days** for sanitized evidence and **30 days** for metadata and audit records. Apply any stricter project limit. Delete temporary files and revoke access to expired evidence.

[A6](product/acceptance.md) tests these controls together with the [integration gate](engineering/github.md). If either side lacks an independent reader, reduce the reported coverage and leave persistence unverified.
