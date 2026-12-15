# Read synthetic databases

Use two independent, frozen stores on a trusted machine. A [data plan](../product/migration-prd.md#3--compare-evidence-across-databases) names the profile, base object and fields. Only the operator supplies locations. A successful comparison covers the requested projections at the observed snapshots. It establishes neither application behavior nor completeness outside that scope.

## Prepare a reader

SQLite needs only Python with SQLite 3.37 or later. Finish a backup, close the writer and use an ordinary local `.db`, `.sqlite` or `.sqlite3` file. Keep the file outside Bisim state. The broker rejects links, live journals and recognized registry databases. Protect the directory from replacement during the run.

Install the pinned optional drivers for a disposable server. The MongoDB driver requires Python 3.11 or later.

```sh
python -m pip install ".[readers]"
```

Give a dedicated account only the schema inspection and read permissions for the fixture. Use a new isolated database, an ephemeral password and a dedicated IPv4 loopback port. Stop all writers and schema changes. Drain consumers through the approved operations before taking either snapshot. Keep the server, port and database fixed between review and comparison. Two aliases for one service do not establish independent copies.

In the private process environment, provide one variable per server matching `BISIM_READER_[A-Z0-9_]{1,48}`. The value must be a JSON object containing exactly the following fields.

| Field | Value |
| --- | --- |
| `port` | Integer between 1024 and 65535. The host is fixed to IPv4 loopback. |
| `database` | An ASCII identifier for the fixture database. Also the authentication database for MongoDB. |
| `user` | An ASCII identifier for a dedicated reader. |
| `password` | Nonempty temporary secret. Keep it out of commands, the mapping, reports and version control. |

Pass the variable **name** as the location. For example, after setting up a private connection and reviewing a SQLite to PostgreSQL plan locally, run the following with the returned review ID in place of `REVIEW_ID`.

```sh
bisim data review --plan plan.json --source original.db --target BISIM_READER_COPY
bisim data compare REVIEW_ID --confirm --plan plan.json --source original.db --target BISIM_READER_COPY
```

Use a clean process without ambient PostgreSQL settings. Clear the private variables after use. These are local synthetic profiles. No remote destinations, production credentials, encrypted transport guarantees, arbitrary queries, views as evidence, CDC, sequence advancement checks or writes are supported.

## What is checked

The [broker](../../bisim/data_readers.py) opens a new connection per side and store. It validates identifiers and streams the projection. The coordinator pins endpoint identity and visible catalog metadata separately. Definitions, values and unredacted driver diagnostics remain private. A catalog change requires fresh review. A failed or denied projection leaves the affected evidence incomplete. A missing MongoDB field remains distinct from an explicit null.

| Profile | Scope | Boundary and remaining gaps |
| --- | --- | --- |
| `sqlite` | Stored columns in ordinary tables. The catalog includes DDL for keys, constraints, defaults, triggers, indexes, sequences, views and generated expressions. | Read-only URI, query-only transaction and trusted schema disabled. Virtual, shadow and generated fields cannot provide evidence. Standalone offline files up to 8 GiB. |
| `postgres` | PostgreSQL 17, UTF-8, ordinary tables in `public`. Catalog includes column definitions, defaults, generated and identity flags, constraints, indexes, triggers, views and relation kinds. | [Read-only repeatable read](https://www.postgresql.org/docs/17/sql-set-transaction.html), streaming cursor and fixed catalog search path. Reject superusers, policy bypass roles, row-secured tables, partitioned and inherited parents, generated columns and custom types. Other schemas are out of scope. |
| `mysql` | MySQL 8.4 InnoDB base tables. Visible column definitions, collations, defaults, generation expressions, keys and references. | [Consistent snapshot](https://dev.mysql.com/doc/refman/8.4/en/commit.html) under repeatable read. Only stored, supported integer, decimal, string and binary columns. A select-only account can lack visibility into triggers and view bodies. This profile cannot establish their equivalence. |
| `mongodb` | MongoDB 8.0, single replica set, direct connection. Collection descriptions, validators and indexes. Top-level scalar and list fields. | One [snapshot session](https://www.mongodb.com/docs/manual/reference/read-concern-snapshot/) across data reads. Catalog commands run separately and require frozen DDL. Document field presence is checked per record. No sharded clusters, standalone servers, dotted paths, custom binary subtypes or ObjectId mapping. |
| `sqlserver` | Blocked until a read profile demonstrates [transaction-level snapshot isolation](https://learn.microsoft.com/en-us/sql/t-sql/statements/set-transaction-isolation-level-transact-sql). | Require the database option, a read-only principal, complete metadata visibility, no row filters and a concurrent insert test that remains invisible until a new transaction. A statement-level snapshot is insufficient. |

The [server adapters](../../bisim/data_server_reader.py) require an operator-controlled service. Endpoint identity is a local file identity or a profile, port and database tuple. A schema pin cannot detect a server replaced at the same address with an identical schema. The operator owns the freeze and authorization. No adapter can infer whether an administrator omitted a required table from the plan.

Reader limits include 4,096 metadata entries, 1 MiB of encoded metadata, 64 projection columns, ten million rows per reader and a fifteen-minute read budget. The comparison imposes separate, tighter limits. SQL values and documents must fit the projection budget. Never interpret a timeout or interrupted cursor as an empty partition.

## Reproduce the fixtures

[Fast controls](../../tests/test_data_readers.py) use temporary SQLite files. The [live suite](../../tests/test_data_readers_live.py) lists the exact image digests. Preload those images in a trusted Docker engine. The test launcher never pulls, mounts a host directory or connects to a supplied database. It publishes an ephemeral loopback port, creates a separate reader, and stops each disposable container after its test.

```sh
python -m unittest discover -s tests -p test_data_readers.py -v
BISIM_READER_E2E=1 python -m unittest discover -s tests -p test_data_readers_live.py -v
```

For each server the suite first checks a typed equivalent projection and one changed borrower. It challenges each projected field and the business key independently. A second store tracks availability for the same return. The suite verifies that an absent cutoff or delayed completion blocks the combined result. The independent availability check remains visible and the combined check passes after the delayed receipt arrives.

Add `BISIM_READER_X6=1` to the live command for one million synthetic children per target. The [benchmark](../../scripts/data_benchmark.py) checks the 100-partition ledger, two changed relationships, an extra key, a missing child, duplicate multiplicity and unchanged partitions. Peak memory measures the Python process, excluding Docker and the server. For independent peaks run one test per fresh Python process. These experiments cover the tested direction only. They do not qualify a production migration.

### Measured server runs

In one local exercise on Windows with Python 3.12.10, the three tests ran sequentially in the order shown. Each reader streamed the same 1,000,000 source records from a 16,904,192-byte SQLite 3.49.1 file and 1,000,001 target records. The comparator used one worker. Each run accounted for 100 partitions, with 95 unchanged, and detected the expected two changed relationships, one missing child, one duplicate and one extra key. Time covers reconciliation including the scans, excluding container and fixture setup. The process high-water mark includes earlier tests.

| Target | Driver | Time (ms) | Client peak (bytes) | Scratch database (bytes) |
| --- | --- | ---: | ---: | ---: |
| PostgreSQL 17.10 | psycopg 3.3.10 | 22,891 | 64,798,720 | 69,943,296 |
| MySQL 8.4.13 | PyMySQL 1.2.4 | 24,219 | 73,109,504 | 69,943,296 |
| MongoDB 8.0.40 | PyMongo 4.20.3 | 25,296 | 81,055,744 | 69,943,296 |

## Fixtures for additional profiles

Keep these designs disabled until their independent fixtures pass the same type, permission, interruption and scale controls. Use equivalent and intentionally divergent records for each.

| Proposed profile | Independent synthetic fixture | Must withhold a pass |
| --- | --- | --- |
| Oracle | Read two tables at one SCN. Compare exact NUMBER scale and an explicit empty-string disposition. | An expired SCN, silent conversion of empty to null or an omitted child. |
| MariaDB | Freeze InnoDB parent and child tables. Replay case-sensitive tenant keys and a generated column. | A nontransactional child, changed collation or a projection supplied by a view. |
| Distributed SQL | Split two tenants across ranges. Read all ranges at a common timestamp and retry after one split. | A changed timestamp, lost range or duplicate during retry. |
| Key-value | Enumerate a versioned namespace with binary keys, tombstones and one expiring key. | An unpinned scan, missing page or expiry during the boundary. |
| Queue | Drain two partitions to recorded offsets. Preserve operation IDs and one redelivery. | A gap, unacknowledged operation or unsupported ordering claim. |
| Object storage | Pin an inventory manifest with object versions, lengths and content digests. Include a multipart object. | A missing listing page, unversioned overwrite or a multipart tag mistaken for a content hash. |
