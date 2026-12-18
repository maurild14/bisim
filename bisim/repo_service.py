"""The local reviewer service. Repository metadata is never execution authority."""

import json
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from functools import wraps
from pathlib import Path

from . import repo_intake as intake
from .repo_results import (
    decide,
    exit_code,
    interrupt,
    public,
    redacted,
    revoke_acceptance,
    save_case,
)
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
    if ws.get("transfer"):
        material = ws.get("imported")
        result.update(
            transfer_digest=transfer_digest(ws),
            recovery_target=material["plan"]["target"] if material else None,
            recovery_available=recovery_available(ws),
        )
        if ws["state"] == "accepted" and not result["recovery_available"]:
            result.update(
                state="draft",
                reason="stale_transfer",
                next="Review and repeat the transfer with the current verifier.",
            )
    if ws["mode"] == "migrate" and ws.get("discovered") and not ws.get("plan"):
        from .repo_profile import work_order

        result["draft_scope"] = work_order(ws)
    for side, item in ws["inputs"].items():
        view = {
            k: item.get(k) for k in ("revision", "pin", "components", "gaps", "notices", "limits")
        }
        view["file_count"] = len(item["files"])
        view["omitted_count"] = len(item["omitted"])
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
        "automation",
        "partial_capture",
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
    if ws.get("baseline") and ws["state"] not in ("running", "cancelled"):
        from .repo_profile import valid_capture

        if not valid_capture(ws):
            for field in ("baseline", "digest", "accepted"):
                result.pop(field, None)
            result.update(
                state="draft",
                reason="stale_capture",
                next="Recapture the source under the current verification environment.",
                recovery_available=False,
            )
    result["coverage"] = {
        "complete": False,
        "inventory_gaps": gaps,
        "selected": ws.get("plan", {}).get("selected", []),
        "unverified": [d["id"] for d in ws["discoveries"]],
    }
    return result


def transfer_digest(ws):
    from .repo_profile import engine

    material = ws.get("imported")
    if (
        not material
        or material.get("engine") != engine()
        or ws["transfer"]["verdict"] != "pass"
        or material["result"] != digest(ws["transfer"])
    ):
        return None
    return digest([ws["id"], ws["pins"], ws["target"], material])


