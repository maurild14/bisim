# Architecture and trust boundaries

Bisim verifies a business operation across two runnable versions of a web application. The CLI, MCP server, viewer, and CI must report the same decision for a given run. The comparator applies one set of approved rules even when the two versions use different languages, frameworks, and storage systems.

## Responsibilities

| Component | Responsibility and authority |
| --- | --- |
| CLI, MCP server, and viewer | Identify the project, run, and operation. Translate requests into the shared contract. Serve only prepared evidence to the reviewer's browser. |
| Local coordinator | Check permissions, resolve revisions, record the plan, and schedule work. Restrict the control socket or named pipe to the current user. |
| Reference and candidate runners | Build and serve each version in its own disposable environment, with separate dependencies and test data. Keep credentials and writable resources separate. |
| Test controller | Use Playwright from an independent environment to perform equivalent actions and record observations. Have an authorized reader on each side inspect the resulting state. |
| Comparator | Apply the versioned rules to normalized observations. Return a verdict, coverage, and evidence references without depending on either runtime or an AI provider. |
| Agent adapters | Supply the minimum authorized context, report progress, and request changes only to the candidate. Deny write access to verification controls. |
| Registry and publisher | Store manifests and sanitized evidence. Allow only the authorized publisher to report an official result for the verified commit. |

## One operation, two adapters

The team chooses the target technology. The [first pilot](../product/pilot.md) migrates a Next.js checkout from Pages Router to App Router. The [compatibility requirements](../product/compatibility.md) also allow different stacks on each side.

For each version, the adapter declares how to prepare dependencies, start the application, check readiness, reset test data, and shut down. The team maps each semantic step to a UI control or HTTP operation for that version. Each authorized reader translates stored values into the shared evidence fields. A new storage format changes the reader while the comparator and business rules stay the same.

## Run lifecycle

1. The coordinator verifies identity and access, resolves both revisions, pins the environments and contract, records the plan, and returns a run ID. A [request key](state.md#safe-retries) prevents duplicate work.
2. The coordinator prepares two clean environments. Each runner receives only the resources allowed by its [isolation policy](../security.md). The controller waits for both readiness checks.
3. The controller executes matching steps and collects observations from each side. The [comparator](comparison.md) identifies the first confirmed difference and any gaps in coverage.
4. The registry commits the decision before notifying clients. Subsequent queries return the stored result. The runners release disposable resources on completion or interruption. A patch starts a [linked attempt](../agents/repair.md) and a fresh comparison.

## Local review and CI

The local coordinator serves the viewer on loopback. State changes require authenticated requests. Numbered server-sent events let the viewer reconnect and catch up. Closing a tab or an agent session leaves the run active.

The agent's harness manages its session, tools, and permissions. An agent running with the user's privileges could modify the local environment. Local reports therefore support investigation. [CI](github.md) independently rebuilds the merge decision using a protected verifier and rules outside the candidate's control. Its report must remain available without a persistent service.
