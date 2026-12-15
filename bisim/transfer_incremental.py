"""PostgreSQL 18 logical decoding experiment. No caller-supplied endpoints or SQL."""

import os
import re
import time
from contextlib import contextmanager

from .rehearsal import fingerprint
from .sandbox import _docker
from .source import ConfigurationError

IMAGE = "postgres:18-alpine@sha256:160c9d77c84f677c94b26bd4756374f9e5a482a2d225b727776e4d8ad864bf58"


class Incomplete(Exception):
    """One of the required boundaries could not be established."""

    def __init__(self, reason, **evidence):
        super().__init__(reason)
        self.evidence = evidence


def _require(condition, reason):
    if not condition:
        raise Incomplete(reason)


@contextmanager
def _database(endpoint):
    def docker(*args, data=None):
        return _docker("--host", endpoint, *args, data=data)

    flags = [
        "--rm",
        "--pull=never",
        "--detach",
        "--user=postgres",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--cpus=1",
        "--pids-limit=64",
        "--memory=512m",
        "--log-driver=none",
        "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=16m",
        "--tmpfs=/var/lib/postgresql:rw,nosuid,nodev,noexec,uid=70,gid=70,size=256m",
        "--tmpfs=/var/run/postgresql:rw,nosuid,nodev,noexec,uid=70,gid=70,size=1m",
        "--label=org.bisim.incremental=1",
        "--env=POSTGRES_HOST_AUTH_METHOD=trust",
    ]
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "NO_PROXY", "ALL_PROXY"):
        flags.extend([f"--env={key}=", f"--env={key.lower()}="])
    container = docker(
        "run",
        *flags,
        IMAGE,
        "postgres",
        "-c",
        "listen_addresses=",
        "-c",
        "wal_level=logical",
        "-c",
        "max_slot_wal_keep_size=32MB",
        "-c",
        "shared_buffers=32MB",
        "-c",
        "statement_timeout=5000",
        "-c",
        "lock_timeout=1000",
    )
    _require(re.fullmatch("[a-f0-9]{64}", container), "invalid_container")

    def query(sql, *, replication=False):
        connection = "dbname=postgres" + (" replication=database" if replication else "")
        result = docker(
            "exec",
            "-i",
            container,
            "psql",
            "-XqAt",
            "-v",
            "ON_ERROR_STOP=1",
            "-d",
            connection,
            data=sql.encode("ascii"),
        )
        _require(len(result) < 8192, "buffer_limit")
        return result

    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                # PID 1 is postgres only after the temporary init server exits.
                if docker("exec", container, "cat", "/proc/1/comm") == "postgres":
                    version = query("SHOW server_version_num;")
                    _require(re.fullmatch("18[0-9]{4}", version), "wrong_version")
                    break
            except ConfigurationError:
                pass
            time.sleep(0.25)
        else:
            raise Incomplete("database_start_failed")
        yield query, int(version)
    finally:
        docker("stop", "-t", "3", container)


_SOURCE = """
CREATE EXTENSION dblink;
CREATE ROLE writer LOGIN;
CREATE ROLE observer;
CREATE TABLE loans (copy int PRIMARY KEY, borrower int NOT NULL);
GRANT SELECT, INSERT, UPDATE, DELETE ON loans TO writer;
GRANT SELECT ON loans TO observer;
INSERT INTO loans VALUES (17,8),(18,1),(19,2);
DO $setup$
BEGIN
    PERFORM dblink_connect('one','dbname=postgres user=writer');
    PERFORM dblink_connect('two','dbname=postgres user=writer');
END $setup$;
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
CREATE_REPLICATION_SLOT bisim LOGICAL test_decoding (SNAPSHOT 'use');
{catalog}
SELECT copy, borrower FROM loans WHERE copy < 18;
DO $writes$
BEGIN
    PERFORM dblink_exec('one','BEGIN; UPDATE loans SET borrower=32 WHERE copy=17');
    PERFORM dblink_exec('two','BEGIN; DELETE FROM loans WHERE copy=18;
                              INSERT INTO loans VALUES (20,4); COMMIT');
    PERFORM dblink_exec('one','UPDATE loans SET copy=21 WHERE copy=19; COMMIT');
    PERFORM dblink_disconnect('one');
    PERFORM dblink_disconnect('two');
END $writes$;
SELECT copy, borrower FROM loans WHERE copy >= 18 ORDER BY copy;
COMMIT;
ALTER ROLE writer NOLOGIN;
REVOKE INSERT, UPDATE, DELETE ON loans FROM writer;
BEGIN;
LOCK TABLE loans IN SHARE MODE NOWAIT;
SELECT pg_current_wal_flush_lsn();
COMMIT;
"""

