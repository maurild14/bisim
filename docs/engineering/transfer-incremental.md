# Rehearse a PostgreSQL 18 restart

Can a transfer reconnect after committing a change and losing its acknowledgement? In this [X10 experiment](../product/acceptance.md#migration-release-tests), a second delivery of the same delete and insert must leave exactly three loans. A stale offset must stop the transfer even if the row count still looks right.

## Run both controls

Use a trusted local Linux Docker engine and Python 3.10+. Preload the reviewed image explicitly. Each command starts two disposable servers. The [runner](../../bisim/transfer_incremental.py) uses the image's own psql client. No database URLs, credentials, volumes from the host or Python database drivers are needed.

```sh
docker pull postgres:18-alpine@sha256:160c9d77c84f677c94b26bd4756374f9e5a482a2d225b727776e4d8ad864bf58
python -m bisim transfer incremental --case clean --confirm --json
python -m bisim transfer incremental --case gap --confirm --json
```

| Case | Expected evidence | Operator action |
| --- | --- | --- |
| `clean` | `pass`, two ordered commit positions, one redelivery, matching control and identical fence and acknowledgement positions | Keep the recommendation on hold pending independent qualification. |
| `gap` | `inconclusive`, `history_gap` and a nonzero exit | Discard the generation. Start over with a new paired snapshot and stream. |

A missing engine or image, a timeout or failed cleanup makes the experiment unavailable. The CLI suppresses raw server and Docker diagnostics.

## Where the result comes from

1. A PostgreSQL [logical slot](https://www.postgresql.org/docs/18/protocol-replication.html) starts a repeatable read with `SNAPSHOT 'use'`. The source reads one key range. Two writer sessions overlap. One updates a borrower and later moves a key. The other deletes and inserts a loan, committing first. The second range still sees the original rows. The slot buffers the changes during the copy.
2. The operator fixture disconnects both writers, disables their login, revokes writes and acquires a table lock. It records the flushed log position. The reader checks the column definitions and primary key again, along with slot status, retention and outstanding writers.
3. The destination maps integer copy and borrower columns into a bigint item key and a prefixed text member. The decoder recognizes only this fixture's four event shapes. It groups complete transactions by commit order. A checkpoint and its changes commit together. The restarted client sees the same first transaction twice and skips it only when its checkpoint and payload digest agree.
4. An uninterrupted control runs in a separate target schema. Both schemas persist the final fence. A read-only observer compares every key, member and progress entry. Only then does the runner acknowledge the source and verify that the stream drained.
5. The gap control deliberately advances the source slot beyond the snapshot before applying its changes. Compare `requested_lsn` with `slot_lsn` to see why the saved offset is no longer usable. The reader refuses to infer continuity from the remaining rows.

## Scope and limits

The [local tests](../../tests/test_transfer_incremental.py) exercised PostgreSQL 18.7 on both sides with the pinned Alpine image. The clean run matched all three records and the stale offset blocked replay. Set `BISIM_INCREMENTAL_E2E=1` and run `python -m unittest discover -s tests -p test_transfer_incremental.py` to include the live controls.

This experiment exercises client reconnection and forced offset loss. Database crashes, natural WAL recycling, general CDC consumers, DDL replication and independent operator qualification remain open. The fixture uses the bundled `test_decoding` extension and a single source table. It cannot approve an [offline transfer](transfer.md) or authorize production changes.

The servers run as a non-root user with no external network, TCP listeners or host mounts. Each gets one CPU, 512 MiB memory, a 256 MiB temporary data directory and a 32 MiB slot retention budget. The decoder reads at most 33 messages per probe and rejects output of 8 KiB or more. A hard interruption can leave containers behind. After all experiments stop, inspect only containers labeled `org.bisim.incremental=1` on the local engine.
