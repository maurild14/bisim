"""Internal X11 developer exercise. Synthetic mutations cannot qualify an external adoption."""

import json
import os
import unittest
from collections import Counter
from contextlib import nullcontext
from dataclasses import dataclass
from unittest.mock import patch

from bisim import transfer_offline as offline
from bisim import transfer_plan as plans
from bisim import transfer_verify as verifier


@dataclass(frozen=True)
class Fault:
    name: str
    critical: bool
    stage: str
    rule: str
    key: str
    mutation: tuple


# Freeze the expected checkpoint, rule and logical location before any trial.
# Wrong writes, lost records and ownership changes receive the critical designation.
CODE = (
    Fault("north only", True, "downstream_job", "state", "1", ("return", ":branch", "'north'")),
    Fault("copy 17 only", True, "downstream_job", "state", "1", ("return", ":local", "17")),
    Fault(
        "member write",
        True,
        "role_denied",
        "changed",
        "1",
        ("return", " AND :role = 'librarian'", ""),
    ),
    Fault("duplicate return", True, "retry", "changed", "2", ("return", " AND released = 0", "")),
    Fault(
        "double release",
        True,
        "retry",
        "state",
        "2",
        ("return", "released = 1", "released = released + 1", " AND released = 0", ""),
    ),
    Fault(
        "never available",
        False,
        "new_write",
        "availability",
        "1",
        ("availability", "released", "0"),
    ),
    Fault(
        "always available",
        False,
        "new_write",
        "availability",
        "1",
        ("availability", "released", "1"),
    ),
    Fault(
        "read wrong branch",
        False,
        "new_write",
        "availability",
        "1",
        ("availability", ":branch", "'north'"),
    ),
    Fault(
        "read wrong copy", False, "new_write", "availability", "1", ("availability", ":local", "17")
    ),
    Fault(
        "single row cache",
        False,
        "new_write",
        "availability",
        "1",
        ("availability", ":local", "17", ":branch", "'north'"),
    ),
)

# Index the four synthetic loans in source order, independently of physical IDs.
TRANSFER = (
    Fault(
        "branches reversed", True, "loans", "borrower_unchanged", "north/17", ("order", 2, 3, 0, 1)
    ),
    Fault(
        "north borrowers exchanged",
        True,
        "loans",
        "borrower_unchanged",
        "north/17",
        ("order", 1, 0, 2, 3),
    ),
    Fault(
        "south borrowers exchanged",
        True,
        "loans",
        "borrower_unchanged",
        "south/17",
        ("order", 0, 1, 3, 2),
    ),
    Fault(
        "copy 41 collision", True, "loans", "borrower_unchanged", "north/41", ("order", 0, 3, 2, 1)
    ),
    Fault("off by one", True, "loans", "borrower_unchanged", "north/17", ("order", 1, 2, 3, 0)),
    Fault("stale owner", True, "loans", "borrower_unchanged", "south/17", ("order", 0, 1, 1, 3)),
    Fault("skipped first row", True, "loans", "multiplicity", "north/17", ("omit", 0)),
    Fault("truncated final range", True, "loans", "multiplicity", "south/41", ("omit", 3)),
    Fault("copied release flag", True, "loans", "release_count", "south/17", ("count", 2, 1)),
    Fault("doubled release count", True, "loans", "release_count", "north/41", ("count", 1, 2)),
)

# A dormant trigger travels with the migrated generation. T and both references stay clean.
INTERACTION = (
    Fault(
        "missing event",
        True,
        "new_write",
        "job",
        "M/1",
        ("NEW.id = 1", "DELETE FROM history WHERE id=NEW.id"),
    ),
    Fault(
        "extra event",
        True,
        "new_write",
        "job",
        "M/1",
        (
            "NEW.id = 1",
            "INSERT INTO history(branch,local,event) VALUES(NEW.branch,NEW.local,NEW.event)",
        ),
    ),
    Fault(
        "wrong event branch",
        True,
        "new_write",
        "job",
        "M/1",
        ("NEW.branch='north'", "UPDATE history SET branch='south' WHERE id=NEW.id"),
    ),
    Fault(
        "wrong event copy",
        True,
        "new_write",
        "state",
        "M/1",
        ("NEW.local=17", "UPDATE history SET local=41 WHERE id=NEW.id"),
    ),
    Fault(
        "release reverted",
        True,
        "new_write",
        "availability",
        "M/1",
        ("NEW.branch='north'", "UPDATE loans SET released=0 WHERE branch='north' AND local=17"),
    ),
    Fault(
        "cross branch release",
        True,
        "new_write",
        "availability",
        "M/1",
        ("NEW.branch='north'", "UPDATE loans SET released=1 WHERE branch='south' AND local=17"),
    ),
    Fault(
        "owner overwritten",
        True,
        "downstream_job",
        "state",
        "M/1",
        ("NEW.local=41", "UPDATE loans SET borrower='S-08' WHERE branch='south' AND local=41"),
    ),
    Fault(
        "sibling removed",
        True,
        "downstream_job",
        "state",
        "M/1",
        ("NEW.branch='south'", "DELETE FROM loans WHERE branch='north' AND local=41"),
    ),
    Fault(
        "prior event lost",
        True,
        "downstream_job",
        "job",
        "M/2",
        ("NEW.id=2", "DELETE FROM history WHERE id=1"),
    ),
    Fault(
        "prior release overwritten",
        True,
        "downstream_job",
        "availability",
        "M/2",
        ("NEW.id=2", "UPDATE loans SET released=0 WHERE branch='south' AND local=41"),
    ),
)