_PEEK = """
SELECT lsn, xid, data FROM pg_logical_slot_peek_changes(
    'bisim', NULL, 32, 'skip-empty-xacts', '1'
) LIMIT 33;
"""


# Capture visible definitions while the snapshot is live and compare them again after
# closing admission. The exercise has one writer principal and no prepared transactions.
_CATALOG = """
SELECT string_agg(attname || ':' || atttypid::text || ':' ||
    attnotnull::text, ',' ORDER BY attnum), pg_get_indexdef('loans_pkey'::regclass)
FROM pg_attribute
WHERE attrelid='loans'::regclass AND attnum > 0 AND NOT attisdropped;
"""
_FENCE = """
SELECT confirmed_flush_lsn,
    wal_status IN ('reserved','extended') AND invalidation_reason IS NULL
        AND pg_current_wal_lsn() - restart_lsn <= 33554432,
    NOT (SELECT rolcanlogin FROM pg_roles WHERE rolname='writer')
        AND NOT has_table_privilege('writer', 'loans', 'INSERT, UPDATE, DELETE')
        AND NOT EXISTS (SELECT FROM pg_stat_activity WHERE usename='writer')
        AND NOT EXISTS (SELECT FROM pg_prepared_xacts)
FROM pg_replication_slots WHERE slot_name='bisim' AND plugin='test_decoding';
"""

_LSN = r"[0-9A-F]{1,8}/[0-9A-F]{1,8}"
_COLUMN = r"copy\[integer\]:([1-9][0-9]{0,4})"
_ROW = _COLUMN + r" borrower\[integer\]:([1-9][0-9]{0,4})"
_OPERATIONS = {
    "delete": "DELETE: " + _COLUMN,
    "insert": "INSERT: " + _ROW,
    "update": "UPDATE: " + _ROW,
    "move": "UPDATE: old-key: " + _COLUMN + " new-tuple: " + _ROW,
}


def _position(lsn):
    _require(re.fullmatch(_LSN, lsn), "invalid_boundary")
    high, low = lsn.split("/")
    return (int(high, 16) << 32) + int(low, 16)


def _event(message):
    for action, pattern in _OPERATIONS.items():
        match = re.fullmatch(r"table public\.loans: " + pattern, message)
        if match:
            return action, tuple(map(int, match.groups()))
    raise Incomplete("unexpected_change")


def _transactions(records, start, fence):
    """Begin LSNs can go backwards across overlapping writers. Order by commit."""
    previous = _position(start)
    seen = set()
    batches = []
    opened = None
    events = []
    last = previous
    for line in records.splitlines():
        lsn, xid, data = line.split("|", 2)
        position = _position(lsn)
        _require(_position(start) <= position <= _position(fence), "invalid_boundary")
        _require(re.fullmatch("[0-9]{1,10}", xid), "invalid_transaction")
        if opened is None:
            _require(xid not in seen and data == f"BEGIN {xid}", "unexpected_transaction")
            seen.add(xid)
            opened = xid
        elif xid != opened or position < last:
            raise Incomplete("transaction_order")
        elif data == f"COMMIT {xid}":
            _require(position > previous and events, "commit_order")
            batches.append((lsn, tuple(events)))
            events = []
            previous = position
            opened = None
        else:
            events.append(_event(data))
        last = position
    _require(opened is None, "outstanding_transaction")
    expected = [["delete", "insert"], ["update", "move"]]
    actual = [[name for name, _ in batch] for _, batch in batches]
    _require(actual == expected, "history_gap")
    return batches


