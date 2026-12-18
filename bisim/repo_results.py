"""Atomic case checkpoints, interrupted evidence and scoped decision reports."""

from .repo_store import digest


def save_case(store, ws, checkpoint, operation, total, case, readings, observed, deadline):
    """Persist completed evidence and position in one optimistic, lease-fenced update."""
    with store.transaction() as tx:
        current = tx.get(ws["id"])
        if not ws.get("lease") or current.get("lease") != ws["lease"]:
            return  # Cancellation or another generation already owns the record.
        if max(observed.values()) >= deadline:
            checkpoint["late"] = case
        else:
            checkpoint["evidence"][case] = {
                **readings,
                "completion": {
                    "lease": ws["lease"],
                    "observed_us": {role: int(at * 1_000_000) for role, at in observed.items()},
                },
            }
        ws["progress"] = {
            "operation": operation,
            "completed": len(checkpoint["evidence"]),
            "total": total,
        }
        ws["checkpoint"] = checkpoint
        tx.save(ws, "case", "worker")


def revoke_acceptance(ws):
    ws.pop("delivery", None)
    for key in ("last", "accepted", "transfer_accepted"):
        ws.pop(key, None)
    ws.update(state="ready", next="Run the complete scope again before accepting.")


def interrupt(tx, ws, reason):
    """Only the last committed prefix survives. Never resume an in-flight write."""
    from .repo_evaluate import evaluate

    if ws.get("action") == "verify" or reason == "cancelled":
        revoke_acceptance(ws)
    checkpoint = ws.pop("checkpoint", None)
    if not checkpoint:
        return None
    evaluation = evaluate(
        ws["plan"],
        checkpoint["evidence"],
        capture=checkpoint["capture"],
        only=checkpoint["only"],
        combined=checkpoint["combined"],
        profile=ws["profile"],
    )
    evaluation["coverage"]["gaps"].append({"reason": reason})
    if checkpoint.get("late"):
        evaluation["coverage"]["gaps"].append(
            {"reason": "late_observation", "case": checkpoint["late"]}
        )
    evaluation["coverage"]["complete"] = False
    if evaluation["verdict"] == "pass":
        evaluation["verdict"] = "inconclusive"
    if checkpoint["capture"]:
        ws["partial_capture"] = evaluation
        return None
    decision = decide(ws, checkpoint, evaluation, interrupted=reason)
    tx.save(decision, "partial", "worker")
    return decision


def decide(ws, checkpoint, evaluation, *, reduction=None, interrupted=None):
    from .repo_planning import assigned_hints
    from .repo_records import Decision

    plan = ws["plan"]
    run_id = checkpoint["id"]
    only = checkpoint["only"]
    parent = checkpoint["parent"]
    delivery = checkpoint["delivery"]
    evidence = checkpoint["evidence"]
    pins = {**ws["pins"], "target": ws.get("candidate", {}).get("digest", ws["pins"]["target"])}
    coverage = evaluation["coverage"]
    remaining = [
        d["id"]
        for d in ws["discoveries"]
        if d["id"] not in coverage["selected"] or d["status"] in ("unsupported", "candidate-only")
    ]
    remaining.extend(
        op["id"]
        for op in plan["operations"]
        if op["id"] not in coverage["selected"] and op["id"] not in remaining
    )
    assignments = assigned_hints(ws["inputs"]["source"]["components"], ws["discoveries"])
    component_operations = {
        key: [op for op in assignments[key] if op in coverage["selected"]]
        if disposition not in ("retire", "blocked")
        else []
        for key, disposition in plan["components"].items()
    }
    coverage.update(
        unverified=remaining,
        inventory_gaps=[
            side + "." + reason for side, item in ws["inputs"].items() for reason in item["gaps"]
        ],
        exclusions=plan["exclusions"],
        components=plan["components"],
        component_operations=component_operations,
        retirement_reasons=plan["retirement_reasons"],
    )
    if parent:
        coverage["complete"] = False
        coverage["gaps"].append({"reason": "diagnostic_replay", "case": only})
    if ws["target"]["data"] != "retain" and not checkpoint["combined"]:
        coverage["gaps"].append({"reason": "combined_generation_unverified"})
        coverage["complete"] = False
        if evaluation["verdict"] == "pass":
            evaluation["verdict"] = "inconclusive"
    verdict = evaluation["verdict"]
    components = {c["id"] for c in ws["inputs"]["source"]["components"]}
    full = bool(
        plan.get("inventory_reviewed")
        and verdict == "pass"
        and not only
        and not remaining
        and not coverage["inventory_gaps"]
        and not plan["exclusions"]
        and components
        and set(plan["components"]) == components
        and all(component_operations.values())
        and coverage["complete"]
        and (delivery or ws["mode"] == "compare" and not ws.get("fix"))
        and len(ws["inputs"]["source"]["files"]) > 0
        and ws["discoveries"]
    )
    decision = dict(
        schema="decision/v3",
        id=run_id,
        workspace=ws["id"],
        state="review",
        reason=interrupted or ("diagnostic_replay" if parent else verdict),
        scope=ws["grant"],
        pins=pins,
        project_verified=full,
        reduction=reduction,
        parent=parent,
        case=only,
        delivery=delivery,
        evidence=digest(evidence),
        next={
            "pass": "Review the exact scoped result.",
            "regression": "Replay the first difference on fresh generations.",
            "inconclusive": "Restore missing observations and recheck.",
        }[verdict],
        **evaluation,
    )
    if interrupted:
        decision["next"] = "Review completed evidence and start a new authorized run."
    elif parent:
        decision["next"] = "Review the parent run. A replay checks only one case."
    decision["digest"] = digest(decision)
    Decision.model_validate(decision)
    decision["private"] = evidence
    ws["history"].append(run_id)
    return decision


def public(item):
    return {k: v for k, v in item.items() if k not in ("private", "version", "path")}


def exit_code(result):
    return {"pass": 0, "regression": 1}.get(result.get("verdict"), 2)


def redacted(item):
    report = {
        k: item[k]
        for k in (
            "schema",
            "id",
            "workspace",
            "pins",
            "scope",
            "state",
            "digest",
            "verdict",
            "project_verified",
            "next",
            "reason",
            "parent",
        )
    }
    # Case labels are supplied by reviewers and can contain private identifiers.
    report["case"] = digest([item["workspace"], item["case"]]) if item["case"] else None
    coverage = item["coverage"]
    report["coverage"] = {
        "complete": coverage["complete"],
        "components": {
            kind: list(coverage.get("components", {}).values()).count(kind)
            for kind in ("migrate", "retain", "replace", "retire", "blocked")
        },
        **{k: len(coverage[k]) for k in ("selected", "unverified", "gaps")},
    }
    report["first_difference"] = (
        None if not item["violations"] else {"at": item["violations"][0]["at"], "basis": "observed"}
    )
    return report
