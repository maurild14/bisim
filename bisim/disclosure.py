"""A fail-closed boundary shared by local exports, the viewer and MCP.

Only the pilot vocabulary is public. Never pass through a new key, arbitrary
text, a local folder, or suspect reader data just because SQLite accepted it.
"""

import math
import re

from .comparison import valid_trace
from .project import CONTRACT, FLASK_STORE, STEPS
from .source import ConfigurationError, Snapshot

BLOCKED = "Evidence withheld. Check the privacy filter and repeat with clean data."
_FIELDS = frozenset(
    [
        "id",
        "run_id",
        "repair",
        "migration",
        "state",
        "stage",
        "parent_id",
        "created_at",
        "updated_at",
        "started_at",
        "finished_at",
        "exit_code",
        "cancel_requested",
        "result",
        "events",
        "sequence",
        "flows",
        "cases",
        "flow",
        "verdict",
        "reason",
        "coverage",
        "complete",
        "gaps",
        "omitted",
        "unfinished",
        "first_difference",
        "first_difference_flow",
        "evidence",
        "reference",
        "repeat",
        "candidate",
        "screenshots_match",
        "step",
        "field",
        "expected",
        "actual",
        "review",
        "confirmation",
        "orders",
        "amount",
        "currency",
        "sku",
        "quantity",
        "screenshot",
        "issue",
        "trace",
        "preceding_steps",
        "unit",
        "observations",
        "order_count",
        "stored_amount",
        "evidence_refs",
        "runs",
    ]
)
_WORDS = frozenset(
    [
        "wholesale",
        "retail",
        "queued",
        "running",
        "finished",
        "cancelled",
        "purged",
        "expired",
        "error",
        "interrupted",
        "in_progress",
        "cancelling",
        "evaluating",
        "wholesale.reference",
        "wholesale.repeat",
        "wholesale.candidate",
        "retail.reference",
        "retail.repeat",
        "retail.candidate",
        "pass",
        "regression",
        "inconclusive",
        "matched",
        "incomplete",
        "not_run",
        "pending_review",
        "missing_reader",
        "invalid_reference",
        "reference_unstable",
        "reference_invalid",
        "incomplete_evidence",
        "ambiguous",
        "unavailable",
        "timeout",
        "setup_changed",
        "launch_failed",
        "isolation_unavailable",
        "internal_error",
        "review_mismatch",
        "confirmation_mismatch",
        "count_mismatch",
        "amount_mismatch",
        "currency_mismatch",
        "sku_mismatch",
        "quantity_mismatch",
        "Review",
        "Save",
        "review",
        "confirmation",
        "amount",
        "count",
        "currency",
        "sku",
        "quantity",
        "USD",
        "SKU-01",
        "orders",
        "orders.amount",
        "orders.currency",
        "orders.sku",
        "orders.quantity",
        "select_customer",
        "back",
        "save",
        "confirm",
    ]
) | {"USD cents for money"}
_VERSION = re.compile(r"v?[0-9]+(?:[.][0-9]+){2,3}")


def _require(ok):
    if not ok:
        raise ConfigurationError(BLOCKED)


def check_payload(value, key=""):
    """Validate only the selected projection. Raw orders never go to an agent."""
    if key == "trace":
        _require(valid_trace(value))
    elif isinstance(value, dict):
        _require(value.keys() <= _FIELDS)
        for field, child in value.items():
            check_payload(child, field)
    elif isinstance(value, list):
        _require(len(value) <= 512)
        for item in value:
            check_payload(item, key)
    elif isinstance(value, str):
        if key in ("run_id", "id", "parent_id"):
            _require(re.fullmatch("[a-f0-9]{32}", value))
        elif key == "screenshot":
            _require(re.fullmatch("[a-f0-9]{64}", value))
        elif key == "evidence_refs":
            _require(re.fullmatch("cases/(wholesale|retail)/(reference|repeat|candidate)", value))
        else:
            _require(value in _WORDS)
    elif type(value) in (float, int):
        _require(abs(value) < 2**53 and math.isfinite(value))
    else:
        _require(value is None or type(value) is bool)


def _matches(pattern, value):
    _require(isinstance(value, str) and re.fullmatch(pattern, value))


def _plan(plan):
    _require(
        plan.keys()
        <= {
            "engine",
            "mode",
            "contract",
            "reference",
            "candidate",
            "runtime",
            "flows",
            "steps",
            "folder",
            "candidate_folder",
        }
    )
    _require(
        plan["mode"] in ("compare", "capture", "repair", "migration")
        and plan["contract"] == CONTRACT
        and plan["steps"] == STEPS
    )
    _matches(_VERSION, plan["engine"])
    _require(plan["flows"] and all(f in ("wholesale", "retail") for f in plan["flows"]))
    runtime = plan["runtime"]
    base = {"image", "node", "chromium", "network", "privileged", "reader"}
    _require(set(runtime) in (base, base | {"python", "flask"}))
    if "python" in runtime:
        for field in ("python", "flask"):
            _matches(_VERSION, runtime[field])
    if "candidate_folder" in plan:
        _require(plan["candidate_folder"] == FLASK_STORE and plan["candidate"]["router"] == "flask")
    _require(
        runtime["network"] == "loopback"
        and runtime["privileged"] is False
        and runtime["reader"] == "sqlite"
    )
    _matches("sha256:[0-9a-f]{64}", runtime["image"])
    for field in ("node", "chromium"):
        _matches(_VERSION, runtime[field])
    for side in ("reference", "candidate"):
        if side == "candidate" and plan["mode"] == "capture":
            _require(side not in plan)
            continue
        source = plan[side]
        _matches(r"(?:[a-f0-9]{40}|(?:worktree:)?[a-f0-9]{64})", source["revision"])
        _matches("[a-f0-9]{64}", source["sha256"])
        _require(source["router"] in ("app", "pages", "flask"))
        if source["router"] == "flask":
            _require("flask" in runtime)
        template = Snapshot(source["revision"], source["router"], source["sha256"], b"")
        _require(source == template.descriptor(source["reader"] is not None))
    return {k: v for k, v in plan.items() if k not in ("folder", "candidate_folder")}


def public_summary(row: dict) -> dict:
    """Only release bounded queue metadata, even for historical records."""
    summary = {k: row[k] for k in ("id", "state", "stage", "created_at", "exit_code")}
    if row["plan"].get("mode") in ("repair", "migration"):
        summary[row["plan"]["mode"]] = True
    check_payload(summary)
    return summary


def public_report(row: dict) -> dict:
    try:
        report = {k: v for k, v in row.items() if k != "plan"}
        check_payload(report)
        report["plan"] = _plan(row["plan"])
        if report["plan"]["mode"] == "repair":
            report["repair"] = True
        return report
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
        raise ConfigurationError(BLOCKED) from None