def _boundary(source, start, catalog):
    observed = source(_CATALOG)
    _require(observed == catalog, "schema_drift")
    fields = source(_FENCE).split("|")
    _require(len(fields) == 3, "history_gap")
    if fields[0] != start:
        _position(fields[0])
        raise Incomplete("history_gap", requested_lsn=start, slot_lsn=fields[0])
    _require(fields[1] == "t", "retention_limit")
    _require(fields[2] == "t", "unfenced_writer")


def _insert(key, borrower):
    return f"INSERT INTO holdings VALUES ({key}, 'S-{borrower}');"


def _change(name, values):
    if name == "insert":
        return _insert(*values)
    if name == "delete":
        return f"DELETE FROM holdings WHERE item={values[0]};"
    old, new, member = values if name == "move" else (values[0], *values)
    return f"UPDATE holdings SET item={new}, member='S-{member}' WHERE item={old};"


def _seed(schema, rows, start):
    inserts = "".join(_insert(*row) for row in rows)
    return f"""
    BEGIN;
    CREATE SCHEMA {schema};
    SET LOCAL search_path TO {schema};
    CREATE TABLE holdings (item bigint PRIMARY KEY, member text NOT NULL);
    CREATE TABLE progress (boundary pg_lsn PRIMARY KEY, digest text NOT NULL);
    GRANT USAGE ON SCHEMA {schema} TO observer;
    GRANT SELECT ON holdings, progress TO observer;
    {inserts}
    INSERT INTO progress VALUES ('{start}', 'snapshot');
    COMMIT;
    """


def _digest(events):
    return fingerprint([[name, list(values)] for name, values in events])


def _apply(schema, previous, position, events):
    # No decoded text becomes SQL. Only integers and validated LSNs cross this boundary.
    digest = _digest(events)
    mutations = "\n".join(
        _change(name, values) + " IF NOT FOUND THEN RAISE EXCEPTION 'Missing key'; END IF;"
        for name, values in events
    )
    return f"""
    BEGIN;
    SET LOCAL search_path TO {schema};
    LOCK TABLE progress IN EXCLUSIVE MODE;
    DO $apply$
    BEGIN
        IF EXISTS (SELECT FROM progress WHERE boundary='{position}' AND digest='{digest}') THEN
            RETURN;
        END IF;
        IF (SELECT boundary FROM progress ORDER BY boundary DESC LIMIT 1)
               IS DISTINCT FROM '{previous}'::pg_lsn THEN
            RAISE EXCEPTION 'Unexpected checkpoint';
        END IF;
        {mutations}
        INSERT INTO progress VALUES ('{position}', '{digest}');
    END $apply$;
    COMMIT;
    """


def _replay(target, schema, start, batches):
    statements = []
    previous = start
    for position, events in batches:
        statements.append(_apply(schema, previous, position, events))
        previous = position
    target("\n".join(statements))


def _project(target, schema):
    return target(f"""
        BEGIN READ ONLY;
        SET LOCAL ROLE observer;
        SET LOCAL search_path TO {schema};
        SELECT item, member FROM holdings ORDER BY item;
        SELECT boundary, digest FROM progress ORDER BY boundary;
        COMMIT;
    """).splitlines()


