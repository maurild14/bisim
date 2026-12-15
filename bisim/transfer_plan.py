"""Closed, synthetic author language for the two library storage profiles."""

import difflib
import hashlib
from pathlib import Path

from . import application_runtime as app
from . import transfer_offline as offline
from .rehearsal import canonical, fingerprint
from .source import ConfigurationError

TARGETS = ("sqlite", "postgres")
MODES = ("combined", "data")
INTERRUPTS = ("none", "before", "after")
RECOVERY = ("reverse", "forward", "unavailable", "gap")
SAMPLES = ("correct", "swap", "branch", "repeat", "dependency")


def require(condition):
    if not condition:
        raise ConfigurationError("Transfer unavailable. Check the reviewed plan and receipt.")


def engine():
    root = Path(__file__).parent
    files = [
        "transfer",
        "transfer_plan",
        "transfer_offline",
        "transfer_verify",
        "application_runtime",
        "rehearsal",
        "transfer_postgres",
        "sandbox",
    ]
    return fingerprint(
        [hashlib.sha256((root / (name + ".py")).read_bytes()).hexdigest() for name in files]
    )


def build(
    target="sqlite",
    mode="combined",
    interrupt="after",
    recovery="reverse",
    pause_ms=60000,
    recovery_ms=60000,
):
    require(
        target in TARGETS and mode in MODES and interrupt in INTERRUPTS and recovery in RECOVERY
    )
    require(all(type(n) is int and 1 <= n <= 300000 for n in (pause_ms, recovery_ms)))
    inventory = {
        "branches": "preserve",
        "loans": "rewrite",
        "history": "preserve",
        "loans.borrower index": "rewrite",
        "branch and copy keys": "preserve",
        "loan and history foreign keys": "preserve",
        "release count constraint": "preserve",
        "loan identity and sequence": "rewrite",
        "history identity and sequence": "preserve",
        "library.return and availability": "rewrite" if mode == "combined" else "preserve",
        "branch totals job": "preserve",
    }
    plan = {
        "schema": "transfer-plan/v2",
        "source": "sqlite",
        "target": target,
        "mode": mode,
        "interrupt": interrupt,
        "recovery": recovery,
        "pause_ms": pause_ms,
        "recovery_ms": recovery_ms,
        "loss": 0,
        "operator": "local_reviewer",
        "fixture": "library/v1",
        "inventory": [{"object": k, "disposition": v} for k, v in inventory.items()],
        "absent": [
            "collections",
            "procedures",
            "views",
            "triggers",
            "custom grants",
            "large objects",
            "external integrations",
        ],
        "exclusions": ["production writes", "online replication", "external consumers"]
        + (["application behavior"] if mode == "data" else []),
        "key": ["branch", "local"],
        "conversion": "Preserve all business fields exactly. Generate physical loan IDs.",
        "engine": engine(),
        "max_attempts": 3,
        "seconds": 900,
    }
    return {**plan, "base": fingerprint(plan)}


def recipe(plan, kind="correct"):
    require(kind in SAMPLES)
    require(plan["mode"] == "combined" or kind in ("swap", "correct"))
    return {
        "schema": "transfer-bundle/v2",
        "base": plan["base"],
        "ddl": offline.ddl(plan["target"]),
        "transform": "library/v1",
        "branch": "swap" if kind == "swap" else "preserve",
        "backfill": ["branches", "loans", "history"],
        "validation": {"branch": "north", "local": 17, "borrower": "S-08"},
        "recovery": plan["recovery"],
        "application": app.recipe("correct" if kind == "swap" else kind)
        if plan["mode"] == "combined"
        else {},
    }


def validate(plan, proposal):
    # Only reconstruct the reviewed grammar. No submitted DDL reaches a driver.
    require(type(proposal) is dict and proposal.get("branch") in ("swap", "preserve"))
    expected = recipe(plan, "swap" if proposal["branch"] == "swap" else "correct")
    if plan["mode"] == "combined":
        tree = proposal.get("application")
        app.validate(tree)
        require(set(tree) == set(app.FILES))
        expected["application"] = tree
    require(canonical(expected) == canonical(proposal))
    return expected


def context(plan, feedback=None):
    return {
        "schema": "transfer-context/v2",
        "rules": [
            plan["conversion"],
            "Preserve the borrower for each (branch, local).",
            "Use the exact DDL and load parents before children. No deletes.",
        ],
        "branch_choices": ["preserve", "swap"],
        "application_contract": {**app.CONTRACT, "schema": offline.ddl(plan["target"])[1]}
        if plan["mode"] == "combined"
        else None,
        "template": recipe(plan),
        "feedback": feedback,
    }


def patch(bundle):
    lines = []
    for name, body in sorted(bundle["application"].items()):
        lines.extend([f"diff --git a/{name} b/{name}\n", "new file mode 100644\n"])
        lines.extend(difflib.unified_diff([], body.splitlines(True), "/dev/null", "b/" + name))
    return "".join(lines)
