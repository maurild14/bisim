"""Independent business projections, application controls and recovery evidence."""

import re
import sqlite3
import time
from collections import Counter, defaultdict

from . import transfer_offline as offline
from . import transfer_plan as plans
from .rehearsal import fingerprint

# Approved facts and requests belong to the verifier, never to the transform.
_LOANS = [
    ["north", 17, "S-08", 0],
    ["north", 41, "S-09", 0],
    ["south", 17, "S-32", 0],
    ["south", 41, "S-33", 0],
]
_INITIAL = {"branches": ["north", "south"], "loans": _LOANS, "history": []}
_FIRST = ("north", 17, "librarian")
_SECOND = ("south", 41, "librarian")
_CASES = {
    "history": [],
    "new_write": [_FIRST],
    "retry": [_FIRST, _FIRST],
    "role_denied": [("south", 17, "member")],
    "downstream_job": [_SECOND, _FIRST],
}
_EVENT = "INSERT INTO history (branch, local, event) VALUES (?, ?, 'returned')"
_RELEASE = "UPDATE loans SET released = 1 WHERE branch = ? AND local = ? AND released = 0"
_READ = "SELECT released FROM loans WHERE branch = ? AND local = ?"


def _facts(db):
    branches = [b for (b,) in db.observe("SELECT branch FROM branches ORDER BY branch")]
    loans = [
        list(row)
        for row in db.observe(
            "SELECT branch, local, borrower, released FROM loans ORDER BY branch, local"
        )
    ]
    history = [
        list(row) for row in db.observe("SELECT branch, local, event FROM history ORDER BY id")
    ]
    # Reject out-of-contract values before evidence can enter a report.
    if any(b not in _INITIAL["branches"] for b in branches):
        raise ValueError
    for b, n, borrower, count in loans:
        if (
            b not in _INITIAL["branches"]
            or n not in (17, 41)
            or borrower not in {row[2] for row in _LOANS}
            or type(count) is not int
            or not 0 <= count <= 3
        ):
            raise ValueError
    if any(
        [b, n] not in [row[:2] for row in _LOANS] or event != "returned" for b, n, event in history
    ):
        raise ValueError
    return {"branches": branches, "loans": loans, "history": history}


def _difference(stage, rule, key, expected, observed):
    return {
        "stage": stage,
        "rule": rule,
        "key": key,
        "expected": str(expected),
        "observed": str(observed),
    }


def _reconcile(source, target):
    differences = []
    for name in ("branches", "history"):
        if source[name] != target[name]:
            differences.append(_difference("backfill", name, name, source[name], target[name]))

    def group(facts):
        groups = defaultdict(list)
        for b, n, borrower, released in facts["loans"]:
            groups[b, n].append([borrower, released])
        return groups

    left, right = group(source), group(target)
    matched = 0
    for b, n in sorted(left.keys() | right.keys()):
        a, z = left.get((b, n), []), right.get((b, n), [])
        key = f"{b}/{n}"
        if a == z:
            matched += 1
        elif len(a) != len(z):
            differences.append(_difference("loans", "multiplicity", key, len(a), len(z)))
        else:
            for i, rule in enumerate(("borrower_unchanged", "release_count")):
                if a[0][i] != z[0][i]:
                    differences.append(_difference("loans", rule, key, a[0][i], z[0][i]))
    return matched, differences


def _bind(sql, request):
    params = dict(zip(("branch", "local", "role"), request))
    names = re.findall(r":([a-z]+)", sql)
    return re.sub(r":[a-z]+", "?", sql.rstrip(";\n")), tuple(params[key] for key in names)


def _write(db, request, tree=None):
    branch, local, role = request
    if tree:
        changed = db.execute(*_bind(tree["return.sql"], request)).rowcount
    else:
        changed = db.execute(_RELEASE, (branch, local)).rowcount if role == "librarian" else 0
    if changed:
        db.execute(_EVENT, (branch, local))
    db.commit()
    return changed


