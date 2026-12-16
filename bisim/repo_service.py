"""The local reviewer service. Repository metadata is never execution authority."""

import json
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from functools import wraps
from pathlib import Path

from . import repo_intake as intake
from .repo_store import Denied, Store, digest, new_output, require, uid

SIDES = ("source", "target")


def open_workspace(args):
    require(args.get("target") or args["mode"] == "migrate", "target_required")
    require(args["mode"] == "migrate" or args["data"] != "only", "application_required")
    require(
        args["mode"] == "compare" or args.get("language") or args["data"] == "only",
        "language_required",
    )
    contract = {
        key: args.get(key)
        for key in ("language", "framework", "runtime", "platform", "data", "store")
    }
    for text in contract.values():
        require(text is None or re.fullmatch(r"[\w .+#@-]{1,80}", text), "invalid_contract")
    roots = [
        Path(args[side]).resolve()
        for side in SIDES
        if args.get(side) and not args[side].startswith("https://")
    ]
    store = Store(roots)
    require(all(not path.is_relative_to(store.root.parent) for path in roots), "private_input")
    key = uid()
    path = store.folder(key)
    path.mkdir(mode=0o700)
    sides = {}
    saved = False
    try:
        for side in SIDES:
            if args.get(side):
                sides[side] = intake.snapshot(
                    args[side],
                    path / side,
                    ref=args.get(side + "_ref"),
                    component=args.get(side + "_component"),
                    fetch=args["fetch"],
                )
            else:
                require(not args.get(side + "_ref") and not args.get(side + "_component"))
        pins = {side: sides.get(side, {}).get("digest") for side in SIDES}
        if any(not info.get("digest") for info in sides.values()):
            return {
                "schema": "repo/v1",
                "id": None,
                "state": "draft",
                "pins": pins,
                "reason": "fetch_required",
                "blocking": "github",
                "coverage": {"complete": False},
                "verdict": None,
                "next": "Review the URLs and add --fetch for public GitHub access.",
            }, 0
        record = {
            "schema": "repo/v1",
            "id": key,
            "state": "draft",
            "mode": args["mode"],
            "target": contract,
            "pins": pins,
            "inputs": sides,
            "origins": [str(x) for x in roots],
            "history": [],
            "attempts": [],
            "discoveries": [],
        }
        with store.transaction() as tx:
            tx.save(record, "open")
        saved = True
        return summary(record), 0
    except ValueError as exc:
        if re.fullmatch("[a-z_]{3,48}", str(exc)):
            raise Denied(str(exc)) from None
        raise
    finally:
        if not saved:
            shutil.rmtree(path)


def summary(ws, page=None):
    result = {k: ws[k] for k in ("schema", "id", "state", "mode", "pins", "target", "version")}
    result.update(
        inventory={},
        verdict=None,
        reason=ws.get("reason", "inspected"),
        blocking=None,
        next=ws.get("next", "Discover behavior or import a reviewed profile."),
    )
    gaps = []
    result["execution"] = {"isolation": os.getenv("BISIM_REPO_ISOLATION", "runsc"), "model": None}
    if ws.get("plan", {}).get("client") == "codex":
        from .repo_codex import model_name

        result["execution"]["model"] = model_name() or "interactive"
    if ws["mode"] == "migrate" and ws.get("discovered") and not ws.get("plan"):
        from .repo_profile import work_order

        result["draft_scope"] = work_order(ws)
    for side, item in ws["inputs"].items():
        view = {
            k: item.get(k) for k in ("revision", "pin", "components", "gaps", "notices", "limits")
        }
        view["file_count"] = len(item["files"])
        if page is not None:
            require(0 <= page < 10000)
            view["files"] = item["files"][page * 100 : page * 100 + 100]
            view["omitted"] = item["omitted"][page * 100 : page * 100 + 100]
        gaps.extend(side + "." + reason for reason in item["gaps"])
        result["inventory"][side] = view
    for key in (
        "discoveries",
        "profile",
        "plan",
        "digest",
        "history",
        "baseline",
        "progress",
        "task",
        "delivery",
        "receipt",
        "transfer",
        "attempts",
        "accepted",
        "last",
        "fix",
        "deadline",
        "review_diff",
        "author_error",
    ):
        if key in ws:
            result[key] = ws[key]
    result["coverage"] = {
        "complete": False,
        "inventory_gaps": gaps,
        "selected": ws.get("plan", {}).get("selected", []),
        "unverified": [d["id"] for d in ws["discoveries"]],
    }
    return result


