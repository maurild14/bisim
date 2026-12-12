"""Evaluate checkout evidence independently of browsers, stores and run state.

Each observation has review and confirmation totals in integer USD cents, a
list of orders (amount in cents, currency, sku, quantity), an optional final
PNG SHA-256 and an optional issue code. None marks unavailable observations.
An empty list is a successful read of zero orders. Only the coordinator can
establish provenance, clean resets and independence of the three observations.
"""

import re
from copy import deepcopy

_TOTALS = {"wholesale": 9000, "retail": 10000}
_ISSUES = {
    "ambiguous",
    "unavailable",
    "missing_reader",
    "invalid_evidence",
    "timeout",
    "cancelled",
}
_MANDATORY = ("review", "confirmation", "orders")
_CURRENCY = "USD"
_SKU = "SKU-01"
_TRACE_STEPS = ("select_customer", "review_initial", "back", "review", "save", "confirm")


def _integer(value: object) -> int | None:
    # Preserve only integers representable exactly by both Python and JS clients.
    return value if type(value) is int and abs(value) < 2**53 else None


def valid_trace(trace: object) -> bool:
    """Permit a bounded prefix of the synthetic checkout with no free-text fields."""
    if type(trace) is not list or len(trace) > len(_TRACE_STEPS):
        return False
    previous = 0
    for step, record in zip(_TRACE_STEPS, trace):
        if type(record) is not dict or set(record) != {"step", "elapsed_ms", "total", "network"}:
            return False
        elapsed = _integer(record["elapsed_ms"])
        total = _integer(record["total"])
        if record["step"] != step or elapsed is None or not previous <= elapsed <= 125000:
            return False
        if total is None or not 0 <= total <= 999999999:
            return False
        previous = elapsed
        request = record["network"]
        if request is None:
            continue
        if (
            step != "save"
            or type(request) is not dict
            or set(request) != {"method", "operation", "status"}
        ):
            return False
        if request["method"] != "POST" or request["operation"] != "create_order":
            return False
        status = _integer(request["status"])
        if status is None or not 100 <= status <= 599:
            return False
    return True


def _identifier(value: object, expected: str) -> str | bool | None:
    """Keep an approved identifier or False for a confirmed mismatch."""
    if type(value) is not str or not value.strip():
        return None
    if expected == _CURRENCY and not re.fullmatch("[A-Z]{3}", value):
        return None
    return expected if value == expected else False


def _order(row: dict) -> dict:
    return {
        "amount": _integer(row.get("amount")),
        "currency": _identifier(row.get("currency"), _CURRENCY),
        "sku": _identifier(row.get("sku"), _SKU),
        "quantity": _integer(row.get("quantity")),
    }


def _observe(raw: dict | None) -> tuple[dict | None, list[str]]:
    if raw is None:
        return None, ["not_run"]
    if type(raw) is not dict:
        raw = {}
    issue = raw.get("issue")
    if issue is not None and (type(issue) is not str or issue not in _ISSUES):
        issue = "invalid_evidence"
    sha = raw.get("screenshot")
    rows = raw.get("orders")
    orders = None
    if type(rows) is list and all(type(row) is dict for row in rows):
        orders = [_order(row) for row in rows]
    evidence = {
        "review": _integer(raw.get("review")),
        "confirmation": _integer(raw.get("confirmation")),
        "orders": orders,
        "screenshot": sha if type(sha) is str and re.fullmatch("[a-f0-9]{64}", sha) else None,
        "issue": issue,
    }
    if "trace" in raw:
        trace = raw["trace"]
        if (
            not valid_trace(trace)
            or (len(trace) < len(_TRACE_STEPS) and issue is None)
            or any(
                record["total"] != evidence["confirmation" if i == 5 else "review"]
                for i, record in enumerate(trace)
                if i >= 3
            )
        ):
            evidence["issue"] = issue = "invalid_evidence"
        else:
            evidence["trace"] = deepcopy(trace)
    gaps = [issue] if issue else []
    gaps.extend(field for field in _MANDATORY if evidence[field] is None)
    if orders:
        for field in orders[0]:
            if any(order[field] is None for order in orders):
                gaps.append("orders." + field)
    return evidence, gaps


def _difference(cents: int, evidence: dict) -> dict | None:
    """Report only the earliest confirmed violation in checkpoint order."""

    def mismatch(field, expected, actual):
        return {
            "step": "Review" if field == "review" else "Save",
            "field": field,
            "expected": expected,
            "actual": actual,
        }

    for field in ("review", "confirmation"):
        if evidence[field] is not None and evidence[field] != cents:
            return mismatch(field, cents, evidence[field])
    orders = evidence["orders"]
    if orders is None:
        return None
    if len(orders) != 1:
        return mismatch("count", 1, len(orders))
    contract = {"amount": cents, "currency": _CURRENCY, "sku": _SKU, "quantity": 1}
    for field, expected in contract.items():
        actual = orders[0][field]
        if actual is not None and actual != expected:
            return mismatch(field, expected, actual)
    return None


def _reference_issue(cents: int, evidence: dict, gaps: dict) -> str | None:
    first, second = evidence["reference"], evidence["repeat"]
    for side in ("reference", "repeat"):
        if gaps[side]:
            observed = evidence[side]
            return (observed and observed["issue"]) or "incomplete_evidence"
    if any(first[field] != second[field] for field in _MANDATORY):
        gaps["repeat"].append("reference_unstable")
        return "reference_unstable"
    if _difference(cents, first):
        gaps["reference"].append("reference_invalid")
        gaps["repeat"].append("reference_invalid")
        return "reference_invalid"
    return None


def check_reference(flow: str, reference: dict, repeat: dict) -> dict | None:
    """Return None only when both observations qualify for candidate replay."""
    result = compare(flow, reference, repeat, None)
    gaps = result["coverage"]["gaps"]
    return result if gaps["reference"] or gaps["repeat"] else None


def compare(flow: str, reference: dict, repeat: dict, candidate: dict | None) -> dict:
    """Judge wholesale or retail against two clean references and the candidate.

    Return a JSON-safe report with per-side gaps and sanitized evidence.
    Reference problems block the comparison. Confirmed candidate violations
    take precedence over missing candidate evidence. Visual fingerprints
    are diagnostic only. A missing fingerprint leaves their match unknown.
    """
    if type(flow) is not str or flow not in _TOTALS:
        raise ValueError("Unknown checkout flow")
    cents = _TOTALS[flow]
    evidence, gaps = {}, {}
    for side, raw in (("reference", reference), ("repeat", repeat), ("candidate", candidate)):
        evidence[side], gaps[side] = _observe(raw)

    verdict = "inconclusive"
    difference = None
    reason = _reference_issue(cents, evidence, gaps)
    if reason is None:
        observed = evidence["candidate"]
        if observed is None:
            reason = "not_run"
        elif difference := _difference(cents, observed):
            verdict, reason = "regression", difference["field"] + "_mismatch"
        elif gaps["candidate"]:
            reason = observed["issue"] or "incomplete_evidence"
        else:
            verdict, reason = "pass", "matched"

    hashes = [side and side["screenshot"] for side in evidence.values()]
    return {
        "flow": flow,
        "verdict": verdict,
        "reason": reason,
        "first_difference": difference,
        "coverage": {"complete": not any(gaps.values()), "gaps": gaps},
        "evidence": evidence,
        "screenshots_match": None if None in hashes else len(set(hashes)) == 1,
    }