def _step(db, request, tree):
    changed = _write(db, request, tree)
    state = _facts(db)
    availability = []
    for b, n, _, _ in _LOANS:
        query = (_READ, (b, n)) if not tree else _bind(tree["availability.sql"], (b, n, request[2]))
        values = db.observe(*query)
        availability.append(values[0][0] if values else None)
    # Run the downstream projection independently of the application response.
    totals = dict(
        db.observe("SELECT branch, COUNT(*) FROM history GROUP BY branch ORDER BY branch")
    )
    return {"changed": changed, "state": state, "availability": availability, "job": totals}


def _control(requests):
    released = set()
    history = []
    steps = []
    for b, n, role in requests:
        changed = role == "librarian" and (b, n) not in released
        if changed:
            released.add((b, n))
            history.append([b, n, "returned"])
        loans = [[x, y, user, int((x, y) in released)] for x, y, user, _ in _LOANS]
        steps.append(
            {
                "changed": int(changed),
                "state": {**_INITIAL, "loans": loans, "history": list(history)},
                "availability": [row[3] for row in loans],
                "job": dict(Counter(row[0] for row in history)),
            }
        )
    return {"initial": _INITIAL, "steps": steps}


def _trace(run, side, requests, tree):
    with run.clone(side) as db:
        initial = _facts(db)
        if initial != _INITIAL:
            raise ValueError
        return {
            "initial": initial,
            "steps": [_step(db, r, None if side == "R" else tree) for r in requests],
        }


def _applications(run, tree, result):
    for name, requests in _CASES.items():
        expected = _control(requests)
        references = [_trace(run, "R", requests, tree) for _ in range(2)]
        if any(item != expected for item in references):
            result["gaps"].append("unstable_reference")
            continue
        traces = {}
        for side in ("T", "M"):
            trace = _trace(run, side, requests, tree)
            traces[side] = trace
            for index, (a, b) in enumerate(zip(expected["steps"], trace["steps"], strict=True), 1):
                for rule in a:
                    if a[rule] != b[rule]:
                        result["differences"].append(
                            _difference(name, rule, f"{side}/{index}", a[rule], b[rule])
                        )
        result["checks"].append(
            {
                "case": name,
                "passed": all(t == expected for t in traces.values()),
                "R": [fingerprint(t) for t in references],
                **{s: fingerprint(t) for s, t in traces.items()},
            }
        )


def _elapsed(start):
    return (time.monotonic_ns() - start + 999999) // 1000000


def _before(run):
    started = time.monotonic_ns()
    source = run.source
    unchanged = _facts(source) == _facts(run.snapshot) == _INITIAL
    if unchanged:
        source.reopen()
        try:
            # Prove the reopened original accepts a write without keeping it.
            unchanged = source.execute(_RELEASE, _FIRST[:2]).rowcount == 1
        finally:
            source.rollback()
            source.fence()
    return {
        "branch": "before",
        "method": "reopen",
        "passed": unchanged and _facts(source) == _INITIAL,
        "elapsed_ms": _elapsed(started),
        "lost": 0,
    }


def _after(run, method, tree):
    # Capture each committed event in order. The independent expected ledger
    # detects a truncated stream even if the last available offset looks valid.
    expected = _control([_FIRST, _SECOND])["steps"][-1]["state"]
    with run.clone("M") as live:
        for request in (_FIRST, _SECOND):
            _write(live, request, tree)
        started = time.monotonic_ns()
        live.fence()
        final = _facts(live)
        log = final["history"]
        if method == "gap":
            log = log[:-1]
        complete = final == expected and log == expected["history"]
        recovered = False
        if complete and method in ("reverse", "forward"):
            # Forward-only plans must never write to the old shape.
            with run.clone("R" if method == "reverse" else "M") as copy:
                if _facts(copy) == _INITIAL:
                    for b, n, _ in log:
                        if copy.execute(_RELEASE, (b, n)).rowcount != 1:
                            raise ValueError
                        copy.execute(_EVENT, (b, n))
                        copy.commit()
                    copy.fence()
                    recovered = _facts(copy) == final and _facts(run.source) == _INITIAL
    return {
        "branch": "after",
        "method": method,
        "passed": recovered,
        "elapsed_ms": _elapsed(started),
        "lost": 0 if recovered else None,
        "required": len(expected["history"]),
        "available": len(log),
        "final": fingerprint(final),
    }


