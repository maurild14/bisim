"""Coordinate ordered, fresh observations and publish one durable decision."""

import secrets
import time
from collections.abc import Callable
from typing import Protocol

from .comparison import check_reference, compare
from .registry import Registry
from .sandbox import Cancelled, Sandbox
from .source import ConfigurationError, Snapshot

FLOWS = ("wholesale", "retail")


class Runner(Protocol):
    def observe(self, source: Snapshot, flow: str, *, reader: bool) -> dict: ...


def _summary(cases: list[dict], plan: dict, interruption: str | None = None) -> dict:
    complete = (
        not interruption
        and len(cases) == len(plan["flows"])
        and all(case["coverage"]["complete"] for case in cases)
    )
    difference = next(
        (case["first_difference"] for case in cases if case["first_difference"]), None
    )
    verdict = "regression" if difference else "pass" if complete else "inconclusive"
    if plan["mode"] == "capture" and complete:
        verdict = None
    reason = next((case["reason"] for case in cases if case["verdict"] == verdict), "incomplete")
    return {
        "verdict": verdict,
        "reason": interruption or reason,
        "first_difference": difference,
        "coverage": {
            "complete": complete,
            "omitted": [f for f in FLOWS if f not in plan["flows"]],
            "unfinished": plan["flows"][len(cases) :],
        },
        "cases": cases,
    }


def execute(
    registry: Registry,
    run_id: str,
    stores: dict[str, Snapshot],
    runner: Runner,
    progress: Callable[[str], None] | None = None,
    *,
    cancelled: Callable[[], bool] | None = None,
) -> dict:
    """Claim one FIFO slot, release it with a terminal record, and never resume writes."""
    cases = []
    lease = secrets.token_hex(16)
    plan = registry.get(run_id)["plan"]

    def observe(side: str, flow: str, label: str) -> dict:
        if registry.cancelled(run_id) or (cancelled and cancelled()):
            raise Cancelled
        stage = f"{flow}.{label}"
        registry.progress(run_id, stage)
        if progress:
            progress(stage)
        return runner.observe(stores[side], flow, reader=bool(plan[side]["reader"]))

    def collect():
        for flow in plan["flows"]:
            first = observe("reference", flow, "reference")
            second = observe("reference", flow, "repeat")
            problem = check_reference(flow, first, second)
            if plan["mode"] == "capture":
                case = problem or compare(flow, first, second, None)
                del case["evidence"]["candidate"], case["coverage"]["gaps"]["candidate"]
                if not problem:
                    case["coverage"]["complete"] = True
                    case.update(verdict=None, reason="pending_review")
            elif problem:
                case = problem
            else:
                candidate = observe("candidate", flow, "candidate")
                case = compare(flow, first, second, candidate)
            cases.append(case)
            checkpoint = _summary(cases, plan, "in_progress")
            if not checkpoint["first_difference"]:
                checkpoint["verdict"] = None
            registry.progress(run_id, "evaluating", checkpoint=checkpoint)

    try:
        while not registry.claim(run_id, lease=lease):
            if cancelled and cancelled():
                return registry.cancel(run_id, actor="viewer")
            row = registry.get(run_id)
            if row["state"] != "queued":
                return row
            time.sleep(0.25)
        with registry.heartbeat(lease):
            if isinstance(runner, Sandbox):
                runner.lease = lease
                recover(registry, runner)
            collect()
        result = _summary(cases, plan)
        code = {None: 0, "pass": 0, "regression": 1, "inconclusive": 2}[result["verdict"]]
    except (Cancelled, KeyboardInterrupt):
        result, code = _summary(cases, plan, "cancelled"), 5
    except ConfigurationError:
        result, code = _summary(cases, plan, "isolation_unavailable"), 3
    except Exception:  # noqa: BLE001 - persist the failure without leaking raw exception text
        # Commit interruption before the client exits. Never serialize exceptions.
        result, code = _summary(cases, plan, "internal_error"), 4
    return registry.finish(run_id, result, code, lease=lease)


def recover(registry: Registry, runner: Sandbox | None = None) -> None:
    """Remove orphaned sandboxes before observing a fresh checkout."""
    for token in registry.abandoned():
        runner = runner or Sandbox()
        runner.reclaim(token)
        registry.released(token)
