# Architecture and trust boundaries

Bisim verifies a business operation across two runnable versions of a web application. The CLI, MCP server, viewer, and CI must report the same decision for a given run. The comparator applies one set of approved rules even when the two versions use different languages, frameworks, and storage systems.

## Phase 1 implementation

The [CLI](../../bisim/cli.py) calls an [in-process coordinator](../../bisim/coordinator.py) or starts a local worker for a deferred request. The [project module](../../bisim/project.py) owns settings and plans. The queue uses [SQLite transactions](../../bisim/registry.py). There is no server, control socket, model call, or publisher in this phase.

1. The [source adapter](../../bisim/source.py) resolves Git objects and copies only the bounded, regular JavaScript files for one supported router into a deterministic archive. An opted-in worktree receives its own content hash. No branch switch or repository install is needed.
2. The [sandbox](../../bisim/sandbox.py) probes the trusted image and pins its ID. For each flow it runs the reference, a fresh reference, then the candidate sequentially. Each observation gets a Next.js process, scratch space, SQLite volume, and browser container.
3. The [observer](../../runtime/observer.cjs) waits for HTTP readiness and drives Chromium. The [reader](../../runtime/reader.cjs) queries stored rows through a read-only volume. The runner tears down these resources before the next observation.
4. The [comparator](../../bisim/comparison.py) receives normalized observations. Reference failures block the candidate for that flow. The coordinator combines results and records the terminal state before returning it. See the [A3 and A4 matrix](../quickstart.md#a3-and-a4-results).

## Phase 2 implementation

The [installer](../../bisim/installation.py) renders one skill for both clients. [Private grants](../../bisim/connections.py) authorize only the pinned profile. Each client starts a [stdio adapter](../../bisim/protocol.py) that validates messages and forwards [typed operations](../../bisim/bridge.py) to the registry.

A client can terminate its subprocess tree at session close. The [project worker](../../bisim/worker.py) therefore runs in a separate operator terminal. It renews a short SQLite lease. Registration and the worker check share one transaction. A request key identifies one plan, parent, and history scope. Native retries return the existing ID. A fresh session can retrieve progress using that ID or the last event sequence.

The worker uses the existing checkout coordinator. It cancels pending work when stopped and rejects abandoned queue entries on takeover. This protects against replaying an uncertain write. There is no network service, automatic agent launch, or background installation.

## Phase 3 implementation

The [loopback server](../../bisim/viewer.py) serves a bundled React viewer and an authenticated JSON API for one project. The [review service](../../bisim/review.py) separates preview from approval, starts detached comparisons and queries the same registry as the CLI. The browser polls for ordered events using the last accepted sequence and displays stale progress until the connection returns. Closing the tab or ending the viewer leaves the comparison running.

Each observation includes a bounded semantic trace. The [disclosure filter](../../bisim/disclosure.py) checks records before release, omits project paths from plans, and validates queue metadata before display. Local audit entries and [expiry rules](state.md#current-local-storage) apply independently of browser sessions. The [GitHub advisory](github.md) uses the production coordinator on reviewed trees, validates the evidence in a separate job and isolates permission to publish a commit status.

## Phase 5 implementation

The [Flask adapter](../../bisim/source.py) archives one Python file and one template. [Startup](../../runtime/start.sh) selects the application using the frozen layout. The browser maps Save to **Place order** on Flask. Both implementations write the same SQLite columns, so the independent reader and comparator stay unchanged. The private run plan pins both directories, source hashes and the runtime image.

The [migration controller](../../bisim/migration.py) binds the preview to one session, revision pair, flow, dependencies, readers and approved file. The detached worker reconstructs the exact proposal from the [registry](state.md#migration-decisions) and compares both checkouts. A reviewer can accept only after Bisim recomputes both cases from complete evidence. The CLI task has no decision operation.

The separate [shared execution API](shared.md) accepts approved fixture names. A trusted coordinator checks identity, enqueues encrypted plans and evaluates observations returned by leased workers. It exposes no remote transport. The remaining sections describe the broader design.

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

The browser can request only the project selected at launch. The server authenticates both reads and writes. [Interrupted runs](state.md#recover-after-an-interruption) preserve completed cases. Retrying an uncertain purchase requires a fresh attempt.

The agent's harness manages its session, tools, and permissions. An agent running with the user's privileges could modify the local environment. Local reports therefore support investigation. [CI](github.md) independently checks the change using the default branch verifier and rules outside the candidate’s control. Its report must remain available without a persistent service.