def _complete(proof, plan, bundle):
    pin = {
        "generation": proof["generation"],
        "mapping": bundle["branch"],
        "proposal": fingerprint(bundle),
        "boundary": fingerprint({**_INITIAL, "branches": [["north"], ["south"]]}),
        "target": plan["target"],
    }
    stages = [("branches", 2), ("loans", 2), ("loans", 2), ("history", 0)]
    resume = {"none": None, "before": 1, "after": 2}[plan["interrupt"]]
    return (
        all(proof[k] == v for k, v in pin.items())
        and proof["interruption"] == plan["interrupt"]
        and proof["resume_index"] == resume
        and proof["resumed"] is (resume is not None)
        and proof["generated_keys"] is True
        and len(proof["chunks"]) == len(stages)
        and all(
            all(chunk[k] == v for k, v in pin.items())
            and chunk["index"] == i
            and (chunk["stage"], chunk["rows"]) == stages[i]
            and re.fullmatch("[a-f0-9]{64}", chunk["digest"])
            for i, chunk in enumerate(proof["chunks"])
        )
    )


def _run(run, plan, bundle, result):
    proof = run.evidence
    result.update(
        chunks=len(proof["chunks"]),
        resumed=proof["resumed"],
        pause_ms=proof["pause_ms"],
        transfer=proof,
    )
    if not _complete(proof, plan, bundle):
        result["gaps"].append("incomplete_transfer")
    if proof["pause_ms"] > plan["pause_ms"]:
        result["gaps"].append("write_pause_exceeded")
    if proof["restore_ms"] > plan["recovery_ms"]:
        result["gaps"].append("restore_budget_exceeded")
    before = _before(run)
    result["recovery"].append(before)
    source = _facts(run.snapshot)
    if not before["passed"] or source != _INITIAL:
        result["gaps"].append("source_unverified")
        return
    target = _facts(run.migrated)
    result["projections"] = {"source": fingerprint(source), "target": fingerprint(target)}
    result["reconciled"], result["differences"] = _reconcile(source, target)
    if result["differences"] or result["gaps"]:
        result["gaps"].append("post_load_checks_withheld")
        return
    if plan["mode"] == "combined":
        _applications(run, bundle["application"], result)
        if len(result["checks"]) != len(_CASES):
            result["gaps"].append("incomplete_controls")
    after = _after(run, plan["recovery"], bundle["application"])
    result["recovery"].append(after)
    if not after["passed"]:
        result["gaps"].append("log_gap" if plan["recovery"] == "gap" else "recovery_unavailable")
    if any(row["elapsed_ms"] > plan["recovery_ms"] for row in result["recovery"]):
        result["gaps"].append("recovery_budget_exceeded")


def verify(plan, proposal):
    bundle = plans.validate(plan, proposal)
    result = {
        "schema": "transfer-evidence/v2",
        "differences": [],
        "gaps": [],
        "reconciled": 0,
        "total": len(_LOANS),
        "checks": [],
        "recovery": [],
        "chunks": 0,
        "resumed": False,
        "pause_ms": 0,
        "application": "required" if plan["mode"] == "combined" else "unverified",
        "proposal": fingerprint(bundle),
        "base": plan["base"],
    }
    try:
        with offline.rehearse(
            plan["target"], bundle["branch"], result["proposal"], plan["interrupt"]
        ) as run:
            _run(run, plan, bundle, result)
    except (ValueError, OSError, sqlite3.Error, KeyError, TypeError, IndexError):
        result["gaps"].append("evidence_unavailable")
    if result["differences"]:
        result.update(
            verdict="regression", recommendation="hold", reason=result["differences"][0]["rule"]
        )
    elif result["gaps"]:
        result.update(verdict="inconclusive", recommendation="hold", reason=result["gaps"][0])
    else:
        result.update(verdict="pass", recommendation="go", reason="complete")
    return result
