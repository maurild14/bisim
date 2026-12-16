"""Coordinate independently pinned, read-only observations of offline stores."""

import hashlib
import json
import re
import secrets
from contextlib import ExitStack
from itertools import islice
from pathlib import Path

from . import data_compare, data_mapping, data_readers

SIDES = ("source", "target")
STEPS = ("before", "delta", "after")
RECEIPT = ["cutoff", "operation", "admission_closed", "drained", "completed"]


def fingerprint(value):
    """Closed plans have ASCII field names and only exact, safe JSON integers."""
    data = json.dumps(
        value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(data.encode()).hexdigest()


def engine():
    root = Path(__file__).parent
    files = [
        root / (name + ".py")
        for name in (
            "data_demo",
            "data_evidence",
            "data_mapping",
            "data_compare",
            "data_readers",
            "data_server_reader",
        )
    ]
    return fingerprint([hashlib.sha256(p.read_bytes()).hexdigest() for p in files])


def validate(plan):
    if (
        set(plan) != {"schema", "stores", "partitions", "cutoff"}
        or plan["schema"] != "data-plan/v1"
        or type(plan["partitions"]) is not int
        or not 1 <= plan["partitions"] <= 100
        or not isinstance(plan["stores"], list)
        or not 1 <= len(plan["stores"]) <= 4
    ):
        raise ValueError
    cutoff = plan["cutoff"]
    if cutoff is not None:
        if set(cutoff) != {"token", "operations"}:
            raise ValueError
        ops = cutoff["operations"]
        if (
            not isinstance(ops, list)
            or not 1 <= len(ops) <= 1024
            or any(
                not re.fullmatch("[A-Za-z0-9_.-]{1,64}", name) for name in [cutoff["token"], *ops]
            )
            or len(ops) != len(set(ops))
        ):
            raise ValueError
    for store in plan["stores"]:
        if set(store) != {"source", "target", "checks"} or any(
            store[side] not in data_readers.CAPABILITIES for side in SIDES
        ):
            raise ValueError
        checks = store["checks"]
        if set(checks) not in ({"before"}, set(STEPS)):
            raise ValueError
        for mapping in checks.values():
            data_mapping.validate(mapping)
    return fingerprint(plan)


def _open(stack, store, locations):
    return [
        stack.enter_context(data_readers.open_reader(store[side], location))
        for side, location in zip(SIDES, locations, strict=True)
    ]


def _pin(reader):
    metadata = json.dumps(reader.inventory(), sort_keys=True, allow_nan=False).encode()
    return {
        "identity": hashlib.sha256(reader.identity.encode()).hexdigest(),
        "schema": hashlib.sha256(metadata).hexdigest(),
    }


def review(plan, locations):
    """Return a private receipt. No mapping, credential or catalog text is saved."""
    record = {"schema": "data-review/v1", "engine": engine(), "plan": validate(plan), "pins": []}
    seen = set()
    for store, pair in zip(plan["stores"], locations, strict=True):
        with ExitStack() as stack:
            readers = _open(stack, store, pair)
            identities = {r.identity for r in readers}
            if len(identities) != 2 or identities & seen:
                raise ValueError
            seen.update(identities)
            record["pins"].append([_pin(reader) for reader in readers])
    return {"id": fingerprint(record), **record}


def _settled(reader, cutoff):
    # This table belongs to the trusted fixture coordinator. Require all and
    # only the approved operations at a single boundary, never a clock estimate.
    try:
        ops = set(cutoff["operations"])
        for row in islice(reader.rows("bisim_cutoff", RECEIPT), len(ops) + 1):
            if row["cutoff"] != cutoff["token"] or row["operation"] not in ops:
                return False
            if any(type(row[k]) is not int or row[k] != 1 for k in RECEIPT[2:]):
                return False
            ops.remove(row["operation"])
        return not ops
    except (data_readers.ReaderError, KeyError, TypeError):
        return False


def _check(readers, mapping, partitions):
    stats = {}
    report = data_compare.compare(
        *(
            data_mapping.project(reader, mapping, side, stats)
            for reader, side in zip(readers, SIDES)
        ),
        partitions=partitions,
        relationships=tuple(mapping["relationships"]),
        unique=mapping["cardinality"] != "multiset",
    )
    report["metrics"]["spill_bytes"] += stats.pop("group_bytes", 0)
    return {**report, **stats, "claim": "multiset" if not mapping["key"] else "entities"}


def _store(store, pair, pins, partitions, cutoff, multiple):
    def gaps(reason):
        return {step: data_compare.gap(reason, partitions) for step in store["checks"]}

    if any(not data_readers.CAPABILITIES[store[s]]["comparison"] for s in SIDES):
        return gaps("unsupported_profile")
    try:
        with ExitStack() as stack:
            readers = _open(stack, store, pair)
            if readers[0].identity == readers[1].identity:
                return gaps("same_snapshot")
            if [_pin(r) for r in readers] != pins:
                return gaps("drift")
            if multiple and cutoff is None:
                return gaps("missing_cutoff")
            if cutoff is not None and not all(_settled(r, cutoff) for r in readers):
                return gaps("unsettled")
            results = gaps("missing_reader")
            for step in STEPS:
                if step in results:
                    try:
                        results[step] = _check(readers, store["checks"][step], partitions)
                    except data_readers.ReaderError:
                        # No retry on an uncertain snapshot. The completed
                        # checkpoints retain their own facts and verdict.
                        break
            return results
    except data_readers.ReaderError:
        return gaps("missing_reader")


def reconcile(plan, locations, receipt):
    if (
        receipt["plan"] != validate(plan)
        or receipt["engine"] != engine()
        or receipt["schema"] != "data-review/v1"
        or fingerprint({k: v for k, v in receipt.items() if k != "id"}) != receipt["id"]
    ):
        raise ValueError
    stores = plan["stores"]
    results = [
        _store(store, pair, pins, plan["partitions"], plan["cutoff"], len(stores) > 1)
        for store, pair, pins in zip(stores, locations, receipt["pins"], strict=True)
    ]
    checks = [
        {
            "store": f"store_{i + 1}",
            "checkpoint": step,
            "source_records": None,
            "target_records": None,
            **result[step],
        }
        for step in STEPS
        for i, result in enumerate(results)
        if step in result
    ]
    complete = all(c["complete"] for c in checks)
    failure = next((c for c in checks if c["verdict"] == "regression"), None)
    gap = next((c for c in checks if not c["complete"]), None)
    verdict = "regression" if failure else "pass" if complete else "inconclusive"
    return {
        "schema_version": 2,
        "schema": "data/v1",
        "id": secrets.token_hex(16),
        "engine": receipt["engine"],
        "state": "finished",
        "verdict": verdict,
        "complete": complete,
        "reason": "difference" if failure else gap["reason"] if gap else "equal",
        "next_action": {
            "pass": "review_data_scope",
            "regression": "inspect_first_difference",
            "inconclusive": "restore_missing_evidence",
        }[verdict],
        "required_capabilities": ["read_only_snapshot", "full_projection"],
        "application": "unverified",
        "checks": checks,
    }
