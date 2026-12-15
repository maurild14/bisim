# Discover a flow and freeze a rule

The library holds copy 17 at two branches. A librarian returns the north copy, goes back through Review and retries. Which actions should a rewrite preserve? Use the bundled example to separate two plausible rules before writing any target code.

## Run a guided return

With the [viewer installed](../../README.md#open-the-viewer), choose **Open project → Discover flows**. Review the librarian's selected actions, set a budget of 2 and choose **Replay recording twice**. Switch to exploration, inspect the permitted cases and set 18 writes. Read **Rule review** and expand **Coverage and gaps** before freezing. Preview the author handoff locally. Copying places it on the system clipboard.

The CLI needs Python 3.10+ and a trusted clone. Use `python -m bisim` in place of `bisim` when running from source. The final line of each text response is its ID. Substitute returned IDs for the uppercase placeholders below.

```sh
bisim flow suggest
bisim flow record --role librarian --step select --step review --step return --write-budget 2 --confirm
bisim flow explore --recording RECORDING_ID --prioritize retry --write-budget 18 --confirm
bisim flow show EXPLORATION_ID --json
bisim flow freeze EXPLORATION_ID --rule one_release_per_loan --confirm
bisim flow handoff CONTRACT_ID --json
```

Without `--confirm`, record, explore and reduce return passive suggestions. Active commands use the bundled in-memory SQLite reference only. Each recording has at most 24 actions. The budget of 0–128 counts attempted writes across both resets. A concurrent return reserves four writes. A denied member stops before the writer. A missing prerequisite, an ambiguous binding, an unknown effect or an exhausted budget leaves the affected case blocked. The explorer starts with the baseline and ranks remaining cases by owner priority, write effects and uncovered transitions.

| Control | What to check |
| --- | --- |
| Baseline and Back | Both reach the result screen. History retains the extra Review and Back. |
| Retry and concurrent return | One release. Both refute `one_release_per_request`. The concurrent example records receipt and commit barriers and checks an unordered pair of outcomes on one serialized writer. |
| Cancellation and member | No release. Cancellation returns to the list. The member hits a permission boundary. |
| Other branch and two branches | The same copy number resolves separately in each branch. Only the selected loans change. |

Each fresh store resolves its own generated IDs. Replay two reorders and relabels controls while retaining declared action handles. The fixture has a fixed seed and no clock or external service dependency. Approval checks both complete histories against expected effects, runs two private challenges with up to 12 more disposable writes and freezes the approved controls, assumptions and exclusions. An additional demonstration contributes its transitions and must satisfy the same rule. The author receives synthetic steps and checkpoints. Challenge inputs, private record links and the seed stay with the verifier.

## Isolate the Back failure

```sh
bisim flow reduce --role librarian --step select --step review --step back --step review --step return --step retry --write-budget 32 --confirm --view
```

This command selects a deliberately faulty reference. Expected releases are north 1 and south 0. The faulty writer releases the south copy instead. Two complete replays must reproduce that discrepancy before any deletion. Each shorter sequence has to reproduce the same action, branch and values twice. Removing Retry works. Removing Back loses the fault. The result preserves the full and reduced histories. The reducer tries contiguous deletions within budget and makes no claim of global minimality.

## Inspect your own repository

Run the installed verifier from a trusted directory. Keep that directory or the explicit `--project` scope fixed across commands. Use stable local snapshots and private state outside every inspected checkout.

```sh
bisim flow suggest --source SOURCE_DIRECTORY --save --json
bisim flow suggest --source TARGET_DIRECTORY --save --json
bisim flow locate SOURCE_GRAPH_ID --source SOURCE_DIRECTORY --document 1
bisim flow map --source-graph SOURCE_GRAPH_ID --target-graph TARGET_GRAPH_ID --from n1 --to n2 --to n3
```

For `locate`, supply one private OpenAPI operation ID on standard input. It must resolve uniquely on the original graph. The optional document number selects an OpenAPI declaration in a monorepo. Use the actual operation nodes returned by your graphs in place of `n1`, `n2` and `n3`. Repeat `--to` for an ordered target sequence or repeat `--from` on service nodes for a consolidation. Review the draft, then add `--confirm` to save the mapping. No mapping authorizes execution.

The [importer](../../bisim/discovery_import.py) reads a bounded subset of these formats.

| Files | Evidence |
| --- | --- |
| `openapi.json` | OpenAPI 3.0 and 3.1 paths, operation IDs and local response links |
| `arazzo.json` | Arazzo 1.0 workflows, local dependencies and ordered steps against one sibling OpenAPI file |
| `routes.py`, `app.py`, `main.py`, `test_*.py` | Literal route decorators and client calls, including unambiguous path templates |
| `schema.sql`, `crontab` | Table references and selected schedules |

The graph retains opaque nodes and edge provenance by document and position. It omits paths, operation names and source text. Keep digests private because they can link repeated inspections. Dynamic declarations, external references and conditional workflows may leave gaps. Limits include 8 directory levels, 8,192 entries, 128 selected files, 64 KiB per file, 2 MiB total, 2,048 nodes and 2,048 edges. Inspection never follows external references, installs dependencies or executes repository code.

## Use your own test harness

On an independently authorized synthetic fixture, collect two runs from separate resets with the same controlled seed and clock. The package includes the JSON Schema 2020-12 file `bisim/schemas/flow-observations.json`. Supply a local JSON file like this, replacing the digest and node with values from your saved graph.

```json
{
  "schema_version": 1,
  "graph_digest": "REPLACE_WITH_GRAPH_DIGEST",
  "steps": [
    {"operation":"n1","actor":1,"branch":1,"checkpoint":1,"effect":"write","required":[1]},
    {"operation":"n1","actor":1,"branch":1,"checkpoint":2,"effect":"write","required":[1]}
  ],
  "runs": [
    {"reset":1,"clock":12,"seed":17,"steps":[
      {"operation":"n1","actor":1,"branch":1,"checkpoint":1,"effect":"write","observations":[{"slot":1,"value":1}]},
      {"operation":"n1","actor":1,"branch":1,"checkpoint":2,"effect":"write","observations":[{"slot":1,"value":1}]}
    ]},
    {"reset":2,"clock":12,"seed":17,"steps":[
      {"operation":"n1","actor":1,"branch":1,"checkpoint":1,"effect":"write","observations":[{"slot":1,"value":1}]},
      {"operation":"n1","actor":1,"branch":1,"checkpoint":2,"effect":"write","observations":[{"slot":1,"value":1}]}
    ]}
  ]
}
```

Use logical numbers 1–32 for actor, branch, checkpoint and slot, with at most 32 steps and 16 unique slots per step. Effects are `none`, `read` or `write`. An observed `unknown` blocks review. Values are booleans or integers from −1,024 to 1,024. Reset numbers range from 1 to 64, clock and seed from 0 to 65,535. Duplicate keys, extra fields and string values in observation slots are rejected. The verifier compares the complete ordered histories, including scalar types. It cannot independently attest to a reported reset or the external program.

```sh
bisim flow review SOURCE_GRAPH_ID --evidence retry.json
bisim flow review SOURCE_GRAPH_ID --evidence control.json
bisim flow review SOURCE_GRAPH_ID --evidence reserved.json
bisim flow pin --retry RETRY_ID --control CONTROL_ID --holdout RESERVED_ID --slot 1
```

For the control, use a different actor with a different final value, such as a denied write with zero releases. For the reserved case, repeat the write at the other branch. The last two writes in each retry must address the same operation, actor and branch and preserve the slot's typed value. Changing only a checkpoint number cannot create a new challenge. The owner must establish that each pair represents the same logical request. Add `--confirm` after reviewing the scope. This freezes a local operator-supplied specification. The library author handoff refuses these records.

## Qualification

The eight library cases cover 14 distinct actor, branch and state transitions and leave 18 outside the suite. The [reference tests](../../tests/test_discovery_reference.py) and [browser tests](../../viewer/tests/rehearsal.spec.mjs) exercise local controls. They do not establish adoption or operator success. [X3 and X4](../product/acceptance.md#migration-release-tests) remain open.

Before inspecting each unseen project, privately assign a unique numeric slot to each critical operation. Keep the correspondence and the owner review independent of the author. Run `bisim flow seal --list roster.json` on a file like `{"schema_version":1,"critical":[1,2,3,4,5,6,7,8,9,10],"demonstrated":[1]}`. Use 10–128 distinct slots in 1–65,535. Record the sealed ID before inspection. The owner is responsible for the chronology and the correspondence.

Run `bisim flow score SEALED_ID --graph SOURCE_GRAPH_ID --review decisions.json` after review. Supply `{"schema_version":1,"review_seconds":120,"decisions":[{"node":"n1","confirmed":true,"critical":1,"evidence":"REVIEW_ID"}]}` with actual IDs. Use JSON null for an unmatched critical slot or unavailable evidence. A confirmed noncritical operation can count toward precision. Each critical slot can match one node. Credit requires a stable pair of histories ending at that node on that graph. Omitted suggestions, missing evidence and blocked starts stay in the denominators. Report raw counts, review time and the separate counts excluding demonstrations. A computed score cannot establish that a project was previously unseen.

## Storage and limits

Use `--json` for a versioned record or `--view` to inspect one record read-only. Reopen saved records with `bisim flow show ID`. Exit 0 means the requested step completed, including previews. Exit 2 indicates blocked evidence, 3 invalid input, 4 an internal error and 5 interruption. Discovery provides no migration verdict.

Records live in a project-specific `flows-v2-` namespace in the [private state home](state.md#current-local-storage). Reads check the content ID, engine fingerprint and seven-day age. Collect fresh evidence after expiry or an engine change. Files and challenge seeds remain on disk until the operator removes them. Protect this directory with OS account permissions. An unrestricted process under the same account can inspect it. Keep authors on a separate principal for independent review. Use synthetic inputs only. No discovery command sends data to a provider.