def recovery_available(ws):
    from .repo_profile import commitment

    return bool(
        ws["state"] == "accepted"
        and ws.get("transfer_accepted")
        and ws["transfer_accepted"] == transfer_digest(ws)
        and (
            ws["target"]["data"] == "only"
            or (ws.get("accepted") and ws.get("grant") == commitment(ws))
        )
    )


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
    if ws.get("delivery") and ws["state"] == "accepted" and action != "verify":
        try:
            exported = store.read(ws["delivery"]["id"])
            intact = exported["digest"] == intake.tree_digest(Path(exported["path"]))
            trees(store, ws)
        except (ValueError, OSError):
            intact = False
        if not intact:
            revoke_acceptance(ws)
            ws["reason"] = "modified_delivery"
            with store.transaction() as tx:
                tx.save(ws, "modified_delivery", "worker")
    if action == "accept" and item["id"] == ws["id"] and ws["target"]["data"] == "only":
        trees(store, ws)
        require(
            ws["state"] in ("review", "accepted")
            and args.get("confirm")
            and args.get("digest")
            and args["digest"] == transfer_digest(ws),
            "verified_transfer_required",
        )
        ws.update(
            state="accepted",
            reason="transfer_accepted",
            transfer_accepted=args["digest"],
            next="Export the synthetic recovery kit. Application behavior remains unverified.",
        )
        with store.transaction() as tx:
            tx.save(ws, "accept_transfer")
        return summary(ws), 0
    if action in ("show", "ci", "accept", "export", "replay", "fix", "verify"):
        return result_action(store, ws, item, args)
    require(ws["id"] == item["id"])
    if action == "inspect":
        result = summary(ws, args["page"])
        side = args["side"]
        info = ws["inputs"][side]
        cursor = args.get("cursor")
        require(not cursor or args["page"] == 0, "choose_page_or_cursor")
        offset = args["page"] * 100
        if not cursor and len(info["files"]) < offset < len(info["omitted"]):
            offset = len(info["files"])
        result["page"] = intake.page(info, cursor or f"{info['pin']}:{offset}")
        result["inventory"][side]["files"] = result["page"]["files"]
        return result, 0
    if action == "status":
        return summary(ws, args.get("page")), 0
    if action == "cancel":
        with store.transaction() as tx:
            ws = tx.get(ws["id"])
            if ws["state"] != "cancelled":
                interrupt(tx, ws, "cancelled")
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
    if action == "auto":
        from .repo_auto import configure

        return configure(store, ws, paths, args)
    if action == "transfer":
        return transfer(store, ws, args)
    if action == "recovery":
        from .repo_transfer import recovery_kit

        require(args.get("confirm"), "confirm_synthetic_data_export")
        require(recovery_available(ws), "accepted_transfer_required")
        material = ws["imported"]
        dest = destination(store, ws, args["out"])
        if ws.get("delivery"):
            exported = store.read(ws["delivery"]["id"])
            require(not dest.is_relative_to(Path(exported["path"])), "protected_destination")
        with store.transaction() as tx:
            tx.save(ws, "recovery", destination="private_directory")
            receipt = recovery_kit(dest, material, ws["transfer"])
        return receipt, 0
    require(ws["target"]["data"] != "only", "data_only_workspace")
    if action in ("discover", "plan", "profile", "approve"):
        from .repo_profile import prepare

        prepare(ws, paths, args)
        with store.transaction() as tx:
            tx.save(ws, action)
        return summary(ws), 0
    require(args.get("confirm"), "confirmation_required")
    require(ws.get("profile") and ws.get("plan"), "review_profile_and_scope")
    if args.get("approved_digest"):
        require(ws.get("grant") == args["approved_digest"], "stale_scope")
    if args.get("until") == "review" and (ws["mode"] == "migrate" or ws.get("fix")):
        return supervise(store, ws, args)
    return run(store, ws, args, paths)


