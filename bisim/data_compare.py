"""Compare canonical facts without disclosing their keys or projected values."""

import sqlite3
from contextlib import closing
from hashlib import sha256
from itertools import groupby
from operator import itemgetter
from time import monotonic

MAX_ROWS = 4_000_000  # per reader
MAX_RECORD = 128 * 1024
MAX_PAGES = 262_144  # 1 GiB at 4096 bytes per page
MAX_SECONDS = 300
COUNTERS = (
    "source_rows",
    "target_rows",
    "source_keys",
    "target_keys",
    "source_duplicates",
    "target_duplicates",
    "missing",
    "additional",
    "fields",
    "relationships",
)


class _BudgetExceeded(Exception):
    pass


class _IncompleteRead(Exception):
    pass


def _observations(rows):
    try:
        yield from rows
    except Exception:  # noqa: BLE001 - reader errors may contain private values or paths
        raise _IncompleteRead from None


def gap(reason, partitions=100):
    """Keep all planned partitions visible even when neither reader could start."""
    if type(partitions) is not int or not 1 <= partitions <= 100:
        raise ValueError("invalid_partition_count")
    if type(reason) is not str or reason not in (
        "missing_reader",
        "drift",
        "incomplete_read",
        "invalid_values",
        "missing_cutoff",
        "unsupported_profile",
        "unsettled",
        "same_snapshot",
        "ambiguous_identity",
        "budget_exceeded",
        "storage_error",
    ):
        reason = "incomplete_read"
    return {
        "verdict": "inconclusive",
        "complete": False,
        "reason": reason,
        "counts": dict.fromkeys((*COUNTERS, "invalid_source", "invalid_target"), 0),
        "examples": [],
        "ledger": [
            dict(
                dict.fromkeys(COUNTERS, 0),
                partition=i,
                source_read=False,
                target_read=False,
                hash_match=None,
            )
            for i in range(partitions)
        ],
        "metrics": {"partitions": partitions, "concurrency": 1, "spill_bytes": 0, "duration_ms": 0},
    }


def _pack(value):
    return len(value).to_bytes(4, "big") + value


def _unpack(payload):
    start = 0
    while start < len(payload):
        size = int.from_bytes(payload[start : start + 4], "big")
        start += 4
        yield payload[start : start + size]
        start += size


def _read(db, rows, side, report, width, relationships, deadline):
    # The primary key stores one copy per distinct projection, including when
    # a skewed partition consists entirely of duplicates of a single identity.
    if side == "source":
        write = "INSERT INTO facts VALUES(?,?,?,1,0) ON CONFLICT DO UPDATE SET s=s+1"
    else:
        write = "INSERT INTO facts VALUES(?,?,?,0,1) ON CONFLICT DO UPDATE SET t=t+1"
    invalid = "invalid_" + side
    partitions = len(report["ledger"])

    def records():
        nonlocal width
        for index, record in enumerate(_observations(rows)):
            if index >= MAX_ROWS or monotonic() > deadline:
                raise _BudgetExceeded
            if (
                type(record) is not tuple
                or len(record) != 2
                or type(record[0]) is not bytes
                or not record[0]
                or type(record[1]) is not tuple
                or len(record[1]) > 64
                or any(type(field) is not bytes for field in record[1])
                or any(i >= len(record[1]) for i in relationships)
                or (width is not None and width != len(record[1]))
            ):
                report["counts"][invalid] += 1
                continue
            key, fields = record
            if len(key) + sum(map(len, fields)) > MAX_RECORD:
                raise _BudgetExceeded
            width = len(fields)
            bucket = int.from_bytes(sha256(key).digest()[:8], "big") % partitions
            yield bucket, key, b"".join(map(_pack, fields))

    try:
        db.executemany(write, records())
    except _IncompleteRead:
        return width, False
    if not report["counts"][invalid]:
        for partition in report["ledger"]:
            partition[side + "_read"] = True
    return width, True


