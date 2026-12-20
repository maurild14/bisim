# Offline repository transfers

Use this rehearsal only with a trusted, closed synthetic SQLite file outside the Bisim registry. The operator owns the source schema, projection, examples and budget. The data author supplies a separate proposed mapping. Review both against the declared source contract. A pass covers the data rehearsal. Application behavior, clients, cutover and production recovery remain unverified.

## Try a renamed table with generated keys

Create a new private sandbox outside the checkout and registry. From the sandbox run the following Python once to create a source folder and a synthetic offline database. This uses only the standard library.

```python
from pathlib import Path
import sqlite3

Path("source").mkdir()
Path("source/schema.sql").write_text(
    "CREATE TABLE items (team TEXT, number INTEGER, live INTEGER, PRIMARY KEY(team, number))"
)
db = sqlite3.connect("frozen.db")
db.execute(Path("source/schema.sql").read_text())
db.executemany("INSERT INTO items VALUES (?,?,?)", [("east", 1, 0), ("west", 1, 1)])
db.commit()
db.close()
```

### Generate a mapping

Open a data-only workspace. Use `--store postgres` on the open command for PostgreSQL 17 or omit it for SQLite. Choose a closed database containing synthetic data only. The private preview includes table names and example row keys.

```sh
bisim repo open --mode migrate --data only --source source --json
bisim repo transfer ID --source frozen.db --json
```

Review `suggested_mapping` against your business contract. The generator uses a declared two-column primary or unique key, treats the first field as owner and preserves declared owner-scoped foreign keys. It maps an existing `id` to `source_id` to reserve a new generated identity. It proposes changes on up to two rows per editable table. An integer remains an integer even if all its current values happen to be 0 or 1. Check the owner, expected projection, proposed mapping and edits separately. Both mappings start from the same declarations, so this draft alone cannot establish intent. Missing or ambiguous keys, unsupported conversions, cycles and unsupported relationships require review.

Confirm the preview's top-level `digest` with the same arguments. The verifier regenerates the draft and checks that the plan and snapshot still match. Use `--import` on both commands if you edit the plan.

```sh
bisim repo transfer ID --source frozen.db --digest HASH --confirm --json
```

### Import a reviewed mapping

To rename tables and declare the integer flag as boolean, save the following plan as `transfer.json`. The first key column is the owner. Keep the second column unique within that owner. This trial requires two edits and simulates losing the acknowledgement after the first committed chunk. The schema in `bisim/schemas/offline-transfer.json` defines the wire format. Bisim also checks table dependencies, field types and ownership against the frozen data.

```json
{
  "schema": "offline-transfer/v1",
  "target": "sqlite",
  "interrupt": "after",
  "recovery": "reverse",
  "chunk": 1,
  "budget_ms": 60000,
  "tables": [{
    "source": "items",
    "target": "assets",
    "columns": {"owner": "text", "code": "integer", "active": "boolean"},
    "key": ["owner", "code"],
    "references": {},
    "projection": {"owner": "team", "code": "number", "active": "live"},
    "mapping": {"owner": "team", "code": "number", "active": "live"}
  }],
  "edits": [
    {"table":"assets","key":["east",1],"column":"active","value":true},
    {"table":"assets","key":["west",1],"column":"active","value":false}
  ]
}
```

Use the returned workspace ID, then inspect the complete plan and digest before confirming.

```sh
bisim repo open --mode migrate --data only --source source --json
bisim repo transfer ID --source frozen.db --import transfer.json --json
bisim repo transfer ID --source frozen.db --import transfer.json --digest HASH --confirm --json
```

