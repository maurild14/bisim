# Rehearse a switchover you can reverse

The [cutover controller](../../bisim/cutover.py) moves lab reads, then write authority, between two loopback services and brings both back. It implements S05 of the [application PRD](../product/application-migration-prd.md#transfer-and-operational-rehearsal) on top of the [stream](transfer-stream.md). It never executes a production cutover. Production without both approvals returns an authority code such as `separate_owner_required`. With both it returns `production_not_executed`.

## Sequence

1. `rehearse_inverse` switches, writes and returns on two disposable databases. Its record is the tested inverse.
2. `approve` binds the artifact, environment, operator, time window and inverse digest. A newer approval replaces the older one of that role. Production also needs an owner with another identity. The caller must authenticate identities first.
3. `prepare` copies and follows the old database.
4. `shadow` sends `GET` and `HEAD` to both services and returns the old answer. Writes are never duplicated.
5. `advance_reads` moves through 1%, 10%, 50% and 100%. Each request key keeps its route as the share grows.
6. `switch` refuses new writes, waits for requests and queues, fences the old database, reconciles, starts the inverse journal and transfers authority.
7. `revert` freezes the new side, replays the journal, reconciles and returns authority.
8. `report` looks for every acknowledged write and measures recovery.

Reads move before the write switch because the old database is then still current, so a rollback of reads loses nothing.

## Gates

| Condition | Result |
| --- | --- |
| Less than 600 seconds or 1,000 reads in a step | Pause |
| A difference that remains after the stream catches up | Send all reads back immediately |
| Error rate more than 0.5 points above the old side | Send all reads back |
| p95 above 1.2 times the old side in the same step | Send all reads back |
| Changed, expired, revoked or missing approval | No traffic change |
| Missing, blocked or lagging stream | No traffic change |
| Irreversible effect without an approved compensation | No write switch |
| Failed gate after the drain began | Reopen the old writer and record `aborted` |

A `lab` setting with `seconds`, `requests` and `reason` shortens the steps. The report always includes it. Production refuses it.

## After a crash

Open the same file with the same configuration and repeat the last call. Events are append-only and linked by digest. If the transfer of authority committed before its event, the controller records it without transferring again. A second controller on one file makes the first return `stale_controller`.

Expiry never blocks `revert` or `roll_back_reads`. If the journal is broken, `revert` stops with writes closed. `cancel_revert` reopens the new side.

## Scope and limits

```sh
BISIM_STREAM_E2E=1 python -m unittest discover -s tests -p test_cutover.py
```

The live test uses two databases in one PostgreSQL 17 server, two small HTTP services and three concurrent writers with shortened steps. `BISIM_CUTOVER_FULL=1` uses the default thresholds and takes about an hour. The [phase record](../product/application-results.md#cutover-rehearsal) lists the measured runs. A real load balancer, external queues and recovery at larger volumes remain unmeasured. `pending` and `observe` report what the operator connects. The controller cannot detect an undeclared effect. It records request keys in its local file, so use synthetic ones.