def _exercise(case, source, target):
    # The first range is read before two concurrent transactions. The second
    # range must still include the deleted row after both writers commit.
    output = source(_SOURCE.format(catalog=_CATALOG), replication=True).splitlines()
    _require(len(output) == 6, "incomplete_snapshot")
    slot, start, _, plugin = output[0].split("|")
    catalog, fence = output[1], output[-1]
    _require(slot == "bisim" and plugin == "test_decoding", "unknown_stream")
    _require(_position(start) < _position(fence), "invalid_boundary")
    rows = [tuple(map(int, row.split("|"))) for row in output[2:-1]]
    _require(rows == [(17, 8), (18, 1), (19, 2)], "unstable_snapshot")
    target(
        "CREATE ROLE observer;" + _seed("control", rows, start) + _seed("candidate", rows, start)
    )
    if case == "gap":
        # Deliberately discard unacknowledged history. Resuming from start is now unsafe.
        source(f"SELECT pg_replication_slot_advance('bisim', '{fence}');")
    _boundary(source, start, catalog)
    batches = _transactions(source(_PEEK), start, fence)
    # The writer fence also covers catalog-only WAL after the last data commit.
    # Persist its position on each target before acknowledging the source slot.
    _require(_position(batches[-1][0]) < _position(fence), "invalid_boundary")
    drained = [*batches, (fence, ())]
    _replay(target, "control", start, drained)
    # Disconnect after the first durable commit with no acknowledgement.
    _replay(target, "candidate", start, batches[:1])
    _boundary(source, start, catalog)
    replay = _transactions(source(_PEEK), start, fence)
    _require(replay == batches, "redelivery_changed")
    _replay(target, "candidate", start, [*replay, (fence, ())])
    _boundary(source, start, catalog)
    reference = source(
        "BEGIN READ ONLY; SET LOCAL ROLE observer; "
        "SELECT copy, 'S-' || borrower FROM loans ORDER BY copy; COMMIT;"
    )
    observed = _project(target, "candidate")
    control = _project(target, "control")
    _require(reference.splitlines() == ["17|S-32", "20|S-4", "21|S-2"], "reference_changed")
    _require(len(observed) == 7 and len(control) == 7, "missing_evidence")
    expected = [f"{start}|snapshot", *[f"{lsn}|{_digest(events)}" for lsn, events in drained]]
    _require(observed[3:] == control[3:] == expected, "incomplete_progress")
    if observed != control or observed[:3] != reference.splitlines():
        return {"verdict": "regression", "reason": "projection_mismatch"}
    acknowledged = source(f"SELECT end_lsn FROM pg_replication_slot_advance('bisim', '{fence}');")
    _require(acknowledged == fence and not source(_PEEK), "drain_incomplete")
    _boundary(source, fence, catalog)
    source("SELECT pg_drop_replication_slot('bisim');")
    return {
        "verdict": "pass",
        "reason": "reconciled",
        "rows": len(rows),
        "snapshot_lsn": start,
        "commit_lsns": [lsn for lsn, _ in batches],
        "transactions": [[name for name, _ in events] for _, events in batches],
        "fence_lsn": fence,
        "acknowledged_lsn": acknowledged,
        "redeliveries": 1,
        "control_matched": True,
    }


def run(case):
    """Run the isolated diagnostic. Even a passing experiment grants no approval."""
    if case not in ("clean", "gap"):
        raise ConfigurationError("Unknown incremental case.")
    report = {
        "schema": "transfer-incremental/v2",
        "case": case,
        "image": IMAGE,
        "recommendation": "hold",
        "verdict": "inconclusive",
        "reason": "experiment_unavailable",
    }
    try:
        endpoint = _docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
        for host in (endpoint, os.environ.get("DOCKER_HOST", endpoint)):
            _require(host.startswith(("unix:///", "npipe:////./pipe/")), "local_engine_required")
        with _database(endpoint) as (source, original), _database(endpoint) as (target, migrated):
            _require(original == migrated, "wrong_version")
            report["server_version_num"] = original
            result = _exercise(case, source, target)
    except Incomplete as error:
        report.update(reason=str(error), **error.evidence)
    except (ConfigurationError, ValueError):
        pass
    else:
        report.update(result)
    return report
