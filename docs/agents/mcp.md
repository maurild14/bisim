# Local MCP server

Each client starts a local subprocess over [standard input and output](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio). The server translates messages, validates arguments and permissions, and delegates work to the coordinator. A run remains available by ID after the conversation closes. Reserve standard output for protocol messages and send sanitized diagnostics separately.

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

## Protocol compatibility to verify

| Protocol revision | Context | Required test |
| --- | --- | --- |
| [2025-06-18](https://modelcontextprotocol.io/specification/2025-06-18/basic/lifecycle) | Codex requested this version in the experiment. | Test initialization, negotiation, tool discovery, and invocation. |
| [2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle) | Claude Code used this version after attempting server discovery. | Test discovery, initialization, invocation, and reconnection. |
| [2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning) | Each request carries a version and capabilities. Discovery differs from earlier revisions. | Test detection and recovery before claiming support. |

Pin the protocol library and test the mechanism each client actually uses. For an incompatible revision, return a diagnostic without starting work. Run the [first connection test](connection.md) with both clients. The [initial experiments](../product/experiments.md) cover only part of this matrix.
