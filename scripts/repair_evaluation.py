"""Compare usual tests with manual Bisim handoff on the synthetic checkout."""

import argparse
import json
import subprocess
from concurrent.futures import TimeoutError
from contextlib import ExitStack

from bisim.disclosure import check_payload
from bisim.sandbox import Sandbox
from bisim.source import ConfigurationError
from scripts.measure import APP, PAGES, service, trial

LOST = "1c9ef4974a7130da15570a503ce5e9c1de97f43a"
DUPLICATE = "bf8275676adadb74ab8e3171a45a2bb5eed37a9b"
HELD_OUT = {"wholesale": "correct", "retail": "reselect"}


def observe(reference, candidate):
    """Keep normalized business evidence only. Hide verdicts from reviewers."""
    evidence = {}
    passed = complete = True
    critical = False
    for tier, path in HELD_OUT.items():
        case = trial(reference, candidate, tier, path)
        observed = case["evidence"]["candidate"] or {}
        orders = observed.get("orders")
        if orders is not None:
            amount = 9000 if tier == "wholesale" else 10000
            critical |= len(orders) != 1 or orders[0]["amount"] not in (None, amount)
        passed &= case["verdict"] == "pass"
        complete &= case["coverage"]["complete"]
        evidence[tier] = {
            "complete": case["coverage"]["complete"],
            "review": observed.get("review"),
            "confirmation": observed.get("confirmation"),
            "orders": orders,
        }
        check_payload(evidence[tier])
    return evidence, {"passed": passed, "complete": complete, "critical": critical}


def replay(revisions):
    """Separate candidate services and fresh databases for each final submission."""
    engine = Sandbox()
    engine.diagnose()
    with ExitStack() as stack:
        reference = service(stack, engine, PAGES)
        for revision in revisions:
            with ExitStack() as attempt:
                yield observe(reference, service(attempt, engine, revision))


def smoke():
    """No client or human trials. Check both historical faults and the genuine fix."""
    faults = {"discount": LOST, "duplicate": DUPLICATE, "fixed": APP}
    return {
        "threshold_met": None,
        "historical_controls": dict(zip(faults, replay(faults.values()), strict=True)),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["smoke"])
    args = parser.parse_args()
    try:
        print(json.dumps(smoke(), sort_keys=True))
    except (
        OSError,
        ValueError,
        RuntimeError,
        TimeoutError,
        ConfigurationError,
        subprocess.SubprocessError,
    ):
        raise SystemExit(
            "Evaluation interrupted. Check the trusted image and local engine."
        ) from None