def trees(store, ws):
    paths = {}
    for side, pin in ws["pins"].items():
        if pin:
            path = store.folder(ws["id"]) / side
            require(intake.tree_digest(path) == pin, "stale_tree")
            paths[side] = path
    if ws.get("candidate"):
        path = store.folder(ws["id"]) / ws["candidate"]["id"]
        require(intake.tree_digest(path) == ws["candidate"]["digest"], "stale_candidate")
        paths["target"] = path
    return paths


def execute(args):
    action = args["action"]
    if action == "open":
        return open_workspace(args)
    if action == "qualify":
        from .repo_qualify import qualify

        return qualify(args)
    store = Store()
    item = store.read(args["id"])
    ws = store.read(item["workspace"]) if "workspace" in item else item
    if action in ("show", "ci", "accept", "export", "replay", "fix", "verify"):
        return result_action(store, ws, item, args)
    require(ws["id"] == item["id"])
    if action == "inspect":
        result = summary(ws, args["page"])
        side = args["side"]
        info = ws["inputs"][side]
        cursor = args.get("cursor")
        require(not cursor or args["page"] == 0, "choose_page_or_cursor")
        result["page"] = intake.page(info, cursor or f"{info['pin']}:{args['page'] * 100}")
        result["inventory"][side]["files"] = result["page"]["files"]
        return result, 0
    if action == "status":
        return summary(ws, args.get("page")), 0
    if action == "cancel":
        with store.transaction() as tx:
            ws = tx.get(ws["id"])
            if ws["state"] != "cancelled":
                ws.update(
                    state="cancelled",
                    reason="cancelled",
                    next="Open a new draft.",
                    lease=None,
                    grant=None,
                )
                tx.save(ws, "cancel")
        return summary(ws), 5
    require(ws["state"] != "cancelled", "revoked")
    if action == "doctor":
        from .repo_driver import doctor

        return doctor(summary(ws))
    if ws["state"] == "running":
        require(
            action in ("run", "capture", "resume", "transfer") and args.get("confirm"),
            "lease_active",
        )
        return summary(ws), 0
    if action == "profile" and not args.get("document"):
        from .repo_profile import template

        return {"profile": template(ws), **summary(ws)}, 0
    paths = trees(store, ws)
    if action == "transfer":
        return transfer(store, ws, args)
    if action == "recovery":
        from .repo_transfer import recovery_kit

        require(args.get("confirm"), "confirm_synthetic_data_export")
        material = ws.get("imported")
        require(
            material
            and material["result"] == digest(ws["transfer"])
            and ws["transfer"]["verdict"] == "pass",
            "verified_transfer_required",
        )
        dest = destination(store, ws, args["out"])
        if ws.get("delivery"):
            exported = store.read(ws["delivery"]["id"])
            require(not dest.is_relative_to(Path(exported["path"])), "protected_destination")
        with store.transaction() as tx:
            tx.save(ws, "recovery", destination="private_directory")
            receipt = recovery_kit(dest, material, ws["transfer"])
        return receipt, 0
    if action in ("discover", "plan", "profile", "approve"):
        from .repo_profile import prepare

        prepare(ws, paths, args)
        with store.transaction() as tx:
            tx.save(ws, action)
        return summary(ws), 0
    require(args.get("confirm"), "confirmation_required")
    require(ws.get("profile") and ws.get("plan"), "review_profile_and_scope")
    if args.get("until") == "review" and (ws["mode"] == "migrate" or ws.get("fix")):
        return supervise(store, ws, args)
    return run(store, ws, args, paths)