def supervise(store, ws, args):
    """Wait for a separately authorized native client, never auto-start an uncertain task."""
    import time

    while True:
        if args.get("approved_digest"):
            require(ws.get("grant") == args["approved_digest"], "stale_scope")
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
    with store.transaction() as tx:
        partial = interrupt(tx, ws, "deadline")
        ws.update(
            state="expired",
            lease=None,
            grant=None,
            reason="deadline",
            next="Review a new scope and budget.",
        )
        tx.save(ws, "expire", "worker")
    if partial:
        return public(partial), exit_code(partial)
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
                        interrupt(tx, current, "worker_interrupted")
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
    from . import repo_mapping, repo_profile, repo_transfer

    require(
        ws["target"]["data"] == "move"
        or (ws["mode"] == "migrate" and ws["target"]["data"] == "only"),
        "data_scope_required",
    )
    db, plan = Path(args["source"]), args.get("document")
    suggested = plan is None
    if suggested:
        plan = repo_mapping.suggest(db, repo_mapping.destination(ws["target"]))
    elif ws["target"].get("store") or ws["target"]["data"] == "move":
        require(plan["target"] == repo_mapping.destination(ws["target"]), "target_store_mismatch")
    preview = repo_transfer.preview(db, plan)
    engine = repo_profile.engine()
    commitment = digest([ws["id"], ws["pins"], preview["digest"], engine])
    if not args["confirm"]:
        return {
            **summary(ws),
            "preview": preview,
            **({"suggested_mapping": plan} if suggested else {}),
            "digest": commitment,
            "next": "Review the synthetic mapping and confirm this digest.",
        }, 0
    require(commitment == args["digest"], "stale_transfer")
    moving = ws["target"]["data"] == "move"
    if moving:
        require(
            not ws.get("task") and not ws.get("grant") and not ws.get("candidate"), "active_scope"
        )
    for field in (
        "imported",
        "transfer",
        "transfer_accepted",
        "baseline",
        "grant",
        "digest",
        "deadline",
    ):
        ws.pop(field, None)
    if not reserve(store, ws, "transfer"):
        return summary(ws), 0
    result = repo_transfer.verify(db, plan, confirm=True, digest=preview["digest"])
    if result["verdict"] == "pass":
        with repo_transfer._source(db, plan) as (_, rows, proof):
            require(proof == preview and engine == repo_profile.engine(), "stale_transfer")
            ws["imported"] = {
                "plan": plan,
                "rows": rows,
                "proof": proof,
                "result": digest(result),
                "engine": engine,
            }
    ws.update(
        transfer=result,
        state="draft" if moving else "review",
        lease=None,
        reason="application_unverified",
        next="Capture source operations and review both target generations."
        if moving
        else "Review the transfer result and accept its exact digest before recovery.",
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


def observe_cases(ws, paths, checkpoint, cases, cancelled, learning, *, commit=None):
    """Order independent disposable generations and bound their combined evidence."""
    import time
    from threading import Lock

    from . import repo_driver, repo_evaluate
    from .repo_records import Observation

    run_id = checkpoint["id"]
    combined = checkpoint["combined"]
    roles = repo_evaluate.roles_for(capture=checkpoint["capture"], combined=combined)
    used = 0

    def observation(role, case):
        if cancelled():
            return {"gaps": ["cancelled"]}
        path = paths["target" if role in ("T", "M") else "source"]
        identity = {"schema": "observation/v3", "run": run_id, "side": role, "case": case["id"]}
        try:
            options = {"imported": ws["imported"]} if combined and role in ("T", "M") else {}
            if learning:
                options["learning"] = True
            reading = repo_driver.observe(
                ws["profile"], path, role, case, cancel=cancelled, **options
            )
            return Observation.model_validate({**reading, **identity}).export()
        except (ValueError, TypeError, KeyError, OSError, RecursionError) as exc:
            return {
                **identity,
                "gaps": [str(exc) if isinstance(exc, Denied) else "worker_unavailable"],
            }

    lock = Lock()

    def finish(role):
        nonlocal used
        reading = observation(role, case)
        observed = time.time()
        # Persist on the last validated return, before executor cleanup, yielding,
        # or polling again. Apply the byte budget in stable role order.
        with lock:
            pending[role] = reading, observed
            if len(pending) != len(roles):
                return
            for side in roles:
                record, _ = pending[side]
                used += len(json.dumps(record).encode())
                readings[side] = record if used <= 750000 else {"gaps": ["evidence_budget"]}
            if commit:
                commit(operation, case, readings, {s: pending[s][1] for s in roles})

    for operation, case in cases:
        pending, readings = {}, {}
        with ThreadPoolExecutor(
            max_workers=2 if os.getenv("BISIM_REPO_WORKERS") == "2" else 1
        ) as pool:
            list(pool.map(finish, roles))
        yield operation, case, readings


@reconcile_on_error
def run(store, ws, args, paths, *, parent=None, delivery=None):
    import time

    from . import repo_driver, repo_evaluate, repo_profile

    capture = args["action"] == "capture"
    learning = capture and ws.get("automation", {}).get("learn", False)
    only = args.get("case")
    plan = ws["plan"]
    combined = bool(
        ws["target"]["data"] == "move"
        and transfer_digest(ws)
        and ws["imported"]["plan"]["target"] == "postgres"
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
    else:
        if ws.get("baseline") and not repo_profile.valid_capture(ws):
            repo_profile.invalidate(ws)
        if ws.get("baseline") and ws["state"] == "draft":
            return summary(ws), 0
        require(ws["state"] == "draft", "preview_required")
        repo_profile.validate_scope(plan, ws, learning=learning)
        identity = repo_profile.capture_identity(ws)
    if not capture and not parent and not delivery and ws.get("last"):
        if args["action"] == "resume" and ws["state"] in ("review", "accepted"):
            previous = store.read(ws["last"])
            return public(previous), exit_code(previous)
        revoke_acceptance(ws)
    state = ws["state"]
    lease = reserve(store, ws, args["action"])
    if lease is None:
        return summary(ws), 0
    evidence = {}
    run_id = uid()
    checkpoint = {
        "id": run_id,
        "parent": parent,
        "delivery": delivery,
        "only": only,
        "capture": capture,
        "combined": combined,
        "evidence": evidence,
    }
    deadline = time.time() + 60 * plan["minutes"] if capture else ws["deadline"]

    def cancelled():
        return store.read(ws["id"]).get("lease") != lease or time.time() >= deadline

    def commit(operation, case, readings, observed):
        save_case(
            store, ws, checkpoint, operation, len(cases), case["id"], readings, observed, deadline
        )

    for _ in observe_cases(ws, paths, checkpoint, cases, cancelled, learning, commit=commit):
        if cancelled() or checkpoint.get("late"):
            current = store.read(ws["id"])
            if current.get("lease") != lease:
                return summary(current), 5
            return expire(store, ws)
    if learning:
        from .repo_auto import check_capture, learn

        require(identity == repo_profile.capture_identity(ws), "stale_capture")
        plan = learn(ws, evidence)
    evaluation = repo_evaluate.evaluate(
        plan, evidence, capture=capture, only=only, combined=combined, profile=ws["profile"]
    )
    if learning:
        check_capture(ws, evaluation)
        if evaluation["verdict"] == "pass":
            repo_profile.validate_scope(ws["plan"], ws)
        identity = repo_profile.capture_identity(ws)
    reduction = None
    if args.get("reduce") and only and evaluation["first_difference"] and not combined:

        def reproduce(trimmed):
            observations = {}
            for side in repo_evaluate.roles_for():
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
            return repo_evaluate.evaluate(
                subset, {only: observations}, only=only, profile=ws["profile"]
            )

        reduction = repo_evaluate.minimize(cases[0][1], evaluation["first_difference"], reproduce)
    pins = {side: intake.tree_digest(path) for side, path in paths.items()}
    require(
        pins["source"] == ws["pins"]["source"]
        and pins.get("target") == ws.get("candidate", {}).get("digest", ws["pins"]["target"]),
        "stale_tree",
    )
    if time.time() >= deadline:
        return expire(store, ws)
    ws.pop("checkpoint", None)
    ws.update(lease=None, state=state if parent else "draft" if capture else "review")
    if capture:
        require(identity == repo_profile.capture_identity(ws), "stale_capture")
        report = {**evaluation, "digest": digest(evidence), "identity": identity}
        ws["reason"] = "captured" if report["verdict"] == "pass" else "reference_incomplete"
        if report["verdict"] == "pass":
            ws["baseline"] = report
            ws["digest"] = repo_profile.commitment(ws)
            ws["next"] = "Review source observations and approve the scope digest."
        else:
            ws["digest"] = repo_profile.commitment(ws)
            ws["next"] = "Check the isolated worker, starting state and reference rules."
            if ws.get("automation", {}).get("adjustment") == "try_standard_input":
                ws["next"] = "Review the standard input bindings and capture the source again."
        with store.transaction() as tx:
            tx.save(ws, "capture", "worker")
        return {
            **summary(ws),
            "capture": report,
            "verdict": report["verdict"],
            "coverage": report["coverage"],
        }, exit_code(report)
    active(ws)
    decision = decide(ws, checkpoint, evaluation, reduction=reduction)
    verdict = decision["verdict"]
    ws.update(reason=verdict, next=decision["next"])
    if not parent and not delivery:
        ws["last"] = run_id
        if ws.get("task") and ws["task"]["state"] == "submitted":
            from .repo_agent import feedback

            feedback(ws, decision)
    if (
        parent
        and verdict == "regression"
        and ws.get("last")
        and store.read(ws["last"])["verdict"] == "pass"
    ):
        revoke_acceptance(ws)
        ws.update(reason="disputed", next="Run the full scope to resolve the contradictory replay.")
    if delivery:
        if verdict == "pass":
            ws["delivery"]["retest"] = run_id
            ws["state"] = "accepted"
        else:
            revoke_acceptance(ws)
    with store.transaction() as tx:
        tx.save(ws, "complete", "worker")
        tx.save(decision, "decision", "worker")
    return public(decision), exit_code(decision)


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
            and ws["state"] == "accepted"
            and ws.get("accepted")
            and item["run"] == ws.get("last")
            and args.get("confirm")
            and item["id"] == ws.get("delivery", {}).get("id"),
            "delivery_required",
        )
        active(ws)
        paths = trees(store, ws)
        try:
            valid = item["scope"] == ws["grant"] and item["digest"] == intake.tree_digest(
                Path(item["path"])
            )
        except (OSError, ValueError):
            valid = False
        if not valid:
            revoke_acceptance(ws)
            ws["reason"] = "modified_delivery"
            with store.transaction() as tx:
                tx.save(ws, "modified_delivery", "worker")
            raise Denied("modified_delivery")
        paths["target"] = Path(item["path"])
        return run(store, ws, args, paths, delivery=item["id"])
    require(item["schema"] == "decision/v3", "run_required")
    partial = item["reason"] in ("deadline", "worker_interrupted", "cancelled")
    stale = (
        (not partial and ws.get("grant") != item["scope"])
        or commitment(ws) != item["scope"]
        or ws.get("candidate", {}).get("digest", ws["pins"]["target"]) != item["pins"]["target"]
        or (
            item["verdict"] == "pass"
            and not item.get("parent")
            and (
                ws.get("delivery", {}).get("id") != item["delivery"]
                or ws.get("delivery", {}).get("retest") != item["id"]
                or not ws.get("accepted")
                if item.get("delivery")
                else ws.get("last") != item["id"]
            )
        )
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
                project_verified=False,
                original_verdict=item["verdict"],
                next="Recheck current inputs.",
            )
            result["coverage"]["complete"] = False
        if action == "show":
            return result, 0
        if action == "export":
            with new_output(args["out"]).open("xb") as f:
                f.write(json.dumps(result, indent=2).encode())
            return result, 0
        code = 2 if stale else exit_code(item)
        if not code and (item["case"] or item["parent"] or not item["coverage"]["complete"]):
            code = 2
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
    require(not partial, "full_recheck_required")
    active(ws)
    if action == "replay":
        require(args.get("confirm") and ws["state"] != "running")
        return run(store, ws, args, paths, parent=item["id"])
    if action == "fix":
        require(
            ws["state"] != "running" and any(v["case"] == args["case"] for v in item["violations"]),
            "confirmed_case_required",
        )
        revoke_acceptance(ws)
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
        and item["coverage"]["complete"]
        and not item["case"]
        and (not ws.get("task") or ws["task"]["state"] == "review")
        and ws["state"] in ("review", "accepted"),
        "full_recheck_required",
    )
    from .repo_evaluate import evaluate

    checked = evaluate(
        ws["plan"], item["private"], combined=ws["target"]["data"] == "move", profile=ws["profile"]
    )
    require(
        checked["verdict"] == "pass"
        and checked["checks"] == item["checks"]
        and digest(item["private"]) == item["evidence"],
        "recheck_failed",
    )
    if action == "accept":
        require(args["confirm"] and args["digest"] == item["digest"], "result_digest_required")
        if ws["target"]["data"] == "move":
            ws["transfer_accepted"] = transfer_digest(ws)
            require(ws["transfer_accepted"], "verified_transfer_required")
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
