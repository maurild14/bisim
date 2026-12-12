"""Compare usual tests with manual Bisim handoff on the synthetic checkout."""

import argparse
import hashlib
import json
import re
import secrets
import subprocess
from concurrent.futures import TimeoutError
from contextlib import ExitStack
from pathlib import Path

from bisim.disclosure import check_payload
from bisim.project import DEFAULT_STORE
from bisim.repair_patch import propose
from bisim.sandbox import Sandbox
from bisim.source import ConfigurationError, snapshot
from scripts.measure import APP, PAGES, ROOT, service, trial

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


TASKS = {LOST: "lib/checkout.js", DUPLICATE: "lib/orders.js"}
PROVIDERS = ("codex", "claude")
CONDITIONS = ("usual", "bisim")
LIMITS = {"attempts": 3, "seconds": 900}
BLANK = {
    "final": None,
    "accepted": None,
    "attempts": None,
    "elapsed_s": None,
    "human_s": None,
    "cost_cents": None,
}


def schedule(models):
    if set(models) != set(PROVIDERS) or not all(
        re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", model) for model in models.values()
    ):
        raise ValueError("Specify both model versions.")
    rows = []
    for index, provider in enumerate(PROVIDERS):
        for number, (base, file) in enumerate(TASKS.items()):
            for repeat in range(1, 4):
                reverse = (repeat - 1 + index + number) % 2
                for condition in reversed(CONDITIONS) if reverse else CONDITIONS:
                    rows.append(
                        {
                            "provider": provider,
                            "model": models[provider],
                            "base": base,
                            "file": file,
                            "repeat": repeat,
                            "condition": condition,
                        }
                    )
    return rows


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def save(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")


def load(path):
    if path.is_symlink() or path.stat().st_size > 1024 * 1024:
        raise ValueError("Unexpected file.")
    return json.loads(path.read_bytes())


def plan(directory, models, human_study=False):
    rows = schedule(models)
    directory.mkdir(mode=0o700)
    save(
        directory / "plan.json",
        {
            "models": models,
            "limits": LIMITS,
            "reference": PAGES,
            "held_out": HELD_OUT,
            "human_study": human_study,
            "assignments": fingerprint([rows, human_study]),
        },
    )
    save(directory / "trials.json", [{**row, **BLANK} for row in rows])
    return {"trials": len(rows), "human_study": human_study}


def validate(row, expected):
    if set(row) != set(expected) | set(BLANK) or any(row[k] != v for k, v in expected.items()):
        raise ValueError("Changed study assignment.")
    for k in ("attempts", "elapsed_s", "human_s", "cost_cents"):
        if k == "cost_cents" and row[k] is None:
            continue
        if type(row[k]) is not int or not 0 <= row[k] < 2**53:
            raise ValueError("Missing or invalid usage.")
    if (
        not row["attempts"]
        or not row["elapsed_s"]
        or row["human_s"] > row["elapsed_s"]
        or type(row["accepted"]) is not bool
        or not re.fullmatch("[a-f0-9]{40}", row["final"])
    ):
        raise ValueError("Invalid outcome.")
    if row["final"] != row["base"]:
        base = snapshot(ROOT, row["base"], DEFAULT_STORE)
        final = snapshot(ROOT, row["final"], DEFAULT_STORE)
        content = final.files()[row["file"]].decode("utf-8")
        if propose(base, row["file"], content).candidate.digest != final.digest:
            raise ValueError("Unexpected store changes.")


def blind(directory):
    """Prepare evidence only after collecting every trial and sealing the operator decisions."""
    study = load(directory / "plan.json")
    trials = load(directory / "trials.json")
    if (directory / "key.json").exists() or (directory / "review.json").exists():
        raise ValueError("Review already issued.")
    rows = schedule(study["models"])
    if (
        study["assignments"] != fingerprint([rows, study["human_study"]])
        or study["limits"] != LIMITS
        or study["reference"] != PAGES
        or study["held_out"] != HELD_OUT
    ):
        raise ValueError("Changed study plan.")
    for row, expected in zip(trials, rows, strict=True):
        validate(row, expected)
    key, cases = {}, {}
    observations = replay(row["final"] for row in trials)
    for n, (evidence, check) in zip(range(len(rows)), observations, strict=True):
        token = secrets.token_hex(16)
        cases[token] = {"evidence": evidence, "valid": None}
        key[token] = {"index": n, "check": check, "digest": fingerprint(evidence)}
    save(directory / "key.json", {"records": fingerprint([study, trials]), "cases": key})
    # Random tokens sorted lexically remove the execution order.
    save(directory / "review.json", {"independent_and_blind": False, "cases": cases})
    return {"review_cases": len(cases)}


def summarize(rows):
    fixes = sum(row["valid"] for row in rows)
    cost = (
        None if any(r["cost_cents"] is None for r in rows) else sum(r["cost_cents"] for r in rows)
    )
    return {
        "sample": len(rows),
        "fixes": fixes,
        "failures": len(rows) - fixes,
        "false_accepts": sum(row["accepted"] and not row["valid"] for row in rows),
        "critical_regressions": sum(row["critical"] for row in rows),
        "incomplete": sum(not row["complete"] for row in rows),
        "human_minutes": sum(row["human_s"] for row in rows) / 60,
        "cost_cents": cost,
        "cents_per_valid_fix": cost / fixes if fixes and cost is not None else None,
        "over_budget": sum(
            row["attempts"] > LIMITS["attempts"] or row["elapsed_s"] > LIMITS["seconds"]
            for row in rows
        ),
    }


def score(directory):
    study = load(directory / "plan.json")
    trials = load(directory / "trials.json")
    key = load(directory / "key.json")
    review = load(directory / "review.json")
    cases = key["cases"]
    if (
        key["records"] != fingerprint([study, trials])
        or cases.keys() != review["cases"].keys()
        or sorted(c["index"] for c in cases.values()) != list(range(len(schedule(study["models"]))))
    ):
        raise ValueError("Changed records or missing reviews.")
    for token, item in cases.items():
        judgment = review["cases"][token]
        if (
            fingerprint(judgment["evidence"]) != item["digest"]
            or type(judgment["valid"]) is not bool
        ):
            raise ValueError("Incomplete judgment or changed evidence.")
        check = item["check"]
        trials[item["index"]].update(
            check, valid=judgment["valid"] and check["passed"] and check["complete"]
        )
    eligible = study["human_study"] is True and review["independent_and_blind"] is True
    report = {
        "human_study": study["human_study"] is True,
        "independent_and_blind": review["independent_and_blind"] is True,
    }
    for provider in PROVIDERS:
        groups = {
            condition: summarize(
                [r for r in trials if r["provider"] == provider and r["condition"] == condition]
            )
            for condition in CONDITIONS
        }
        usual, bisim = groups["usual"], groups["bisim"]
        better = (
            bisim["fixes"] > 0
            and bisim["human_minutes"] < usual["human_minutes"]
            and bisim["critical_regressions"] <= usual["critical_regressions"]
            and not any(g["over_budget"] or g["incomplete"] for g in groups.values())
        )
        report[provider] = {**groups, "threshold_met": better if eligible else None}
    report["threshold_met"] = (
        all(report[p]["threshold_met"] for p in PROVIDERS) if eligible else None
    )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("smoke", help="Replay three historical controls with Docker.")
    for action in ("plan", "blind", "score"):
        command = commands.add_parser(action)
        command.add_argument(
            "directory", type=Path, help="Private directory outside the repository."
        )
        if action == "plan":
            for provider in PROVIDERS:
                command.add_argument("--" + provider, required=True, metavar="MODEL")
            command.add_argument("--human-study", action="store_true", help="Real trials only.")
    args = parser.parse_args()
    if args.action == "smoke":
        return smoke()
    directory = args.directory.resolve()
    if directory.is_relative_to(ROOT):
        parser.error("Use private storage outside the repository.")
    if args.action == "plan":
        return plan(directory, {"codex": args.codex, "claude": args.claude}, args.human_study)
    return blind(directory) if args.action == "blind" else score(directory)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), sort_keys=True))
    except (
        OSError,
        ValueError,
        RuntimeError,
        KeyError,
        TypeError,
        AttributeError,
        TimeoutError,
        ConfigurationError,
        subprocess.SubprocessError,
    ):
        raise SystemExit(
            "Evaluation interrupted. Check the private records, trusted image and local engine."
        ) from None