def supervise(store, ws, args):
    """Wait for a separately authorized native client, never auto-start an uncertain task."""
    import time

    while True:
        reply, code = run(store, ws, args, trees(store, ws))
        ws = store.read(ws["id"])
        if ws["state"] in ("review", "accepted", "rejected", "cancelled", "running"):
            return reply, code
        if ws["reason"] == "author_required" and args["client"] in ("codex", "claude"):
            while ws["state"] == "needs-input" and ws["reason"] == "author_required":
                if time.time() >= ws["deadline"]:
                    return expire(store, ws)
                time.sleep(1)
                ws = store.read(ws["id"])
            if ws["state"] == "cancelled":
                return summary(ws), 5
            if ws["reason"] != "submitted":
                return summary(ws), 2
        elif ws["reason"] not in ("dependency_verified", "repair_required"):
            return reply, code


def reserve(store, ws, action):
    with store.transaction() as tx:
        actual = tx.get(ws["id"])
        if actual["state"] == "running" and actual.get("action") == action:
            ws.update(actual)
            return None
        require(actual["state"] != "running", "lease_active")
        ws.update(
            action=action,
            state="running",
            lease=uid(),
            receipt=uid(),
            reason="reserved",
            next="Check status or cancel. Reconcile an interrupted start before retrying.",
        )
        tx.save(ws, action)
    return ws["lease"]


def expire(store, ws):
    ws.update(
        state="expired",
        lease=None,
        grant=None,
        reason="deadline",
        next="Review a new scope and budget.",
    )
    with store.transaction() as tx:
        tx.save(ws, "expire", "worker")
    return summary(ws), 2


def reconcile_on_error(worker):
    """Fence an interrupted worker without reviving a revoked or newer grant."""

    @wraps(worker)
    def guarded(store, ws, *args, **kwargs):
        previous = ws.get("receipt")
        try:
            return worker(store, ws, *args, **kwargs)
        except (Exception, KeyboardInterrupt):
            if ws.get("receipt") != previous:
                with store.transaction() as tx:
                    current = tx.get(ws["id"])
                    if current.get("receipt") == ws["receipt"] and current.get("lease"):
                        current.update(
                            lease=None,
                            grant=None,
                            state="needs-input",
                            reason="worker_interrupted",
                            next="Check cleanup and import the reviewed scope again before retrying.",
                        )
                        tx.save(current, "interrupt", "worker")
            raise

    return guarded


@reconcile_on_error
def transfer(store, ws, args):
    from . import repo_transfer

    require(
        ws["target"]["data"] == "move"
        or (ws["mode"] == "migrate" and ws["target"]["data"] == "only"),
        "data_scope_required",
    )
    db, plan = Path(args["source"]), args["document"]
    preview = repo_transfer.preview(db, plan)
    commitment = digest([ws["id"], ws["pins"], preview["digest"]])
    if not args["confirm"]:
        return {
            **summary(ws),
            "preview": preview,
            "digest": commitment,
            "next": "Review the synthetic mapping and confirm this digest.",
        }, 0
    require(commitment == args["digest"], "stale_transfer")
    moving = ws["target"]["data"] == "move"
    if moving:
        require(
            not ws.get("task") and not ws.get("grant") and not ws.get("candidate"), "active_scope"
        )
    if not reserve(store, ws, "transfer"):
        return summary(ws), 0
    result = repo_transfer.verify(db, plan, confirm=True, digest=preview["digest"])
    if moving:
        for field in ("imported", "baseline", "grant", "digest", "deadline"):
            ws.pop(field, None)
        if result["verdict"] == "pass" and plan["target"] == "postgres":
            with repo_transfer._source(db, plan) as (_, rows, proof):
                require(proof == preview, "stale_transfer")
                ws["imported"] = {
                    "plan": plan,
                    "rows": rows,
                    "proof": proof,
                    "result": digest(result),
                }
    ws.update(
        transfer=result,
        state="draft" if moving else "review",
        lease=None,
        reason="application_unverified",
        next="Capture source operations and review both target generations."
        if moving
        else "Review recovery and remaining application obligations.",
    )
    with store.transaction() as tx:
        tx.save(ws, "transfer_result", "worker")
    return {**summary(ws), "verdict": result["verdict"]}, {"regression": 1, "pass": 0}.get(
        result["verdict"], 2
    )


def active(ws):
    import time

    from .repo_profile import commitment

    require(
        ws["state"] != "cancelled" and ws.get("grant") and commitment(ws) == ws["grant"],
        "approval_required",
    )
    require(ws.get("deadline", 0) > time.time(), "approval_expired")