Set `target` to `postgres` to test PostgreSQL 17 after installing the [pinned prerequisites](transfer.md#disposable-postgresql). Request a new preview for every edit. Try `interrupt` values `before`, `after`, and `none`. Recovery options are `reverse` to a restored source copy, `forward` to another migrated copy and `gap` to withhold the last ledger entry. A missing entry, unsupported type, inconsistent prefix, failed restore, changed approval or elapsed budget blocks a pass.

## Evidence and limits

- The preview binds source catalog, scoped rows, plan, image or SQLite version and verifier files. A closed projection covers every visible column of each nonempty ordinary table. Views, triggers and unlisted tables block the trial. Inspect source constraints and indexes separately for compatibility. Destination DDL supports generated identities, owner-scoped unique keys, non-null typed fields and composite foreign keys. To link a later table to an earlier table use `"references":{"asset_code":"assets"}` where the child fields identify the same owner and business key. The generated physical IDs and logical keys contribute to the private identity map digest.
- This implementation supports 1–4 ordered tables of 2–10 columns, up to 48 rows per table, up to 48 chunks of 1–32 rows and 1–16 later edits. Use lower-case ASCII identifiers starting with a letter, single-line text up to 512 bytes without backslashes, exact integers smaller than 2^53 in magnitude and SQLite boolean values 0 or 1. Nulls, special types, custom SQL, additional indexes, grants, jobs and external consumers need separate review and implementation. A pass cannot establish parity for these obligations.
- Bisim restores a read-only source snapshot and creates an empty private target. Each committed chunk includes its progress seal. After disconnect it checks every row of the expected prefix before continuing. Process loss requires rebuilding the disposable generation.
- Bisim compares two restored sources (R1 and R2), a target populated independently from the reviewer projection (T) and a clone of the imported generation (M). The `checks` array records a digest of the full ordered projection for each store at step 0 and after every edit. Source instability blocks later writes. A discrepancy on M alone points to imported data for investigation. The verifier performs these edits directly at the database boundary. Application behavior remains unverified.
- Recovery replays the complete approved ledger into an isolated copy and reconciles again. Time is measured across the rehearsal and cleanup. The budget is an acceptance threshold.
- PostgreSQL uses independent observer and loader sessions, a separate schema witness and a physical database template copy of the disconnected generation. Schema definitions, object inventory, permissions and identity state must agree before applying edits. The generic rehearsal never runs project code or accepts SQL from the plan. [The tests](../../tests/test_repo_transfer.py) include two owners, history, interrupted loads, mapping drift and a missing ledger entry. Run `python -m unittest discover -s tests -p test_repo_transfer.py -v` and opt into PostgreSQL with `BISIM_TRANSFER_E2E=1`.

## Combined application checks

Install the readers extra or `psycopg[binary]==3.3.10` and the reviewed PostgreSQL 17 image. Open either workflow with `--data move --store postgres`. In Compare select **Check the target with seeded and migrated PostgreSQL data**. Run the transfer preview and confirmation above before capture. A successful transfer returns to draft so the application still has to prove its behavior.

For every approved case Bisim starts two reference jobs, a target with independently projected data and a target on a clone of a fresh reconciled import. The target receives a disposable application connection in its private network namespace. Its role can modify business rows. A separate observer checks those rows and the ordered write history. See [reader setup](repository-driver.md) and the [service exercise](rewrite-trials.md).

The target must include `schema.sql` in the project root. Use the application DDL supplied in the generated task or call `bisim.repo_transfer.application_schema(plan)` on the reviewed PostgreSQL transfer plan. The loader runs the admitted table definitions in a fresh database with schema `work` on the search path. It only accepts the bounded CREATE TABLE grammar, checks the server catalog against a separately constructed witness and rejects missing files, unreviewed statements and changed types. An independent installation needs the same schema and search path. The transfer-only path still uses the reviewed plan directly.

Each target reader must cover every column in the mapped table with the exact two-field logical identity. A SQLite reader can project fields from a related table using a `lookup` with `table`, `local`, `remote` and a `columns` map from output names to parent fields. The remote key must be the parent's single-column primary key. See [the service profile](../../scripts/qualify_service.py). For each step declare ordered `changes`, including an empty list for read-only operations. Check the full row projection for every table at the initial boundary and after each step. The target journal records each action and its previous and new row values. Multiple writes to the same key within one step need separate observable steps to establish their intermediate values. Missing prerequisites withhold the affected comparison.

With `BISIM_TRANSFER_E2E=1`, run `python -m unittest discover -s tests -p test_repo_combined.py -v` to exercise the clean installation, both seed paths, the journal and a mutation confined to the delivered schema.

### Reproduce generated mappings and HTTP deletion

With the pinned PostgreSQL 17 image available locally, use `BISIM_TRANSFER_E2E=1` and run `python -m unittest discover -s tests -p test_repo_mapping.py -v`. It exercises generated mappings for both SQLite and PostgreSQL with an owner-scoped foreign key, interrupted import, two later edits and accepted recovery.

The separate [HTTP exercise](../../tests/test_repo_auto_combined.py) uses generated mappings, profiles and cases on two synthetic Python services. It requires the local `python:3.12-slim` image and a reviewed `bisim-psycopg:trial` image built from this Dockerfile in an empty directory.

```dockerfile
FROM python:3.12-slim
RUN python -m pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: psycopg[binary]==3.3.10
```

Build with `docker build -t bisim-psycopg:trial .` after approving the dependency download. Configure [worker isolation](repository-driver.md), set `BISIM_COMBINED_E2E=1` and run `python -m unittest discover -s tests -p test_repo_auto_combined.py -v`. The exercise starts fresh generations for three deletes and a second candidate that still returns HTTP 204 while deleting a different owner's data. A separate blank migration checks the author brief, submits a fixed test implementation, exports the project, retests it and checks recovery. Use desktop isolation only for reviewed synthetic inputs.

## Accept and export a recovery kit

For data-only SQLite and PostgreSQL runs, inspect the completed transfer and accept its exact `transfer_digest`. This value is distinct from the preview digest and changes on every new trial. The application stays unverified.

```sh
bisim repo accept ID --digest TRANSFER_DIGEST --confirm
```

For combined PostgreSQL runs, first accept the full application decision with `bisim repo accept RUN --digest RESULT_HASH --confirm`. That approval also binds the reviewed transfer. A failed delivery verification withdraws it. Check `recovery_target` and `recovery_available` in `repo status ID` before exporting.

```sh
bisim repo recovery ID --out NEW_PRIVATE_FOLDER --confirm
```

Keep this folder separate from the application. It contains reconstructed SQLite tables in `seed.db`, the mappings and planned edits in `transfer.json`, and a receipt with the original boundary and recovery counts. The controller checks the logical rows again before issuing the receipt. A new operator must review the files and repeat both transfer commands in a fresh workspace. Check the data boundary against the original receipt and use the **new** preview digest. The kit preserves scoped rows and business keys. It omits the original database pages, secondary indexes, permissions, hidden application cases and approval authority. Never use it as a production backup.
