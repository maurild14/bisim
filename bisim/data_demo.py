"""Disposable library rehearsal. Neither the viewer nor a plan can choose a path."""

import json
import sqlite3
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from .data_evidence import SIDES, STEPS, fingerprint, reconcile, review

CASES = (
    "control",
    "swap",
    "dropped",
    "duplicate",
    "missing-reader",
    "delayed",
    "missing-cutoff",
    "swap-gap",
)
KEY = ["tenant", "branch", "loan"]
DEFAULT = {
    "schema": "mapping/v1",
    "key": KEY,
    "cardinality": "1:N",
    "source": {"table": "loans", "fields": ["borrower", "fee", "history"]},
    "target": {"table": "events", "fields": ["member", "charge", "event"], "position": "position"},
    "types": ["text", "decimal:2", "multiset:text"],
    "relationships": [0],
}
CUTOFF = {"token": "close-17", "operations": ["return-north-17"]}


def draft(shape):
    mapping = deepcopy(DEFAULT)
    mapping["cardinality"] = shape
    if shape == "1:1":
        mapping["target"] = {"table": "documents", "fields": ["member", "charge", "history"]}
    elif shape == "N:1":
        mapping["source"], mapping["target"] = mapping["target"], mapping["source"]
    elif shape != "1:N":
        raise ValueError
    return mapping


def _simple(table, field):
    return {
        "schema": "mapping/v1",
        "cardinality": "1:1",
        "key": KEY,
        "source": {"table": table, "fields": [field]},
        "target": {"table": table, "fields": [field]},
        "types": ["integer"],
        "relationships": [],
    }


def _plan(mapping):
    after = deepcopy(mapping)
    for side in SIDES:
        after[side]["table"] += "_after"
    return {
        "schema": "data-plan/v1",
        "partitions": 8,
        "cutoff": CUTOFF,
        "stores": [
            {
                "source": "sqlite",
                "target": "sqlite",
                "checks": {
                    "before": mapping,
                    "delta": _simple("releases", "released"),
                    "after": after,
                },
            },
            {
                "source": "sqlite",
                "target": "sqlite",
                "checks": {step: _simple("availability_" + step, "copies") for step in STEPS},
            },
        ],
    }


def _source(db):
    db.execute("CREATE TABLE loans(tenant,branch,loan,borrower,fee,history)")
    db.executemany(
        "INSERT INTO loans VALUES ('library',?,17,?,?,?)",
        [
            ("north", "S-08", "2.00", json.dumps(["issued", "renewed", "notified"])),
            ("south", "S-32", "0.00", json.dumps(["issued", "renewed"])),
        ],
    )
    db.execute("CREATE TABLE loans_after AS SELECT * FROM loans")
    db.execute("CREATE TABLE releases(tenant,branch,loan,released)")
    db.execute("INSERT INTO releases SELECT tenant,branch,loan,1 FROM loans WHERE branch='north'")
    db.execute(
        "UPDATE loans_after SET history=? WHERE branch='north'",
        (json.dumps(["issued", "renewed", "notified", "returned"]),),
    )


def _target(db, case):
    # Independent event history and identifiers. Do not derive T from R.
    db.execute(
        "CREATE TABLE events(tenant,branch,loan,member,alternate_member,charge,event,position)"
    )
    db.execute("CREATE TABLE documents(tenant,branch,loan,member,alternate_member,charge,history)")
    db.execute("CREATE TABLE documents_after AS SELECT * FROM documents")
    swapped = case in ("swap", "swap-gap")
    for branch, member, other, fee, events in (
        ("north", "S-08", "S-32", "2.00", ["issued", "renewed", "notified"]),
        ("south", "S-32", "S-08", "0.00", ["issued", "renewed"]),
    ):
        if branch == "north" and case == "dropped":
            events.pop()
        if branch == "north" and case == "duplicate":
            events.append("renewed")
        values = (branch, other if swapped else member, other, fee)
        db.execute(
            "INSERT INTO documents VALUES ('library',?,17,?,?,?,?)", (*values, json.dumps(events))
        )
        final = events + ["returned"] if branch == "north" else events
        db.execute(
            "INSERT INTO documents_after VALUES ('library',?,17,?,?,?,?)",
            (*values, json.dumps(final)),
        )
        for position, event in enumerate(events):
            db.execute(
                "INSERT INTO events VALUES ('library',?,17,?,?,?,?,?)",
                (branch, other if swapped else member, other, fee, event, position),
            )
    db.execute("CREATE TABLE events_after AS SELECT * FROM events")
    db.execute("""INSERT INTO events_after SELECT tenant,branch,loan,member,alternate_member,
                  charge,'returned',(SELECT count(*) FROM events WHERE branch='north')
                  FROM events WHERE branch='north' AND position=0""")
    db.execute("""CREATE TABLE releases AS SELECT tenant,branch,loan,count(*) AS released
                  FROM events_after WHERE event='returned' GROUP BY tenant,branch,loan""")