@reconcile_on_error
def run(store, ws, args, paths, *, parent=None, delivery=None):
    import time

    from . import repo_driver, repo_evaluate, repo_profile
    from .repo_records import Decision, Observation

    capture = args["action"] == "capture"
    only = args.get("case")
    plan = ws["plan"]
    combined = bool(
        ws["target"]["data"] == "move"
        and ws.get("imported")
        and ws["imported"]["result"] == digest(ws.get("transfer"))
        and ws["transfer"]["verdict"] == "pass"
        and any(r["kind"] == "postgres" for r in ws["profile"]["target"]["readers"])
    )
    cases = [
        (op["id"], case)
        for op in plan["operations"]
        if op["id"] in plan["selected"]
        for case in op["cases"]
        if not only or case["id"] == only
    ]
    require(cases, "case_unavailable")
    if not capture:
        active(ws)
        if ws["mode"] == "migrate" or ws.get("fix"):
            from .repo_agent import schedule

            if not parent and not delivery:
                outcome = schedule(store, ws, args)
                if outcome:
                    return outcome
                paths = trees(store, ws)
        require("target" in paths, "missing_candidate")
    elif ws.get("baseline") and ws["state"] == "draft":
        return summary(ws), 0
    else:
        require(ws["state"] == "draft", "preview_required")
    if (
        not capture
        and not parent
        and not delivery
        and ws.get("last")
        and ws["state"] in ("review", "accepted")
    ):
        previous = store.read(ws["last"])
        return public(previous), exit_code(previous)
    lease = reserve(store, ws, args["action"])
    if lease is None:
        return summary(ws), 0
    evidence = {}
    run_id = uid()
    deadline = time.time() + 60 * plan["minutes"] if capture else ws["deadline"]
    used = 0

    def cancelled():
        return store.read(ws["id"]).get("lease") != lease or time.time() >= deadline

    def observation(role, case):
        if cancelled():
            return {"gaps": ["cancelled"]}
        path = paths["target" if role in ("T", "M") else "source"]
        identity = {"schema": "observation/v3", "run": run_id, "side": role, "case": case["id"]}
        try:
            options = {"imported": ws["imported"]} if combined and role in ("T", "M") else {}
            reading = repo_driver.observe(
                ws["profile"], path, role, case, cancel=cancelled, **options
            )
            return Observation.model_validate({**reading, **identity}).export()
        except (ValueError, TypeError, KeyError, OSError, RecursionError) as exc:
            return {
                **identity,
                "gaps": [str(exc) if isinstance(exc, Denied) else "worker_unavailable"],
            }

    for operation, case in cases:
        readings = evidence[case["id"]] = {}
        roles = ["R1", "R2"] if capture else ["R1", "R2", "T"]
        if combined and not capture:
            roles.append("M")
        # Only independent disposable generations can overlap. Authorization,
        # evidence accounting and workspace writes remain serialized.
        with ThreadPoolExecutor(
            max_workers=2 if os.getenv("BISIM_REPO_WORKERS") == "2" else 1
        ) as pool:
            for role, reading in zip(
                roles, pool.map(observation, roles, [case] * len(roles)), strict=True
            ):
                used += len(json.dumps(reading).encode())
                readings[role] = reading if used <= 750000 else {"gaps": ["evidence_budget"]}
        if cancelled():
            if time.time() >= deadline:
                return expire(store, ws)
            return summary(store.read(ws["id"])), 5
        ws["progress"] = {"operation": operation, "completed": len(evidence), "total": len(cases)}
        with store.transaction() as tx:
            tx.save(ws, "case", "worker")
    evaluation = repo_evaluate.evaluate(
        plan, evidence, capture=capture, only=only, combined=combined
    )
    reduction = None
    if args.get("reduce") and only and evaluation["first_difference"] and not combined:

        def reproduce(trimmed):
            observations = {}
            for side in ("R1", "R2", "T"):
                if cancelled():
                    return evaluation | {"verdict": "inconclusive"}
                try:
                    observations[side] = repo_driver.observe(
                        ws["profile"],
                        paths["target" if side == "T" else "source"],
                        side,
                        trimmed,
                        cancel=cancelled,
                    )
                except (ValueError, TypeError, KeyError, OSError):
                    return evaluation | {"verdict": "inconclusive"}
            operation = next(
                op
                for op in plan["operations"]
                if op["id"] == evaluation["first_difference"]["operation"]
            )
            subset = {**plan, "operations": [{**operation, "cases": [trimmed]}]}
            return repo_evaluate.evaluate(subset, {only: observations}, only=only)

        reduction = repo_evaluate.minimize(cases[0][1], evaluation["first_difference"], reproduce)
    pins = {side: intake.tree_digest(path) for side, path in paths.items()}
    require(
        pins["source"] == ws["pins"]["source"]
        and pins.get("target") == ws.get("candidate", {}).get("digest", ws["pins"]["target"]),
        "stale_tree",
    )
    ws.update(lease=None, state="draft" if capture else "review")
    if capture:
        report = {**evaluation, "digest": digest(evidence)}
        ws["reason"] = "captured" if report["verdict"] == "pass" else "reference_incomplete"
        if report["verdict"] == "pass":
            ws["baseline"] = report
            ws["digest"] = repo_profile.commitment(ws)
            ws["next"] = "Review source observations and approve the scope digest."
        else:
            ws["next"] = "Check the isolated worker, starting state and reference rules."
        with store.transaction() as tx:
            tx.save(ws, "capture", "worker")
        return {
            **summary(ws),
            "capture": report,
            "verdict": report["verdict"],
            "coverage": report["coverage"],
        }, exit_code(report)
    active(ws)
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
    coverage.update(
        unverified=remaining,
        inventory_gaps=summary(ws)["coverage"]["inventory_gaps"],
        exclusions=plan["exclusions"],
    )
    if ws["target"]["data"] != "retain" and not combined:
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
        and "blocked" not in plan["components"].values()
        and (delivery or ws["mode"] == "compare" and not ws.get("fix"))
        and len(ws["inputs"]["source"]["files"]) > 0
        and ws["discoveries"]
    )
    decision = dict(
        schema="decision/v3",
        id=run_id,
        workspace=ws["id"],
        state="review",
        reason=verdict,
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
    decision["digest"] = digest(decision)
    Decision.model_validate(decision)
    decision["private"] = evidence
    ws["history"].append(run_id)
    ws.update(reason=verdict, next=decision["next"])
    if not parent and not delivery:
        ws["last"] = run_id
        if ws.get("task"):
            from .repo_agent import feedback

            feedback(ws, decision)
    if delivery:
        ws["delivery"]["retest"] = run_id
        if verdict == "pass":
            ws["state"] = "accepted"
    with store.transaction() as tx:
        tx.save(ws, "complete", "worker")
        tx.save(decision, "decision", "worker")
    return public(decision), exit_code(decision)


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
        )
    }
    coverage = item["coverage"]
    report["coverage"] = {
        "complete": coverage["complete"],
        **{k: len(coverage[k]) for k in ("selected", "unverified", "gaps")},
    }
    report["first_difference"] = (
        None if not item["violations"] else {"at": item["violations"][0]["at"], "basis": "observed"}
    )
    return report


