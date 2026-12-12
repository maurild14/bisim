# Local MCP server

Each client starts a local subprocess over [standard input and output](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio). The server translates messages, validates arguments and permissions, and delegates work to the coordinator. A run remains available by ID after the conversation closes. Reserve standard output for protocol messages and send sanitized diagnostics separately.

## Implemented interface

The [stdio adapter](../../bisim/protocol.py) uses the pinned `mcp-types` wire models and the [same input schemas](../../bisim/bridge.py) for discovery and argument validation. Each process serves one connection. All amounts are in integer USD cents. A tool response includes JSON text and structured content. Replies are limited to 16 KiB and requests to 64 KiB per UTF-8 line. An oversized or malformed message produces a bounded error.

| Tool | Arguments | Result |
| --- | --- | --- |
| `get_capabilities` | None | Engine, opaque project identifier, approved revisions, permissions, limits, evidence types, and worker readiness |
| `list_flows` | None | Wholesale and retail steps and required observations |
| `start_comparison` | `request_id`, `flows`, optional exact `reference` and `candidate` hashes | Receipt with `run_id` and state. Supplied hashes must match the private profile. |
| `list_runs` | None | Ten most recent runs visible to this grant, including selected flows, state, and verdict |
| `get_status` | `run_id`, optional `after` and `wait_seconds` | State, progress, events, coverage, verdict, reason, `first_difference`, and `first_difference_flow` |
| `explain_difference` | `run_id`, `flow` | Preceding steps, first difference, coverage gaps, observations, and scoped evidence references |
| `repeat_comparison` | `run_id`, fresh `request_id` | New attempt with the prior plan and parent ID |
| `cancel_comparison` | `run_id` | Cancellation request or existing terminal state |

Choose a request ID of 1–80 ASCII letters, digits, underscores, or hyphens. Reuse it only for retries of the same plan and parent. The worker must be active for new requests. No tool accepts shell commands, project paths, alternate policies, approval actions, or model credentials. [Project authorization](../security.md#agent-access) is checked on every call.

## Repair tools

The eight comparison tools above use the persistent comparison grant. A newly launched Codex repair session with the agents extra gets a separate, temporary [two-tool server](../../bisim/proposal_tools.py). It uses the same bounded transport. Its command fixes the project, run, flow and attempt before the client connects. The authorization comes from the [viewer](repair.md#attempt-lifecycle). It requires an explicitly launched Codex attempt.

| Tool | Arguments | Result |
| --- | --- | --- |
| `read_repair` | None | Approved synthetic source and file name, selected client and normalized failure |
| `submit_repair` | `content` containing the complete replacement string | A submission receipt. The verifier checks the change separately. |

The server normalizes CRLF and adds a missing final newline. It rejects unknown fields, file selection, new comparisons and requests to apply or approve. Repeating the same submission returns the original receipt. A different replacement requires a new attempt. A stopped or discarded task loses access. The [protocol tests](../../tests/test_repair.py) cover these boundaries. The [browser test](../../tests/test_repair_e2e.py) uses a disposable Codex profile and its native tool interface.

## Follow one comparison

Use the receipt's `run_id` for `get_status`. Pass the last event sequence in `after` to request only newer events. Set `wait_seconds` to an integer from 0 to 10. The default is an immediate read. A wait ends on completion, cancellation request, or timeout. If `exit_code` is still null, the result is pending. Check again with the same ID.

For a regression, pass `first_difference_flow` to `explain_difference`. The `observations` object separates review and confirmation amounts from the independent order read for each available side. An `order_count` of zero means the reader found no orders. A null count means the read is missing. Only a single order has a `stored_amount`. Multiple orders leave that value null so the client cannot mistake one row for the complete result.

## Permitted operations

| Operation | Inputs or restrictions | Minimum response |
| --- | --- | --- |
| Get capabilities | Authorized caller and project | Version, project, effective permissions, limits, and available evidence types. |
| List flows | Only resources in the authorized project | Flow IDs, coverage, and data requirements. Omit sensitive values and paths outside the project. |
| Start a comparison | Authorized revisions, flows, and a request ID | Run ID and initial state. Apply the [request deduplication rules](../engineering/state.md). |
| Get status | Run ID and optional last event sequence number | Phase, progress, coverage, result, and events after the supplied sequence number. |
| Explain a difference | Authorized run and case | First confirmed difference, sanitized values, preceding steps, and references to permitted evidence excerpts. |
| Repeat or cancel | Verify identity and run ownership | Repeating creates a linked attempt. Canceling twice has the same effect as canceling once. |

Keep replies short enough for the agent’s context and exclude full traces. Distinguish transport errors, permission denials, and functional regressions. Reject arbitrary commands and file requests, approval of contracts or exceptions, publication of official results, and recursive agent launches.

## Protocol compatibility

| Protocol revision | Context | Required test |
| --- | --- | --- |
| [2025-06-18](https://modelcontextprotocol.io/specification/2025-06-18/basic/lifecycle) | Codex requested this version in the experiment. | Test initialization, negotiation, tool discovery, and invocation. |
| [2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle) | Claude Code used this version after attempting server discovery. | Test discovery, initialization, invocation, and reconnection. |
| [2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning) | Each request carries a version and capabilities. Discovery differs from earlier revisions. | Test detection and recovery before claiming support. |

The [protocol suite](../../tests/test_protocol.py) exercises all three versions, malformed frames, revocation, permission checks, and recovery after incompatible requests. The [native client suite](../../tests/test_clients.py) verifies the mechanisms each tested client actually uses. For an incompatible revision, return a diagnostic without starting work. Run the [first connection test](connection.md) with both clients. The [initial experiments](../product/experiments.md) cover only part of this matrix.
