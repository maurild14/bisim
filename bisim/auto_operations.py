"""Provider-free v3 comparisons under a single automatic job authorization."""

from __future__ import annotations

import os
import re

from . import repo_auto, repo_evaluate, repo_profile, repo_service, repo_technologies
from .auto_jobs import receipt_id
from .repo_intake import tree_digest
from .repo_store import digest, require, uid


def _prepare(job, paths):
    ws = {
        "mode": "compare",
        "inputs": job["inputs"],
        "target": {"data": "retain", "language": job["language"]},
        "automation": {"learn": True},
    }
    profile = repo_profile.template(ws)
    details = {k: repo_technologies.details(info) for k, info in ws["inputs"].items()}
    # The static-site adapter resolves index.html and binds the Python server
    # itself. It has no language runtime entry until its markup passes review.
    operations = repo_auto.generate(ws, paths, profile, details)
    require(all(d["entrypoint"] for d in details.values()), "review_entrypoints")
    require(
        profile.get("release") and all(profile[k].get("image") for k in paths),
        "worker_images_required",
    )
    scope = repo_auto._scope(ws, operations, {}, profile)
    ws["profile"] = repo_profile.validate_profile(profile)
    ws["plan"] = repo_profile.validate_scope(scope, ws, learning=True)
    return ws


def _safe(value):
    if value is None or type(value) is bool:
        return value
    if type(value) is int and abs(value) < 1000000:
        return value
    if type(value) is str and re.fullmatch(r"(true|false|-?\d{1,6})\r?\n?", value):
        return value
    return {"category": type(value).__name__}


def _public(difference, cases):
    case = next(c for _, c in cases if c["id"] == difference["case"])
    step = next(s for s in case["steps"] if s["id"] == difference["step"])
    binding = step["source"]
    args = binding["argv"] or [binding["stdin"]]
    if not all(re.fullmatch(r"-?\d{1,8}\n?", a) for a in args):
        args = None
    return {
        "operation": binding["channel"],
        "classification": difference["at"],
        "args": args,
        "expected": _safe(difference["expected"]),
        "observed": _safe(difference["observed"]),
        "evidence": digest(difference),
        "action": "Check the first divergent observation against the original.",
    }


def _generations(flow, ws, paths, capture):
    cases = [
        (op["id"], c)
        for op in ws["plan"]["operations"]
        if op["id"] in ws["plan"]["selected"]
        for c in op["cases"]
    ]
    checkpoint = {"id": uid(), "combined": False, "capture": capture}
    result = {}
    job = flow.job
    step = "capture" if capture else "comparison"
    job.setdefault("readings", {})[step] = result

    def commit(operation, case, readings, timestamps):
        for role, reading in readings.items():
            flow.observed(
                {
                    "side": role,
                    "generation": reading.get("generation"),
                    "case": digest([operation, case["id"]]),
                    "result": digest(reading),
                    "at_ms": int(1000 * timestamps[role]),
                }
            )
        result[case["id"]] = readings
        flow.save(f"Recorded {step} case {len(result)} of {len(cases)}")

    for _ in repo_service.observe_cases(
        ws, paths, checkpoint, cases, flow.cancelled, capture, commit=commit
    ):
        require(not flow.cancelled(), "cancelled")
    plan = repo_auto.learn(ws, result) if capture else ws["plan"]
    evaluation = repo_evaluate.evaluate(plan, result, capture=capture, profile=ws["profile"])
    if capture:
        repo_auto.check_capture(ws, evaluation)
    return cases, result, evaluation


def _gaps(report):
    return sorted(
        {
            item["reason"]
            for item in report["coverage"]["gaps"]
            if re.fullmatch("[a-z_0-9]{1,64}", item["reason"])
        }
    )


def compare(flow):
    job = flow.job
    job["profile"] = "operations"
    limitations = sorted(
        set(
            job["inputs"]["source"]["gaps"]
            + job["inputs"]["target"]["gaps"]
            + ["inventory_not_independently_reconciled"]
        )
    )
    paths = {side: flow.root / job["paths"][side] for side in ("source", "target")}
    pins = {side: info["digest"] for side, info in job["inputs"].items()}
    require(job["candidate"]["digest"] == pins["target"], "candidate_changed")

    def verify():
        require({side: tree_digest(path) for side, path in paths.items()} == pins, "input_changed")

    verify()
    ws = _prepare(job, paths)
    profile = ws["profile"]
    runner = digest(
        [profile, os.getenv("BISIM_REPO_ISOLATION", "runsc"), os.getenv("BISIM_OBSERVER_IMAGE")]
    )
    # Persist the exact cases, order, generator and environment before execution.
    job["case_set"] = {
        "plan": digest(ws["plan"]),
        "profile": digest(profile),
        "runner": runner,
        "order": [c["id"] for op in ws["plan"]["operations"] for c in op["cases"]],
    }
    flow.save("Capturing two independent original generations")
    _, source, report = _generations(flow, ws, paths, True)
    if report["verdict"] != "pass" and ws["automation"].get("adjustment"):
        flow.save("Retrying with standard input")
        _, source, report = _generations(flow, ws, paths, True)
    if report["verdict"] != "pass":
        job["gaps"] = limitations + _gaps(report)
        job["reason"] = "The original needs stable controls and a working execution profile."
        return flow.save(job["reason"], state="blocked")
    verify()
    plan = repo_profile.validate_scope(ws["plan"], ws)
    ledger = {
        "schema": "operation-capture/v1",
        "runner_digest": runner,
        "plan": plan,
        "source_digest": pins["source"],
        "capture": digest(source),
    }
    job["ledger"] = dict(ledger, contract_digest=digest(ledger))
    flow.save("Comparing fresh generations against the frozen observations")
    cases, records, report = _generations(flow, ws, paths, False)
    verify()
    job["result"] = {"evaluation": report, "evidence": digest(records)}
    job["counts"] = {
        "inputs": len(
            {
                repo_profile._stimulus(repo_profile.Case.model_validate(dict(c, steps=[step])))
                for _, c in cases
                for step in c["steps"]
            }
        ),
        "assertions": len(report["checks"]),
        "obligations": len(plan["selected"]),
        "differences": len(report["violations"]),
    }
    job["gaps"] = limitations + _gaps(report)
    if report["verdict"] == "regression":
        job["findings"] = [_public(report["first_difference"], cases)]
        return flow.save("A checked observation differs", state="difference")
    if report["verdict"] != "pass":
        job["reason"] = "Resolve missing observations before comparing the full scope."
        return flow.save(job["reason"], state="blocked")
    require(not flow.conflicted(), "conflicting_observation")
    job["receipt"] = {
        "schema": "release-receipt/v1",
        "source": job["inputs"]["source"]["pin"],
        "runner": runner,
        "project_verified": False,
        "counts": job["counts"],
        "limitations": job["gaps"],
        "contract": digest(job["ledger"]),
        "target": job["candidate"]["digest"],
        "decision": digest(job["result"]),
        "attempts": digest(job["attempts"]),
        "revoked": False,
        "supersedes": [receipt_id(r) for r in job.get("superseded", [])],
    }
    flow.save("The checked operations matched", state="matched")