def destination(store, ws, path):
    dest = new_output(path)
    require(
        not dest.is_relative_to(store.root.parent)
        and not any(dest.is_relative_to(Path(root)) for root in ws["origins"]),
        "protected_destination",
    )
    return dest


def result_action(store, ws, item, args):
    from .repo_profile import commitment

    action = args["action"]
    if action == "verify":
        require(
            item["schema"] == "delivery/v1"
            and ws["state"] != "running"
            and args.get("confirm")
            and item["id"] == ws.get("delivery", {}).get("id"),
            "delivery_required",
        )
        active(ws)
        paths = trees(store, ws)
        require(
            item["scope"] == ws["grant"]
            and item["digest"] == intake.tree_digest(Path(item["path"])),
            "modified_delivery",
        )
        paths["target"] = Path(item["path"])
        return run(store, ws, args, paths, delivery=item["id"])
    require(item["schema"] == "decision/v3", "run_required")
    stale = (
        ws.get("grant") != item["scope"]
        or commitment(ws) != item["scope"]
        or ws.get("candidate", {}).get("digest", ws["pins"]["target"]) != item["pins"]["target"]
    )
    try:
        paths = trees(store, ws)
        if item.get("delivery"):
            exported = store.read(item["delivery"])
            stale = stale or intake.tree_digest(Path(exported["path"])) != item["pins"]["target"]
    except (ValueError, OSError):
        stale = True
    if action in ("ci", "show") or (action == "export" and args.get("report_only")):
        result = public(item) if action == "show" else redacted(item)
        if stale:
            result.update(
                state="stale",
                reason="stale_evidence",
                verdict=None,
                original_verdict=item["verdict"],
                next="Recheck current inputs.",
            )
        if action == "show":
            return result, 0
        if action == "export":
            with new_output(args["out"]).open("xb") as f:
                f.write(json.dumps(result, indent=2).encode())
            return result, 0
        code = 2 if stale else exit_code(item)
        if not code and args.get("project") and not item["project_verified"]:
            code = 2
            result.update(reason="project_unverified")
        if args.get("junit"):
            from xml.etree.ElementTree import Element, SubElement, tostring

            xml = Element("testsuite", name="Bisim", tests="1", failures=str(int(code != 0)))
            case = SubElement(xml, "testcase", name=item["id"])
            if code:
                SubElement(case, "failure", message=result["reason"])
            with new_output(args["junit"]).open("xb") as f:
                f.write(tostring(xml))
        return result, code
    require(not stale, "stale_evidence")
    active(ws)
    if action == "replay":
        require(args.get("confirm") and ws["state"] != "running")
        return run(store, ws, args, paths, parent=item["id"])
    if action == "fix":
        require(
            ws["state"] != "running" and any(v["case"] == args["case"] for v in item["violations"]),
            "confirmed_case_required",
        )
        ws.update(
            state="draft",
            fix=item["id"],
            grant=None,
            next="Import a candidate-only work plan and recapture.",
        )
        ws.pop("baseline", None)
        ws.pop("digest", None)
        with store.transaction() as tx:
            tx.save(ws, "fix")
        return summary(ws), 0
    require(
        ws.get("last") == item["id"]
        and item["verdict"] == "pass"
        and not item["case"]
        and (not ws.get("task") or ws["task"]["state"] == "review")
        and ws["state"] in ("review", "accepted"),
        "full_recheck_required",
    )
    from .repo_evaluate import evaluate

    checked = evaluate(ws["plan"], item["private"], combined=ws["target"]["data"] == "move")
    require(
        checked["verdict"] == "pass"
        and checked["checks"] == item["checks"]
        and digest(item["private"]) == item["evidence"],
        "recheck_failed",
    )
    if action == "accept":
        require(args["confirm"] and args["digest"] == item["digest"], "result_digest_required")
        ws.update(state="accepted", accepted=item["digest"], next="Export to a new directory.")
        with store.transaction() as tx:
            tx.save(ws, "accept")
        return summary(ws), 0
    require(
        action == "export" and ws["state"] == "accepted" and ws.get("accepted") == item["digest"],
        "acceptance_required",
    )
    dest = destination(store, ws, args["out"])
    delivery = {
        "schema": "delivery/v1",
        "id": uid(),
        "workspace": ws["id"],
        "state": "exported",
        "scope": item["scope"],
        "path": str(dest),
        "digest": item["pins"]["target"],
        "run": item["id"],
        "coverage": item["coverage"],
        "environment": {
            "schema": "environment/v1",
            "profile": ws["profile"]["target"],
            "release": ws["profile"]["release"],
            "observer": os.getenv("BISIM_OBSERVER_IMAGE"),
            "platform": "linux",
            "isolation": os.getenv("BISIM_REPO_ISOLATION", "runsc"),
            "reset": "fresh",
        },
        "notices": sorted({n for info in ws["inputs"].values() for n in info.get("notices", [])}),
        "distribution": "review_required",
        "next": "Verify this exact delivery on a clean worker.",
    }
    from .repo_records import Delivery

    Delivery.model_validate(public(delivery))
    ws.update(delivery=public(delivery))
    with store.transaction() as tx:
        tx.save(ws, "export")
        shutil.copytree(paths["target"], dest, symlinks=True)
        require(intake.tree_digest(dest) == item["pins"]["target"], "export_changed")
        tx.save(delivery, "export", destination="new_directory")
    return public(delivery), 0
