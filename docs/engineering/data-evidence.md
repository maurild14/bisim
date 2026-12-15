# Compare business records

Two library branches both hold copy 17. The original stores one row per loan. The replacement stores five events for two loans. Swapping the borrowers preserves counts, balances and event totals. Matching on tenant, branch and loan exposes both broken links.

## Run a comparison

Use Python 3.10+ with SQLite 3.37+ from this trusted checkout. No service, account or external data is required.

```sh
python -m bisim data demo --case control
python -m bisim data demo --case swap --json
python -m bisim data demo --case swap-gap --view
```

For `--view`, [build the local viewer](../../README.md#open-the-viewer) first. This opens the sanitized decision in a read-only session. For the interactive version choose **Open project → Compare databases**. Switch between a row and multiple events in either direction, or a row and an embedded document. Choose the borrower field, text policy and ordering. **Reuse the initial state mapping** downloads a single-store JSON plan. The browser cannot read local files or start a server reader.

| Case | Expected decision | What to inspect |
| --- | --- | --- |
| `control` | Pass | Two logical keys per side before the return. One release, unchanged second branch. |
| `swap` | Regression | Two borrower relationships differ. |
| `dropped` or `duplicate` | Regression | A child event is absent or repeated even if order is ignored. |
| `delayed` | Pass | The availability worker settles on the one permitted retry. All snapshots reopen. |
| `missing-cutoff` or `missing-reader` | Inconclusive | One store cannot prove completion. |
| `swap-gap` | Regression, incomplete coverage | The confirmed mismatch survives the missing availability reader. |

The [demo](../../bisim/data_demo.py) builds independent synthetic fixtures in four temporary databases. Before, committed releases and after are separate projections. This is a data check. Application behavior remains unverified. No result authorizes a production write.

## Review frozen synthetic inputs

1. Have a data owner independent of the transformation author select the required evidence. Edit the [example plan](../../examples/data-plan.json) in a private directory. Associate `bisim/schemas/data-plan.json` with it in a JSON Schema 2020-12 editor. Keep identifiers and mapping files private. The [runtime validator](../../bisim/data_mapping.py) also checks the relationships between slots, side bindings and keys.
2. Stop admission, drain writers and workers, freeze schema changes and prepare separate offline copies. Keep them frozen through comparison. See [reader permissions and limitations](data-readers.md) for server profiles. Never use private customer records. Use an isolated operator account and private scratch storage.
3. Run the following commands with the same paths and substitute the returned local review ID. A server location is a private environment variable name. Repeat both location arguments in plan order for additional store pairs.

```sh
python -m bisim data review --plan plan.json --source original.db --target copy.db
python -m bisim data compare REVIEW_ID --confirm --plan plan.json --source original.db --target copy.db --json
```

The first command inspects catalogs. The second confirms the reviewed mapping and the operator's freeze. Review binds the plan, reader implementation, endpoint identities and visible schema. Only digests are retained in the private data review directory. They expire after seven days on access. A new mapping or engine requires a new review. Changed endpoints or catalogs leave a gap. Snapshot contents are read again on each comparison. The receipt identifies a scope, not a cached verdict or an authenticated signature. Enforce reviewer separation outside this single-user process.

Keep command lines and review IDs local. The comparison emits field offsets, partition and ordinal, counts and coverage. It never returns raw keys, schema definitions, database values, credentials, host names or input paths. Record IDs are random. No application database is attached to the verifier registry. The pilot retains its fixed [checkout projection](../../runtime/reader.cjs) inside the isolated observer.

## Define identity and loss

Each store binds two profiles to a `before` mapping. Add both `delta` and `after` to cover an operation. Use independently captured, committed changes for the delta. Include unrelated branches in the full projections. The verifier compares the supplied observations and cannot infer an omitted operation.

- Declare 3–8 key slots, starting with the tenant and partition, then a stable business identifier. Text and integer keys remain distinct. Override the physical `key` column names per side. Optional `key_map` pairs such as `[[71,17],[75,18]]` translate the last physical component to its logical value. Both directions must be unique. Every observed ID needs a mapping if this option is present.
- Align one to 32 field slots by index. List zero-based relation offsets in `relationships`. A `1:1` map may include embedded arrays. For `1:N` and `N:1`, declare exactly one collection field. Each physical child contributes one scalar. The other projected fields must agree within the parent. Ordered rows require a consecutive zero-based `position`. Missing or conflicting positions block a complete claim.
- If identity is unavailable, explicitly select `cardinality: "multiset"` with empty `key` and `relationships` lists. The claim covers occurrence counts of complete projected tuples only.
- Use `integer` for signed 64-bit values and canonical integer strings. Use `decimal:S` for exact decimal values or strings up to 38 digits with exactly S fractional places, from 0 to 18. Binary floating point, nonfinite numbers, excess digits and implicit rounding are invalid. Map `currency` as a separate three-uppercase-letter field and `bytes` as binary.
- `text` compares Unicode exactly. `nfc` explicitly permits canonical normalization. Neither folds case or applies the server collation. `instant:P` requires an offset. `local:P:UTC` or another installed IANA zone requires an unambiguous local clock value. P is 0–6 fractional digits. Text timestamps use an ISO date, T and seconds. Unsupported encodings, zones and precision are gaps.
- Prefix scalar types with `ordered:` or `multiset:` for a JSON array or native list. Both preserve duplicates. Null, absent fields, empty strings and empty lists are distinct. There is no implicit tolerance for conversion loss.

## Prove a shared cutoff

For multiple stores, replace the plan's null cutoff with an approved token and exact operation set, for example `{"token":"close-17","operations":["return-north-17"]}`. A trusted coordinator must maintain a base table or collection named `bisim_cutoff` in every snapshot. It contains exactly one row per approved operation, with the same `cutoff`, the corresponding `operation` and integer values of 1 for `admission_closed`, `drained` and `completed`. Commit the effect and its completion together. Reject duplicated, missing, stale or unrelated receipts. External jobs must finish settlement before retrying. The CLI never stops an external workload or writes these receipts.

## Interpret a result

Exit 0 means a complete, nonempty data match. Exit 1 means a proven difference. Exit 2 means evidence is insufficient without a confirmed difference. Invalid inputs or failed setup return 3. Read `complete` independently. The first discrepancy follows checkpoint, store, deterministic partition and logical key order. Examples are limited to eight per check. An unavailable reader cannot prove that the other side has extra records.

The [comparator](../../bisim/data_compare.py) streams one reader at a time. It partitions by SHA-256 of framed key bytes, sorts canonical projections using a private temporary SQLite index and compares exact values and multiplicities in both directions. Digests only help identify unchanged partitions. Each check has up to 100 partitions, four million logical records per side, 128 KiB per projected record, a 300-second comparison budget and 1 GiB of scratch pages. Many-side grouping uses a separate capped 1 GiB scratch database and up to 1,024 children per entity. Scratch bytes count allocated pages. Use private temporary storage even for synthetic tests.

## Reproduce the scale exercise

```sh
python -m scripts.data_benchmark
```

On Windows with Python 3.12.10 and SQLite 3.49.1, one worker scanned 1,000,000 source children from a 16,904,192-byte file and 1,000,001 target children. All 100 partitions were checked in both directions. The run identified two swapped relationships, one dropped child, one additional key and one duplicate, leaving 95 partitions unchanged. Reconciliation took 24,172 ms with 43,569,152 bytes peak process memory and 69,943,296 bytes of scratch pages. Fixture creation is excluded from elapsed time. See [server results](data-readers.md#measured-server-runs) and [X5–X6](../product/acceptance.md#migration-release-tests) for the tested directions and remaining qualification criteria.
