"""Pure v3 composite evaluation. Preserve type, order, multiplicity and independent gaps."""

import json
import re
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass

from . import evaluator
from .repo_effects import contracts
from .repo_store import Denied, digest, require

BOUNDARIES = ("before", "response", "event", "commit")
INVALID = (ValueError, TypeError, IndexError, KeyError, RecursionError, OverflowError)


def pointer(root, path):
    require(isinstance(path, str) and path.startswith("/"))
    for token in path[1:].split("/"):
        require(not re.search(r"~(?![01])", token))
        key = token.replace("~1", "/").replace("~0", "~")
        if type(root) is list:
            require(re.fullmatch(r"0|[1-9][0-9]{0,8}", key))
            root = root[int(key)]
        else:
            require(type(root) is dict)
            root = root[key]
    return root


@dataclass(frozen=True)
class _Number:
    # Never use a user-constructible JSON object as a number in the comparator.
    kind: str
    literal: str


def equal(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return list(a) == list(b) and all(equal(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(equal(x, y) for x, y in zip(a, b))
    if type(a) in (bool, int):
        evaluator._typed("boolean" if type(a) is bool else "integer", a)
    return a == b


def _object(items):
    require(len(items) == len(dict(items)))
    return dict(items)


def _number(value):
    require(len(value) <= 256)
    if "." in value or "e" in value.lower():
        # The JSON decoder checks the grammar. Keep exponent and trailing zeros,
        # never expand an exponent or round via IEEE-754.
        if "e" not in value.lower():
            evaluator._typed("decimal", value)
        return _Number("decimal", value)
    evaluator._typed("bigint", value)
    n = int(value)
    return n if abs(n) < 2**53 else _Number("bigint", value)


def _validate(value, depth=0):
    require(depth <= 8)
    if type(value) is list:
        for item in value:
            _validate(item, depth + 1)
    elif type(value) is dict:
        for key, item in value.items():
            require(type(key) is str)
            key.encode("utf-8")
            _validate(item, depth + 1)
    elif type(value) is str:
        value.encode("utf-8")
    elif type(value) is int:
        evaluator._typed("integer", value)
    else:
        require(value is None or type(value) in (bool, _Number))


def project(value, method):
    if method == "singleton":
        if type(value) is str:
            value = [value]
    elif method == "object":
        require(type(value) is dict)
        value = dict(sorted(value.items()))
    elif method == "boolean":
        require(type(value) in (bool, int) and value in (0, 1))
        value = bool(value)
    elif method == "json":
        require(type(value) is str and len(value) <= 1048576)
        value = json.loads(
            value,
            object_pairs_hook=_object,
            parse_int=_number,
            parse_float=_number,
            parse_constant=lambda _: require(False),
        )
    else:
        require(method == "strict")
    _validate(value)
    return value


def _display(value):
    """Make projected facts serializable without colliding with a literal object."""
    if isinstance(value, _Number):
        return {"$numeric": value.kind, "value": value.literal}
    if isinstance(value, list):
        return [_display(item) for item in value]
    if isinstance(value, dict):
        # Escape the reserved namespace injectively. Keep non-ASCII names in
        # the raw input, since canonical evidence accepts ASCII keys only.
        return {
            (k if k.isascii() and not k.startswith("$") else "$key:" + k.encode().hex()): _display(
                v
            )
            for k, v in value.items()
        }
    return value


def _escape(key):
    return "/" + key.replace("~", "~0").replace("/", "~1")


def locate(a, b):
    if type(a) is list and type(b) is list:
        for i, (x, y) in enumerate(zip(a, b)):
            if not equal(x, y):
                return f"/{i}" + locate(x, y)
        if len(a) != len(b):
            return "/length"
    if type(a) is dict and type(b) is dict:
        for key in a:
            if key not in b:
                return _escape(key)
            if not equal(a[key], b[key]):
                return _escape(key) + locate(a[key], b[key])
        for key in b:
            if key not in a:
                return _escape(key)
    return ""


def _observations(records, roles, receipts, context, gaps):
    readings = {}
    for role in roles:
        rec = records.get(role, {})
        if not isinstance(rec, dict):
            rec = {}
        generation, reset = rec.get("generation"), rec.get("reset")
        if not (
            all(type(k) is str and k and receipts[k] == 1 for k in (generation, reset))
            and type(rec.get("artifact")) is str
            and rec["artifact"]
        ):
            for reason in rec.get("gaps", []) if type(rec.get("gaps")) is list else []:
                if isinstance(reason, str) and re.fullmatch("[a-z_]{1,64}", reason):
                    gaps.append({**context, "side": role, "reason": reason})
            gaps.append({**context, "side": role, "reason": "no_independent_generation"})
            continue
        if type(rec.get("facts")) is not dict or type(rec.get("gaps")) is not list:
            gaps.append({**context, "side": role, "reason": "incomplete_receipt"})
            continue
        readings[role] = rec["facts"]
        for reason in rec["gaps"]:
            code = (
                reason
                if isinstance(reason, str) and re.fullmatch("[a-z_]{1,64}", reason)
                else "observation_failed"
            )
            gaps.append({**context, "side": role, "reason": code})
    return readings


def _collect(op, case, records, roles, receipts, gaps):
    context = {
        "operation": op["id"],
        "case": case["id"],
        "actor": case["actor"],
        "entity": case["entity"],
    }
    readings = _observations(records, roles, receipts, context, gaps)
    steps = {s["id"]: i for i, s in enumerate(case["steps"])}

    def order(rule):
        return steps[rule["step"]], BOUNDARIES.index(rule["at"]), rule["id"]

    for rule in sorted(case["rules"], key=order):
        where = {
            **context,
            "step": rule["step"],
            "at": rule["at"],
            "rule": rule["id"],
            "path": rule["path"],
        }
        actual = {}
        raw = {}
        method = rule.get("normalize", "strict")
        try:
            expected = project(rule["expected"], method)
        except INVALID:
            gaps.append({**where, "reason": "invalid_expectation"})
            expected = None
        else:
            for role in roles:
                try:
                    value = pointer(readings[role][rule["step"]][rule["at"]], rule["path"])
                    actual[role] = project(value, method)
                    raw[role] = value
                except INVALID:
                    gaps.append({**where, "side": role, "reason": "missing_or_invalid_observation"})
        control = (
            op["id"],
            case["actor"],
            case["entity"],
            rule["step"],
            rule["at"],
            rule["id"],
            rule["path"],
            method,
        )
        yield where, expected, actual, raw, control


def _matches(expected, actual, roles):
    return all(role in actual and equal(actual[role], expected) for role in roles)


def _empty(value):
    return type(value) in (list, dict) and not value


def _assess(rows, roles, controls, checks, gaps, violations, proofs):
    # Check a reader's initial observation before accepting any of its commit facts.
    # A missing independent reader does not invalidate a different reader's proof.
    ready = set()
    missing = set()
    inconsistent = set()
    for where, expected, actual, raw, control in rows:
        reader = where["path"].split("/", 2)[1]
        at = where["at"]
        stable = _matches(expected, actual, ("R1", "R2"))
        matched = _matches(expected, actual, roles)
        credible = True
        for value in [expected, *actual.values()]:
            if _empty(value) and (control, type(value)) not in controls:
                gaps.append({**where, "reason": "missing_nonempty_control"})
                credible = False
                break
        if not stable:
            gaps.append({**where, "reason": "unstable_or_unexpected_reference"})
        if at == "before":
            for role in roles:
                if credible and stable and _matches(expected, actual, [role]):
                    ready.add((reader, role))
                else:
                    missing.add((reader, role))
                    if role in actual and not equal(actual[role], expected):
                        inconsistent.add(role)
                    gaps.append({**where, "side": role, "reason": "invalid_starting_state"})
        for candidate in roles:
            if at == "before":
                continue
            independent = ("R1", "R2", candidate)
            valid = credible and inconsistent.isdisjoint(independent)
            if at == "commit":
                if any(
                    (reader, role) not in ready or (reader, role) in missing for role in independent
                ):
                    gaps.append({**where, "side": candidate, "reason": "missing_initial_read"})
                    valid = False
            elif any(role in independent for _, role in missing):
                valid = False
            matched = matched and valid
            if (
                candidate in ("R1", "R2")
                or not stable
                or not valid
                or candidate not in actual
                or equal(actual[candidate], expected)
            ):
                continue
            violations.append(
                {
                    **where,
                    "side": candidate,
                    "expected": _display(expected),
                    "observed": _display(actual[candidate]),
                    "location": where["path"] + locate(expected, actual[candidate]),
                    "basis": "observed",
                    "cause": "unknown",
                    "receipts": proofs,
                }
            )
        checks.append(
            {
                **where,
                "matched": matched and credible,
                "raw": raw,
                "projection": {role: _display(v) for role, v in actual.items()},
            }
        )


def _journal(op, case, records, rows, proofs, deltas, profile, controls, checks, gaps, violations):
    """A history depends on its own initial cut and reference effects, never another response."""
    readers = {r["table"]: r["id"] for r in (profile or {}).get("target", {}).get("readers", [])}
    checkpoints = {
        (w["step"], w["at"], w["path"]): (expected, actual, control)
        for w, expected, actual, _, control in rows
        if w["at"] in ("before", "commit")
    }
    for role in ("T", "M"):
        context = {"operation": op["id"], "case": case["id"], "side": role}
        record = records.get(role)
        history = record.get("journal") if isinstance(record, dict) else None
        steps = history.get("steps") if isinstance(history, dict) else None
        if (
            not isinstance(steps, list)
            or not steps
            or steps[0] != []
            or len(steps) > len(case["steps"]) + 1
        ):
            gaps.append({**context, "reason": "journal_unavailable"})
            continue
        if len(steps) < len(case["steps"]) + 1:
            gaps.append({**context, "reason": "incomplete_journal"})
        first = prior = (case["steps"][0]["id"], "before")
        for step, changes in zip(case["steps"][: len(steps) - 1], steps[1:], strict=True):
            where = {
                **context,
                "step": step["id"],
                "at": "commit",
                "rule": "change_history",
                "entity": case["entity"],
                "actor": case["actor"],
                "path": "/changes",
            }
            expected = step.get("changes")
            start = prior
            prior = (step["id"], "commit")
            if expected is None:
                gaps.append({**where, "reason": "change_contract_required"})
                continue
            if type(changes) is not list or not all(
                type(row) is list
                and len(row) in (3, 5)
                and type(row[0]) is int
                and type(row[1]) is str
                and row[2] in ("INSERT", "UPDATE", "DELETE")
                for row in changes
            ):
                gaps.append({**where, "reason": "journal_unavailable"})
                continue
            events = [f"{row[1]}.{row[2]}" for row in changes]
            tables = {event.split(".")[0] for event in expected + events}
            # A read-only step still requires independent evidence of its starting state.
            paths = {"/" + readers.get(table, table) for table in tables or readers}
            valid = bool(paths)
            for path in paths:
                before = checkpoints.get((*start, path))
                after = checkpoints.get((*prior, path))
                origin = checkpoints.get((*first, path))
                if not before or not after or not origin:
                    valid = False
                    break
                base, initial, control = before
                final, committed, end_control = after
                if (
                    not _matches(base, initial, ("R1", "R2", role))
                    or not _matches(final, committed, ("R1", "R2"))
                    or not _matches(origin[0], origin[1], ("R1", "R2", role))
                    or (_empty(origin[0]) and (origin[2], type(origin[0])) not in controls)
                    or (_empty(base) and (control, type(base)) not in controls)
                    or (_empty(final) and (end_control, type(final)) not in controls)
                ):
                    valid = False
                    break
            if not valid:
                gaps.append({**where, "reason": "unverified_change_history"})
                continue
            if events == expected:
                if any(len(row) != 5 or (step["id"], row[1]) not in deltas for row in changes):
                    gaps.append({**where, "reason": "missing_row_history"})
                    continue
                # Match action, old and new values, including logical owner and identity.
                # Sort within an action to avoid inventing a row order for SQL sets.
                expected = [
                    [table, *change] for table in tables for change in deltas[step["id"], table]
                ]
                events = [row[1:] for row in changes]
                expected.sort(key=digest)
                events.sort(key=digest)
            matched = equal(events, expected)
            checks.append(
                {**where, "matched": matched, "raw": {role: events}, "projection": {role: events}}
            )
            if not matched:
                violations.append(
                    {
                        **where,
                        "expected": expected,
                        "observed": events,
                        "basis": "observed",
                        "cause": "unknown",
                        "receipts": proofs,
                        "location": "/changes" + locate(expected, events),
                    }
                )


def roles_for(*, capture=False, combined=False):
    if capture:
        return ("R1", "R2")
    return ("R1", "R2", "T", "M") if combined else ("R1", "R2", "T")


def evaluate(plan, results, *, capture=False, only=None, combined=False, profile=None):
    violations, gaps, checks = [], [], []
    roles = roles_for(capture=capture, combined=combined)
    selected = []
    work = []
    receipts = Counter()
    for op in plan["operations"]:
        if op["id"] not in plan["selected"]:
            continue
        for case in op["cases"]:
            if only and case["id"] != only:
                continue
            if op["id"] not in selected:
                selected.append(op["id"])
            records = results.get(case["id"], {})
            if not isinstance(records, dict):
                records = {}
            for role in roles:
                rec = records.get(role)
                if isinstance(rec, dict):
                    receipts.update(
                        v for v in (rec.get("generation"), rec.get("reset")) if isinstance(v, str)
                    )
            work.append((op, case, records))
    if not only:
        for key in plan["selected"]:
            if key not in selected:
                gaps.append({"operation": key, "reason": "no_cases"})

    # Controls may appear later in the frozen case list. Never infer emptiness
    # solely from a missing pointer, or from a second empty response.
    observations = []
    controls = set()
    for op, case, records in work:
        start = len(gaps)
        rows = list(_collect(op, case, records, roles, receipts, gaps))
        proofs = [
            digest(records[role][key])
            for role in roles
            if isinstance(records.get(role), dict)
            for key in ("generation", "reset")
            if type(records[role].get(key)) is str
        ]
        try:
            deltas = contracts(case, profile)
        except Denied as exc:
            gaps.append({"operation": op["id"], "case": case["id"], "reason": str(exc)})
            deltas = {}
        observations.append((rows, proofs, op, case, records, deltas))
        if (
            case.get("kind") == "control"
            and len(gaps) == start
            and all(
                _matches(expected, actual, roles)
                for where, expected, actual, _, _ in rows
                if where["at"] == "before"
            )
        ):
            for _, expected, actual, _, control in rows:
                if (
                    type(expected) in (list, dict)
                    and expected
                    and _matches(expected, actual, roles)
                ):
                    controls.add((control, type(expected)))
    for rows, proofs, op, case, records, deltas in observations:
        _assess(rows, roles, controls, checks, gaps, violations, proofs)
        if combined and not capture:
            _journal(
                op, case, records, rows, proofs, deltas, profile, controls, checks, gaps, violations
            )
    dependencies = {op["id"]: i for i, op in enumerate(plan["operations"])}
    positions = {
        (case["id"], step["id"]): i for _, case, _ in work for i, step in enumerate(case["steps"])
    }

    def order(fact):
        return (
            dependencies[fact["operation"]],
            positions[fact["case"], fact["step"]],
            BOUNDARIES.index(fact["at"]),
            fact["case"],
            fact["rule"],
            fact["entity"],
        )

    checks.sort(key=order)
    violations.sort(key=order)
    if not checks:
        gaps.append({"reason": "no_checks"})
    return {
        "verdict": "regression" if violations else "inconclusive" if gaps else "pass",
        "first_difference": next(iter(violations), None),
        "violations": violations,
        "checks": checks,
        "coverage": {"complete": not gaps, "gaps": gaps, "selected": selected},
    }


def minimize(case, first_difference, replay):
    """Validate a failure prefix on four fresh replays supplied by the authorized coordinator."""
    if not first_difference or first_difference.get("case") != case["id"]:
        return None
    ids = [step["id"] for step in case["steps"]]
    failing = first_difference.get("step")
    if failing not in ids or failing == ids[-1] or len(set(ids)) != len(ids):
        return None
    end = ids.index(failing) + 1
    prefix = deepcopy(case)
    prefix["steps"] = prefix["steps"][:end]
    prefix["rules"] = [rule for rule in prefix["rules"] if rule["step"] in ids[:end]]
    if not any(
        rule["step"] == failing
        and rule["id"] == first_difference.get("rule")
        and rule["at"] == first_difference.get("at")
        for rule in prefix["rules"]
    ):
        return None

    def signature(finding):
        return {k: v for k, v in finding.items() if k != "receipts"}

    seen = set(first_difference.get("receipts", []))
    if len(seen) != 6:
        return None
    replays = []
    for trial in (case, case, prefix, prefix):
        report = replay(deepcopy(trial))
        if (
            not report
            or report.get("verdict") != "regression"
            or report.get("coverage", {}).get("complete") is not True
            or not report.get("first_difference")
            or not equal(signature(first_difference), signature(report["first_difference"]))
        ):
            return None
        receipts = set(report["first_difference"].get("receipts", []))
        if len(receipts) != 6 or not seen.isdisjoint(receipts):
            return None
        seen.update(receipts)
        try:
            replays.append(digest(report))
        except INVALID:
            return None
    return {
        "case": prefix,
        "retained_steps": ids[:end],
        "dropped_steps": ids[end:],
        "original_replays": 2,
        "reduced_replays": 2,
        "replay_digests": replays,
    }
