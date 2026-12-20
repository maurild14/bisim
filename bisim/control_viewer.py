"""Serve the hosted viewer's existing actions from the managed control plane."""

import base64

from .repo_store import Denied, digest, require

# The viewer keeps its finer local states. A waiting job needs a decision, so it is blocked.
STATES = {"waiting": "blocked", "stopped": "cancelled", "completed": "inspected"}


def capabilities(control, token):
    with control._user(token, "read") as (_, _, tenant, _):
        pass
    workers = control.workers(tenant)
    online = [w for w in workers if w["online"] and w["catalog"]]
    if online:
        return {**online[0]["catalog"], "location": "Managed runner", "online": True}
    from .repo_technologies import languages

    return {
        "enabled": False,
        "online": False,
        "providers": [],
        "languages": languages(),
        "location": "Managed runner offline",
        "catalog_revision": "",
        "refreshed_at": 0,
    }


def report(control, token, view, request=None):
    """The public automatic report, with the control plane's state, events and decision."""
    rows = control.events(token, view["id"], 0)["events"]
    base = view["report"] or {}
    state = view["state"]
    local = base.get("state")
    if state in ("completed", "stopped") and local in ("queued", "running", None):
        local = STATES[state]
    elif state in ("queued", "running", "waiting"):
        local = STATES.get(state, state)
    if view["eligibility"] in ("disputed", "expired"):
        local = view["eligibility"]
    stuck = state == "waiting" and view["eligibility"] != "disputed"
    return {
        "schema": "automatic-report/v1",
        "mode": (request or {}).get("mode", "migrate"),
        "language": (request or {}).get("language", ""),
        "starts": 0,
        "attempts": [],
        "interventions": 0,
        "started": view["created"],
        "project_verified": False,
        "repairable": False,
        **base,
        "id": view["id"],
        "state": local,
        "operation": rows[-1]["message"],
        "events": [
            {"seq": r["seq"], "message": r["message"], "at": int(r["at"]), "state": r["state"]}
            for r in rows
        ],
        "revision": view["revision"],
        "reason": (view["reason"] or base.get("reason") or "").replace("_", " "),
        "resumable": stuck,
        "next": {"waiting": "resolve_blocker", "completed": base.get("next", "new_job")}.get(
            state, "wait" if state in ("queued", "running") else "new_job"
        ),
        "eligibility": view["eligibility"],
        "download": view["download"],
    }


def browser(control, token, data):
    action = data["action"]
    if action == "capabilities":
        return capabilities(control, token)
    if action == "recent":
        rows = control.recent(token)["jobs"]
        return {
            "jobs": [
                {"id": r["id"], "mode": r["request"]["mode"], "language": r["request"]["language"]}
                | {"state": report(control, token, r, r["request"])["state"]}
                for r in rows
            ]
        }
    if action == "start":
        request = {k: v for k, v in data.items() if k not in ("action", "key")}
        return report(control, token, control.submit(token, data["key"], request), request)
    if action == "devices":
        return {"devices": []}
    require(
        action in ("status", "download", "stop", "resume", "repair", "cases"), "managed_runner_only"
    )
    view = control.view(token, data["id"])
    if action == "download":
        payload = control.download(token, data["id"], data["revision"])
        return {"zip": base64.b64encode(payload).decode()}
    if action != "status":
        body = {k: v for k, v in data.items() if k not in ("id", "revision")}
        # The viewer sends no command key. The same click on the same revision is one command.
        key = digest([data["id"], data["revision"], body])
        try:
            view = control.command(token, data["id"], key, data["revision"], body)
        except Denied as error:
            require(str(error) != "uncertain_start", "check_provider_usage_then_acknowledge")
            raise
    return report(control, token, view, view["report"])
