# Move tables while the source keeps writing

The [stream module](../../bisim/transfer_stream.py) copies reviewed tables into PostgreSQL 17, follows later changes and opens the target only after a fenced comparison passes. It implements S04 of the [application PRD](../product/application-migration-prd.md#transfer-and-operational-rehearsal). It is a Python interface for operators and the [cutover rehearsal](cutover.md). There is no CLI command yet.

## Prepare both databases

- Use PostgreSQL 17 on both sides with `wal_level=logical` on each side that must be captured. Every other version returns `unsupported_version`.
- Set `REPLICA IDENTITY FULL` on every reviewed table. Otherwise an unchanged large value or old key could be missing from the log.
- Connect with a role that can create publications, replication slots, triggers and schemas and can set `session_replication_role`. In practice this is a superuser on a disposable database. The application writer must be another role without ownership.
- Name every source table and column once. List deliberately ignored tables under `excluded`. An unlisted table or standalone sequence returns `unreviewed_object`.

```python
plan = {
    "tables": [
        {
            "source": "public.orders",
            "target": "shop.purchases",
            "columns": {"id": "number", "note": "memo"},
        }
    ],
    "excluded": ["public.sessions"],
}
with Stream(source_dsn, target_dsn, plan, name="move", writer="app") as move:
    move.start()           # snapshot, slot and keyed copy
    move.drain()           # committed changes, repeat while the source is live
    move.fence()           # the source database rejects writes from here on
    move.drain()
    move.reconcile()       # rows, relations, aggregates and sequences
    move.enable_writes()   # one target transaction transfers authority
```

Starting installs a `bisim_stream` schema and a write guard trigger in both databases. Calling `retire` removes the slot and publication but leaves the guard in place.

## What a restart does

| Interruption | Recovery |
| --- | --- |
| During the copy | Continue after the last committed key. The exported snapshot is gone, so changes replace rows until the log passes the new read. |
| After a target commit, before acknowledgement | The source delivers again. The stored offset skips those transactions. |
| During a fence or comparison | Repeat the call. Writes stay closed. |

## Refusals

| Code | Meaning and action |
| --- | --- |
| `history_gap` | The slot is missing, advanced, invalidated or from another server. Call `reseed` to empty the target and build a new generation. |
| `schema_drift` | A definition changed after the snapshot. Reverting it is not enough. Call `reseed`. |
| `unsupported_truncate`, `apply_conflict` | The log cannot be applied safely. Inspect, then `reseed`. |
| `retention_limit` | The slot retains more than `max_retained` bytes. Raise the limit deliberately or `reseed`. |
| `not_fenced`, `not_drained`, `reconciliation_required` | Finish the previous step first. |
| `writer_privileged` | The writer owns a table, inherits a grant or is a superuser. Use a separate role. |

Views, unlogged, partitioned, inherited and foreign tables, large objects, generated columns, descending or cyclic sequences and tables without an immediate primary key have their own `unsupported_*` codes.

## SQLite source

`SqliteTransfer(live_path, backup_path, target_dsn, plan, ...)` offers the same calls. `start` loads a consistent online backup. `fence` adds triggers that make the live file reject writes to reviewed tables. `drain` then compares the frozen file with the target and brings the later writes. Keys need an integer or text type.

## Scope and limits

Run the live controls with Docker and the reviewed image already present:

```sh
BISIM_STREAM_E2E=1 python -m unittest discover -s tests -p test_transfer_stream.py
```

One server held both databases in those tests. Separate servers, a database crash, failover and large volumes remain unmeasured. A transaction above `max_changes` is refused. `pg_logical_slot_peek_binary_changes` decodes each group on the server before the client reads it. A superuser can disable the guard, so keep that role away from applications. Rollback of a fenced SQLite file requires `unfence`.