def _inject(fault, bundle):
    if fault in CODE:
        name, *replacements = fault.mutation
        path = name + ".sql"
        for before, after in zip(replacements[::2], replacements[1::2], strict=True):
            bundle["application"][path] = bundle["application"][path].replace(before, after)
        return nullcontext()
    if fault in TRANSFER:
        original = offline._parts

        def mutated(records, mapping):
            mode, *args = fault.mutation
            rows = records["loans"].copy()
            if mode == "order":
                rows = [
                    (b, n, rows[i][2], value)
                    for (b, n, _, value), i in zip(rows, args, strict=True)
                ]
            elif mode == "omit":
                rows.pop(args[0])
            else:
                rows[args[0]] = (*rows[args[0]][:3], args[1])
            return original({**records, "loans": rows}, mapping)

        return patch.object(offline, "_parts", mutated)

    original_load = offline._backfill

    def with_trigger(db, *args):
        receipt = original_load(db, *args)
        condition, effect = fault.mutation
        db.execute(
            "CREATE TRIGGER synthetic AFTER INSERT ON history "
            f"WHEN NEW.event='returned' AND {condition} BEGIN {effect}; END"
        )
        db.commit()
        return receipt

    return patch.object(offline, "_backfill", with_trigger)


def _detected(fault, report):
    if report["verdict"] != "regression":
        return False
    differences = {(row["stage"], row["rule"], row["key"]) for row in report["differences"]}
    keys = [f"{side}/{fault.key}" for side in ("T", "M")] if fault in CODE else [fault.key]
    if fault in INTERACTION and any(key.startswith("T/") for _, _, key in differences):
        return False
    return all((fault.stage, fault.rule, key) in differences for key in keys)


@unittest.skipUnless(os.getenv("BISIM_TRANSFER_STUDY") == "1", "Opt-in synthetic X11 controls")
class TransferStudy(unittest.TestCase):
    def test_internal_mutations_and_clean_controls(self):
        faults = CODE + TRANSFER + INTERACTION
        self.assertEqual(len(faults), 30)
        self.assertEqual(len({f.mutation for f in faults}), 30)
        critical = sum(f.critical for f in faults)
        self.assertGreaterEqual(critical, 12)
        missed = []
        false_go = 0
        plan = plans.build()
        for fault in faults:
            bundle = plans.recipe(plan)
            with _inject(fault, bundle):
                report = verifier.verify(plan, bundle)
            if not _detected(fault, report):
                missed.append(fault)
            false_go += report["recommendation"] == "go"

        controls = Counter()
        for index in range(100):
            plan = plans.build(
                interrupt=("none", "before", "after")[index % 3],
                recovery=("forward", "reverse")[index % 2],
            )
            report = verifier.verify(plan, plans.recipe(plan))
            controls[report["verdict"]] += 1
        print(
            json.dumps(
                {
                    "exercise": "synthetic_x11",
                    "detected": len(faults) - len(missed),
                    "critical": critical,
                    "critical_detected": critical - sum(f.critical for f in missed),
                    "false_go": false_go,
                    "controls": dict(controls),
                },
                sort_keys=True,
            ),
            flush=True,
        )
        self.assertEqual([f.name for f in missed if f.critical], [])
        self.assertLessEqual(len(missed), 3)
        self.assertEqual(false_go, 0)
        self.assertGreaterEqual(controls["pass"], 97)
        self.assertLessEqual(controls["regression"], 1)
        self.assertLessEqual(controls["inconclusive"], 2)