def _compare_partition(db, part, examples, relationships, unique, deadline):
    bucket = part["partition"]
    rows = db.execute("SELECT k,v,s,t FROM facts WHERE bucket=? ORDER BY k,v", (bucket,))
    left_hash, right_hash = sha256(), sha256()

    def example(kind, field=None):
        if len(examples) < 8:
            examples.append({"partition": bucket, "ordinal": ordinal, "kind": kind, "field": field})

    for ordinal, (key, group) in enumerate(groupby(rows, itemgetter(0)), 1):
        source = target = missing = additional = 0
        left = right = None
        for _, payload, s, t in group:
            if monotonic() > deadline:
                raise _BudgetExceeded
            source += s
            target += t
            # Hashes are for triage only. Compare every occurrence even if
            # the digests agree, and never publish a guessable content hash.
            framed = _pack(key) + _pack(payload)
            if s:
                left = payload
                left_hash.update(framed + s.to_bytes(4, "big"))
            if t:
                right = payload
                right_hash.update(framed + t.to_bytes(4, "big"))
            if not unique:
                # A bag has no business keys. Only identical projections
                # contribute repeated occurrences within its scope.
                part["source_duplicates"] += max(0, s - 1)
                part["target_duplicates"] += max(0, t - 1)
                missing += max(0, s - t)
                additional += max(0, t - s)

        for side, count in (("source", source), ("target", target)):
            part[side + "_rows"] += count
            if unique and count:
                part[side + "_keys"] += 1
                part[side + "_duplicates"] += count - 1
                if count > 1:
                    example(side + "_duplicate")

        if unique:
            missing = source if not target else 0
            additional = target if not source else 0
            if source == target == 1 and left != right:
                for i, (a, b) in enumerate(zip(_unpack(left), _unpack(right), strict=True)):
                    if a != b:
                        kind = "relationship" if i in relationships else "field"
                        part[kind + "s"] += 1
                        example(kind, i)

        # A partial stream can prove presence, never absence.
        if missing and part["target_read"]:
            part["missing"] += missing
            example("missing")
        if additional and part["source_read"]:
            part["additional"] += additional
            example("additional")
    if part["source_read"] and part["target_read"]:
        part["hash_match"] = left_hash.digest() == right_hash.digest()


def compare(source, target, *, partitions=100, relationships=(), unique=True):
    """Consume each reader once. A None record is an unprojectable observation.

    Each other record is (business_key_bytes, tuple_of_canonical_field_bytes).
    In multiset mode compare occurrence counts of full projections. There is
    no privileged pairing between two different values under the same key.
    """
    if (
        type(unique) is not bool
        or type(relationships) is not tuple
        or len(relationships) > 64
        or any(type(i) is not int or not 0 <= i < 64 for i in relationships)
        or len(set(relationships)) != len(relationships)
    ):
        raise ValueError("invalid_comparison")
    report = gap("incomplete_read", partitions)
    start = monotonic()
    deadline = start + MAX_SECONDS
    try:
        # Empty filename requests SQLite's private delete-on-close scratch
        # database. Never attach the registry or either application store.
        with closing(sqlite3.connect("")) as db:
            db.execute("PRAGMA page_size=4096")
            db.execute(f"PRAGMA max_page_count={MAX_PAGES}")
            db.execute("PRAGMA cache_size=-16384")
            db.execute("PRAGMA journal_mode=OFF")
            db.execute("""
                CREATE TABLE facts(
                    bucket INTEGER, k BLOB, v BLOB, s INTEGER, t INTEGER,
                    PRIMARY KEY(bucket, k, v)
                ) WITHOUT ROWID
            """)
            width, source_done = _read(db, source, "source", report, None, relationships, deadline)
            _, target_done = _read(db, target, "target", report, width, relationships, deadline)
            db.commit()
            report["metrics"]["spill_bytes"] = db.execute("PRAGMA page_count").fetchone()[0] * 4096
            for part in report["ledger"]:
                # Publish counts, hash and examples together at a partition boundary.
                pending = part.copy()
                examples = report["examples"].copy()
                _compare_partition(db, pending, examples, relationships, unique, deadline)
                part.update(pending)
                report["examples"] = examples
                for counter in COUNTERS:
                    report["counts"][counter] += part[counter]
    except _BudgetExceeded:
        report["reason"] = "budget_exceeded"
    except sqlite3.Error as exc:
        exhausted = getattr(exc, "sqlite_errorcode", None) == getattr(sqlite3, "SQLITE_FULL", 13)
        report["reason"] = "budget_exceeded" if exhausted else "storage_error"
    else:
        counts = report["counts"]
        if source_done and target_done:
            if counts["invalid_source"] or counts["invalid_target"]:
                report["reason"] = "invalid_values"
            elif not counts["source_rows"] and not counts["target_rows"]:
                report["reason"] = "empty"
            else:
                report.update(complete=True, reason="equal", verdict="pass")
    violations = ("missing", "additional", "fields", "relationships")
    if unique:
        violations += ("source_duplicates", "target_duplicates")
    if any(report["counts"][k] for k in violations):
        report["verdict"] = "regression"
        if report["complete"]:
            report["reason"] = "difference"
    report["metrics"]["duration_ms"] = round((monotonic() - start) * 1000)
    return report
