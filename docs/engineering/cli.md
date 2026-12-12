# CLI and automation

The CLI must work without an AI account or global integrations. Developers, agents, and CI use the same contract. The pilot will validate the proposed executable name `bisim` and command syntax. The IDs below specify operations independently of command names.

## Operations

| ID | Operation | Required behavior |
| --- | --- | --- |
| C1 | Diagnose | Report versions, permissions, browser, available isolation, free space, connectors, and network policy. Explain missing prerequisites and remedies without exposing secrets. |
| C2 | Initialize | Identify the project root and inspect each version's environment and evidence readers separately. Review preparation, startup, readiness checks, data reset, and shutdown for each side. Discovery must never execute repository code. Preview changes before saving. |
| C3 | Connect | Detect available clients. Install or remove a skill and register or remove MCP independently per project. Show affected files, preserve existing settings, and [test the connection](../agents/connection.md). |
| C4 | Capture | Record a guided flow or import a compatible test. Propose checkpoints, verify reference stability, and leave approval to an independent reviewer. |
| C5 | Compare | Accept revisions and a selection of flows. Support synchronous and deferred runs. Include uncommitted local work only on explicit request, using a private snapshot with its own fingerprint. |
| C6 | Inspect | Retrieve status and the report, open the viewer, export a sanitized reproduction, or repeat a case on the same revision or a new candidate. |
| C7 | Interrupt | Cancel a run the caller owns, release resources, and record incomplete steps. Allow deletion of local evidence under the retention policy. |

## Output

**Terminal output** shows progress, the first confirmed difference, and the next action. Support a color-free mode. A wholesale checkout failure might read “Save · Expected USD 90 · Stored USD 100 · View evidence”.

**Machine output** reserves standard output for a versioned JSON result or an explicitly requested event stream. Write diagnostics to standard error. Omit decorative formatting. Include the contract version, run ID, effective revisions, operational state, verdict, coverage, reason, first difference, and authorized evidence references.

**Deferred mode** returns a receipt with the run ID for later queries. The receipt confirms registration only. A verdict becomes available after evaluation.

## Proposed synchronous comparison exit codes

| Code | Meaning |
| ---: | --- |
| 0 | Complete pass |
| 1 | Confirmed regression |
| 2 | Inconclusive result |
| 3 | Insufficient configuration or denied permission |
| 4 | Internal error |
| 5 | Cancellation |

Keep [operational state and verdict](state.md) separate. For a subset of flows, report which checks fell outside the executed plan. The [CI gate](github.md) requires the full mandatory suite.
