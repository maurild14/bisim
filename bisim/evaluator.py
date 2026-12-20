"""Pure v2 rules. No I/O, checkout vocabulary or runtime assumptions."""

import re

TYPES = ("integer", "boolean", "string", "decimal", "bigint", "cardinality")


def _closed(value, keys):
    if type(value) is not dict or set(value) != set(keys):
        raise ValueError("invalid_record")


def _identifier(value):
    if type(value) is not str or not re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", value):
        raise ValueError("invalid_identifier")


def _typed(kind, value):
    if kind in ("integer", "cardinality"):
        valid = type(value) is int and abs(value) < 2**53
        if valid and kind == "cardinality":
            valid = value >= 0
    elif kind == "boolean":
        valid = type(value) is bool
    elif kind in ("string", "decimal", "bigint"):
        valid = type(value) is str and len(value) <= 256
        if valid:
            value.encode("utf-8")
            if kind != "string":
                suffix = r"\.[0-9]+" if kind == "decimal" else ""
                valid = re.fullmatch(r"-?(0|[1-9][0-9]*)" + suffix, value)
    else:
        valid = False
    if not valid:
        raise ValueError("invalid_value")


def rules(operation: dict) -> dict:
    _closed(operation, ("schema", "id", "required"))
    _identifier(operation["id"])
    items = operation["required"]
    if (
        operation["schema"] != "operation/v2"
        or type(items) is not list
        or not 1 <= len(items) <= 64
    ):
        raise ValueError("invalid_operation")
    result = {}
    for item in items:
        _closed(item, ("rule", "type", "expected"))
        key = item["rule"]
        _identifier(key)
        _typed(item["type"], item["expected"])
        if key in result:
            raise ValueError("duplicate_rule")
        result[key] = item
    return result


def _observe(record, side, required):
    _closed(record, ("schema", "side", "facts"))
    facts = record["facts"]
    if (
        record["schema"] != "evidence/v2"
        or record["side"] != side
        or type(facts) is not list
        or len(facts) > 64
    ):
        raise ValueError("invalid_evidence")
    values = {}
    for fact in facts:
        _closed(fact, ("rule", "type", "value"))
        key = fact["rule"]
        _identifier(key)
        if key in values or key not in required or fact["type"] != required[key]["type"]:
            raise ValueError("unexpected_evidence")
        _typed(fact["type"], fact["value"])
        values[key] = fact["value"]
    return values


def evaluate(operation: dict, reference: dict, repeat: dict, target: dict) -> dict:
    """Only independently stable rules can establish a discrepancy."""
    required = rules(operation)
    evidence = {"reference": reference, "repeat": repeat, "target": target}
    left, again, right = (_observe(record, side, required) for side, record in evidence.items())
    gaps, violations = [], []
    for key, rule in required.items():
        expected = rule["expected"]
        for side, observed in zip(evidence, (left, again, right)):
            if key not in observed:
                gaps.append({"side": side, "rule": key, "reason": "missing"})
        if key not in left or key not in again:
            continue
        if left[key] != again[key] or left[key] != expected:
            reason = "unstable" if left[key] != again[key] else "unexpected_reference"
            gaps.append({"side": "reference", "rule": key, "reason": reason})
        elif key in right and right[key] != expected:
            violations.append({"rule": key, "expected": expected, "observed": right[key]})
    verdict = "regression" if violations else "inconclusive" if gaps else "pass"
    return {
        "schema": "decision/v2",
        "operation": operation["id"],
        "verdict": verdict,
        "first_difference": violations[0] if violations else None,
        "violations": violations,
        "coverage": {"complete": not gaps, "gaps": gaps},
    }