def _availability(db, pending):
    db.execute("CREATE TABLE availability_before(tenant,branch,loan,copies)")
    db.execute(
        "INSERT INTO availability_before VALUES ('library','north',17,0),('library','south',17,0)"
    )
    db.execute("CREATE TABLE availability_after AS SELECT * FROM availability_before")
    db.execute("CREATE TABLE availability_delta AS SELECT * FROM availability_before")
    if not pending:
        _release(db)


def _release(db):
    for table in ("availability_after", "availability_delta"):
        db.execute(f"UPDATE {table} SET copies=1 WHERE branch='north' AND loan=17")


def _prepare(path, store, side, case):
    pending = store == 1 and side == "target" and case in ("delayed", "missing-cutoff")
    with closing(sqlite3.connect(path)) as db, db:
        if store == 1:
            _availability(db, pending)
        elif side == "source":
            _source(db)
        else:
            _target(db, case)
        db.execute("CREATE TABLE bisim_cutoff(cutoff,operation,admission_closed,drained,completed)")
        if not (pending and case == "missing-cutoff"):
            db.execute(
                "INSERT INTO bisim_cutoff VALUES ('close-17','return-north-17',1,?,?)",
                (int(not pending), int(not pending)),
            )


def demo(case, mapping=None):
    if case not in CASES:
        raise ValueError
    if mapping is None:
        mapping = deepcopy(DEFAULT)
    # Only permit the reviewed editor choices. No arbitrary projection,
    # reader name, path or saved evidence reference can originate in a browser.
    allowed = draft(mapping["cardinality"])
    reverse = allowed["cardinality"] == "N:1"
    events = "source" if reverse else "target"
    if mapping["types"][0] == "nfc":
        allowed["types"][0] = "nfc"
    if mapping["types"][2] == "ordered:text":
        allowed["types"][2] = "ordered:text"
    if mapping[events]["fields"][0] == "alternate_member":
        allowed[events]["fields"][0] = "alternate_member"
    if fingerprint(mapping) != fingerprint(allowed):
        raise ValueError
    plan = _plan(allowed)
    with TemporaryDirectory(prefix="bisim-data-") as directory:
        locations = []
        for store in range(2):
            pair = [Path(directory) / f"store{store}-{side}.db" for side in SIDES]
            locations.append(pair)
            for side, path in zip(reversed(SIDES) if reverse and store == 0 else SIDES, pair):
                _prepare(path, store, side, case)
        receipt = review(plan, locations)
        if case in ("missing-reader", "swap-gap"):
            locations[1][1].unlink()

        def run():
            report = reconcile(plan, locations, receipt)
            for check in report["checks"]:
                check["store"] = "loans" if check["store"] == "store_1" else "availability"
            return report

        result = run()
        if case == "delayed" and result["checks"][1]["reason"] == "unsettled":
            # One bounded drain. Commit the outstanding effect and receipt
            # together, close the writer and reacquire every read transaction.
            with closing(sqlite3.connect(locations[1][1])) as db, db:
                _release(db)
                db.execute("UPDATE bisim_cutoff SET drained=1,completed=1")
            result = run()
            result["settlement_retries"] = 1
        return {**result, "case": case, "mapping": allowed}


def viewer_action(payload):
    if payload == {}:
        return {
            "mapping": draft("1:N"),
            "templates": [draft(shape) for shape in ("1:N", "1:1", "N:1")],
        }
    if set(payload) != {"case", "mapping"} or not isinstance(payload["mapping"], dict):
        raise ValueError
    try:
        return demo(payload["case"], payload["mapping"])
    except (IndexError, KeyError):
        raise ValueError from None
