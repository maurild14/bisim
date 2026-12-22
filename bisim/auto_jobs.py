"""Durable v1 intents and controller-owned transitions for automatic migrations."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
import time
from contextlib import suppress
from contextvars import copy_context
from pathlib import Path

from . import auto_profiles
from . import repo_intake as intake
from . import repo_technologies as tech
from .control_state import advance_local
from .repo_store import Denied, Store, digest, require, uid, valid

ACTIVE = {"running", "queued"}
LIMIT = 7
REPAIRS = 2
SECONDS = 1800
LEASE = 90
NAMESPACE = "autonomous-v1"


def enabled():
    return os.getenv("BISIM_AUTONOMOUS", "1") == "1"


def event(job, message, state=None):
    if state:
        advance_local(job.get("state"), state)
        job["state"] = state
    job["operation"] = message
    events = job["events"]
    row = {
        "seq": len(events) + 1,
        "message": message,
        "at": int(time.time()),
        "state": job["state"],
    }
    row["chain"] = digest([events[-1]["chain"] if events else job["intent"], row])
    events.append(row)


def authority(job, policy=None):
    """Recheck isolation, reviewed pins, grants and local policy before any effect."""
    intent = job["intent"]
    require(intent["runner"] == os.getenv("BISIM_REPO_ISOLATION", "runsc"), "isolation_changed")
    require(job["grants"][-1] == digest(intent), "grant_changed")
    if intent["runner"] == "desktop" and job.get("inputs"):
        reviewed = os.getenv("BISIM_REVIEWED_PINS", "").split(",")
        require(all(i["pin"] in reviewed for i in job["inputs"].values()), "pin_withdrawn")
    if policy:
        policy(job)


def receipt_id(receipt):
    return digest({k: v for k, v in receipt.items() if k != "revoked"})


def eligibility(job):
    """The one decision every consumer (download, CLI, MCP, CI, viewer) queries."""
    receipt = job.get("receipt")
    if receipt and (receipt["revoked"] or receipt_id(receipt) in job.get("revocations", [])):
        return "revoked"
    if job["state"] == "disputed":
        return "disputed"
    if job["state"] == "expired" or time.time() >= job["expires"] and job["state"] in ACTIVE:
        return "expired"
    if receipt and job["state"] == "verified":
        return "verified"
    if receipt and job["state"] == "matched":
        return "scoped"
    return "blocked"


def unsent(attempt):
    """Reconcile an ambiguous dispatch from durable local evidence. Unknown counts as sent."""
    from .auto_agents import reconcile

    try:
        return reconcile(attempt) == "unsent"
    except Exception:  # noqa: BLE001 - any doubt keeps the attempt blocked
        return False


def next_action(job):
    """One primary action per state. Diagnostics stay separate from downloads."""
    state = job["state"]
    if state in ACTIVE:
        return "wait"
    if eligibility(job) == "verified":
        return "download"
    if any(a["outcome"] == "dispatched" for a in job["attempts"]):
        return "reconcile_start"
    if state == "difference":
        return "review_difference"
    if state in ("blocked", "disputed"):
        return "resolve_blocker"
    return "new_job"


def public(job):
    view = {
        k: v
        for k, v in job.items()
        if k
        in {
            "id",
            "state",
            "mode",
            "language",
            "operation",
            "events",
            "started",
            "starts",
            "attempts",
            "inventory",
            "reason",
            "counts",
            "gaps",
            "findings",
            "receipt",
            "observations",
            "changes",
            "prior_findings",
            "author_starts",
            "expires",
            "interventions",
            "profile",
            "detected_profile",
            "rejected",
            "progress",
            "revocations",
            "repairs",
        }
    }
    # Only an uncertain dispatch blocks. A reservation never dispatched is released on resume.
    pending = any(a["outcome"] == "dispatched" and unsent(a) is False for a in job["attempts"])
    allowed = (
        enabled() and time.time() < job["expires"] and not pending and not job.get("exhausted")
    )
    return dict(
        view,
        schema="automatic-report/v1",
        revision=len(job["events"]),
        project_verified=False,
        resumable=allowed
        and job["state"] in ("blocked", "disputed")
        and job["starts"] < job["intent"].get("limit", LIMIT),
        next=next_action(job),
        repairable=allowed
        and job.get("repairs", 0) < REPAIRS
        and job["mode"] == "compare"
        and job["state"] == "difference"
        and not job["intent"]["local"]
        and job.get("profile") == "typed-library",
        eligibility=eligibility(job),
        download=eligibility(job) == "verified",
        max_starts=job["intent"].get("limit", LIMIT),
    )


def code(report, project=False):
    if report["state"] == "difference":
        return 1
    if report["state"] == "cancelled":
        return 5
    if report.get("eligibility") in ("verified", "scoped") and not project:
        return 0
    return 2


def capabilities(refresh=False):
    from .auto_agents import capabilities as catalog

    agents = catalog(refresh=refresh)
    ready = any(row["state"] == "ready" for row in agents["providers"])
    # Effective, independently supported actions. Inspect and Compare never need a provider.
    actions = {
        "inspect": {"available": True, "reason": "Reads public metadata without running code."},
        "compare": {
            "available": enabled(),
            "reason": "Runs isolated checks without AI." if enabled() else "Disabled by policy.",
        },
        "migrate": {
            "available": enabled() and ready,
            "reason": "Ready." if enabled() and ready else "Connect an authorized agent.",
        },
        "transfer": {"available": False, "reason": "Not available in this release."},
        "rehearse": {"available": False, "reason": "Not available in this release."},
    }
    return dict(
        agents,
        actions=actions,
        languages=tech.languages(),
        enabled=enabled(),
        online=True,
        location="Local runner",
        max_starts=LIMIT,
        profiles=auto_profiles.public(),
        repairs=REPAIRS,
        minutes=30,
    )


def validate_start(data, *, local=False):
    require(
        set(data)
        <= {
            "action",
            "key",
            "mode",
            "source",
            "target",
            "language",
            "settings",
            "export",
            "local",
            "profile",
        }
    )
    require(data.get("profile", "typed-library") in auto_profiles.PROFILES, "unsupported_profile")
    mode = data.get("mode", "migrate")
    require(mode in ("compare", "inspect", "migrate"))
    require(re.fullmatch("[a-zA-Z0-9_-]{16,96}", data["key"]))
    require(type(data.get("export", False)) is bool and type(data.get("local", False)) is bool)
    require(type(data.get("settings", {})) is dict)
    language = tech.canonical(data.get("language"))
    require(not language or language in tech.languages(), "choose_destination_language")
    require(mode != "migrate" or language in tech.languages(), "choose_destination_language")
    require(mode != "compare" or data.get("target"), "target_required")
    roots = []
    for value in (data["source"], data.get("target")):
        if not value and value != data["source"]:
            continue
        require(type(value) is str and value and len(value) <= 4096, "invalid_repository")
        if not (intake.GITHUB.fullmatch(value) or intake.GITHUB_SELECTION.fullmatch(value)):
            require(
                local and data.get("local") and mode != "migrate" and Path(value).is_absolute(),
                "public_github_required",
            )
            roots.append(Path(value).resolve())
        else:
            intake.snapshot(value, Path("."), fetch=False)
    return mode, language, roots


class Jobs:
    def __init__(
        self,
        *,
        namespace=NAMESPACE,
        authorize=None,
        connected=lambda: True,
        policy=None,
        sync=None,
    ):
        self.namespace = namespace
        self.sync = sync
        self.policy = policy
        self.authorize = authorize
        self.connected = connected
        self.store = Store(namespace=namespace)
        with self.store.transaction() as tx:
            tx.db.execute("""CREATE TABLE IF NOT EXISTS automatic_readings_v1(
                job TEXT REFERENCES repo_records(id) ON DELETE CASCADE,
                generation INTEGER, at_ms INTEGER, eligible INTEGER, body TEXT)""")
            tx.db.execute("CREATE INDEX IF NOT EXISTS readings_job ON automatic_readings_v1(job)")
            # One fact per revision, case, side, repetition and attempt. The outbox
            # orders every accepted, duplicate-free fact and every conflict.
            tx.db.execute("""CREATE TABLE IF NOT EXISTS automatic_observations_v1(
                job TEXT REFERENCES repo_records(id) ON DELETE CASCADE,
                revision TEXT, case_id TEXT, side TEXT, repetition TEXT, attempt INTEGER,
                digest TEXT, eligible INTEGER,
                PRIMARY KEY(job, revision, case_id, side, repetition, attempt))""")
            tx.db.execute("""CREATE TABLE IF NOT EXISTS automatic_outbox_v1(
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                job TEXT REFERENCES repo_records(id) ON DELETE CASCADE,
                kind TEXT, body TEXT)""")

    def create(self, data, *, local=False):
        mode, lang, roots = validate_start(data, local=local)
        key = digest(["job/v1", data["key"]])[:32]
        request = digest(data)
        if roots:
            Store(roots, namespace=self.namespace)
            require(
                all(not p.is_relative_to(self.store.root.parent) for p in roots), "private_input"
            )
        with self.store.transaction() as tx:
            exists = tx.db.execute("SELECT 1 FROM repo_records WHERE id=?", (key,)).fetchone()
            if exists:
                job = tx.get(key)
                require(job["request"] == request, "key_conflict")
        if exists:
            return self.status(key)
        require(mode == "inspect" or enabled(), "automatic_starts_disabled")
        resolved = {}
        if mode == "migrate":
            from .auto_agents import resolve

            resolved = resolve(data.get("settings", {}))
        now = int(time.time())
        profile = auto_profiles.PROFILES[data.get("profile", "typed-library")]
        seconds = profile["seconds"]
        intent = {
            "schema": "job-intent/v1",
            "source": data["source"],
            "target": data.get("target"),
            "mode": mode,
            "language": lang,
            "local": bool(roots),
            "export": data.get("export", False),
            "settings": resolved,
            "expires": now + seconds,
            "limit": profile["limit"],
            "runner": os.getenv("BISIM_REPO_ISOLATION", "runsc"),
            "disclosure": "public" if mode == "migrate" else "none",
        }
        if "profile" in data:
            intent["profile"] = data["profile"]
        job = {
            "schema": "automatic-job/v1",
            "id": key,
            "intent": intent,
            "request": request,
            "mode": mode,
            "language": lang,
            "started": now,
            "expires": now + seconds,
            "starts": 0,
            "author_starts": 0,
            "interventions": 0,
            "attempts": [],
            "events": [],
            "observations": 0,
            "generation": 0,
            "step": "pin",
            "grants": [digest(intent)],
        }
        event(job, "Waiting for the runner", "queued")
        with self.store.transaction() as tx:
            if tx.db.execute("SELECT 1 FROM repo_records WHERE id=?", (key,)).fetchone():
                job = tx.get(key)
                require(job["request"] == request, "key_conflict")
            else:
                if self.authorize and mode == "migrate":
                    self.authorize(tx, job)
                tx.save(job, "start")
        return self.status(key)

    def status(self, key, *, download=None):
        job = self.store.read(valid(key))
        state = job["state"]
        if state in ACTIVE and (
            time.time() >= job["expires"]
            or job.get("lease_until", job["events"][-1]["at"] + LEASE) <= time.time()
        ):
            with self.store.transaction() as tx:
                current = tx.get(key)
                if current["version"] == job["version"] and (
                    tx.now >= current["expires"]
                    or current.get("lease_until", current["events"][-1]["at"] + LEASE) <= tx.now
                ):
                    expired = tx.now >= current["expires"]
                    current.update(
                        lease=None,
                        reason="Time limit reached."
                        if expired
                        else "Worker disconnected. Reconcile any unacknowledged start before retrying.",
                    )
                    event(current, current["reason"], "expired" if expired else "blocked")
                    tx.save(current, "fence")
                job = current
        payload = None
        if job["state"] in ("verified", "matched"):
            from .auto_flow import integrity

            try:
                integrity(self.store.folder(key), job)
                with self.store.transaction() as tx:
                    # A contradiction replayed after release revokes the receipt.
                    require(
                        not tx.db.execute(
                            "SELECT 1 FROM automatic_outbox_v1 WHERE job=? AND kind='conflict'",
                            (key,),
                        ).fetchone(),
                        "conflicting_observation",
                    )
                if job["state"] == "verified":
                    payload = (self.store.folder(key) / "delivery.zip").read_bytes()
                    require(
                        hashlib.sha256(payload).hexdigest() == job["receipt"]["artifact_digest"]
                    )
            except (OSError, ValueError, KeyError):
                with self.store.transaction() as tx:
                    current = tx.get(key)
                    if current["version"] == job["version"]:
                        # Revocation is irreversible: restoring bytes never revives it.
                        revoked = current.setdefault("revocations", [])
                        if receipt_id(current["receipt"]) not in revoked:
                            revoked.append(receipt_id(current["receipt"]))
                        current["receipt"].update(revoked=True)
                        event(current, "Evidence changed. Run a fresh comparison.", "disputed")
                        tx.save(current, "revoke")
                    job = current
        if download is not None:
            require(
                len(job["events"]) == download and eligibility(job) == "verified" and payload,
                "download_unavailable",
            )
            return {"zip": base64.b64encode(payload).decode()}
        if state in ACTIVE or job["state"] in ("blocked", "expired", "cancelled", "difference"):
            self.interrupted_readings(job)
        return public(job)

    def interrupted_readings(self, job):
        if job.get("profile") != "typed-library":
            return
        with self.store.transaction() as tx:
            rows = tx.db.execute(
                "SELECT body FROM automatic_readings_v1 WHERE job=? AND eligible=1", (job["id"],)
            ).fetchall()
        job["observations"] = len(rows)
        if job["state"] in ACTIVE or not job.get("ledger") or job.get("findings"):
            return
        from .auto_library import _finding

        expected = {digest(r["args"]): r for r in job["ledger"]["rows"]}
        repeated = {}
        for row in rows:
            item = json.loads(row[0])
            case = expected.get(item["case"])
            if (
                not case
                or item["side"] not in ("candidate", "delivery")
                or item.get("candidate") != job.get("candidate", {}).get("digest")
            ):
                continue
            if "reading" not in item or item["result"] == digest(case["expected"]):
                continue
            group = (item["side"], item["case"], item["result"], item["batch"])
            repeated.setdefault(group, set()).add(item["generation"])
            if len(repeated[group]) == 2:
                job["findings"] = [_finding(case, item["reading"])]
                job["gaps"] = job.get("gaps", []) + ["interrupted_comparison"]
                break

    def change(self, data):
        key = valid(data["id"])
        action = data["action"]
        require(action in ("resume", "stop", "repair", "cases") and type(data["revision"]) is int)
        job = self.store.read(key)
        if job.get("last_action") == digest(data):
            return self.status(key)
        require(len(job["events"]) == data["revision"], "stale_revision")
        if action == "cases":
            # Added cases create a new revision. Every earlier row and failure is retained.
            from .auto_library_probes import proposed

            require(
                job.get("profile") == "typed-library"
                and job.get("ledger")
                and job.get("candidate")
                and job["state"] in ("matched", "difference", "verified", "blocked"),
                "custom_cases_unavailable",
            )
            list(proposed(data.get("cases")))
            authority(job, self.policy)
            if "receipt" in job:
                job.setdefault("superseded", []).append(job.pop("receipt"))
            if job.get("findings"):
                job.setdefault("prior_findings", []).append(job["findings"])
            job.update(custom_cases=data["cases"], step="cases", exhausted=False)
            job.pop("reason", None)
            job.pop("lease_until", None)
            job["interventions"] += 1
            event(job, "Waiting for the runner", "queued")
        elif action == "stop":
            require(job["state"] in ACTIVE, "already_stopped")
            job.update(
                lease=None, reason="Stopped. A pending provider request may still be billed."
            )
            event(job, job["reason"], "cancelled")
        else:
            if action == "resume" and data.get("acknowledge") is True:
                # The owner accepts an uncertain dispatch as spent: it stays counted and
                # unverified, and the acknowledgement is a recorded intervention.
                for attempt in job["attempts"]:
                    if attempt["outcome"] == "dispatched" and not unsent(attempt):
                        attempt.update(outcome="uncertain", acknowledged=int(time.time()))
            require(
                public(job)["repairable" if action == "repair" else "resumable"], "cannot_resume"
            )
            if action == "repair":
                from .auto_agents import resolve

                require(type(data.get("export", False)) is bool)
                job["mode"] = "migrate"
                job["intent"].update(
                    settings=resolve(data.get("settings", {})),
                    disclosure="public",
                    export=data.get("export", False),
                    mode="migrate",
                )
                job["grants"].append(digest(job["intent"]))
                job["step"] = "review"
            authority(job, self.policy)
            from .auto_flow import release

            for attempt in job["attempts"]:
                if attempt["outcome"] == "dispatched" and unsent(attempt):
                    # Durable evidence proves the client never started: no provider call.
                    attempt.update(outcome="reserved", reconciled="unsent")
                if attempt["outcome"] == "reserved":
                    release(job, attempt)
            if action == "resume" and "profile" in data:
                # Rebinding the detected profile changes the budget: a new grant.
                profile = data["profile"]
                require(
                    profile == job.get("detected_profile") and profile in auto_profiles.PROFILES,
                    "profile_changed",
                )
                limits = auto_profiles.PROFILES[profile]
                job["intent"].update(profile=profile, limit=limits["limit"])
                job["expires"] = job["intent"]["expires"] = int(time.time()) + limits["seconds"]
                job["grants"].append(digest(job["intent"]))
                job["step"] = "prepare"
            if action == "resume" and "settings" in data:
                # Refreshed selections are a material change: a new grant, never a silent swap.
                from .auto_agents import resolve

                job["intent"]["settings"] = resolve(data["settings"])
                job["grants"].append(digest(job["intent"]))
            if job["state"] == "disputed":
                # A fresh run supersedes, never restores, the revoked receipt.
                if "receipt" in job:
                    job.setdefault("superseded", []).append(job.pop("receipt"))
                job.pop("result", None)
                job["step"] = "compare" if job.get("ledger") and job.get("candidate") else "pin"
                job["recheck"] = job["step"] == "compare"
            job["interventions"] += 1
            job.pop("reason", None)
            job.pop("lease_until", None)
            event(job, "Waiting for the runner", "queued")
        job["last_action"] = digest(data)
        with self.store.transaction() as tx:
            if self.authorize and action == "repair":
                self.authorize(tx, job)
            tx.save(job, action)
        return self.status(key)

    def run(self, key):
        from .auto_flow import Workflow

        lease = uid()
        with self.store.transaction() as tx:
            job = tx.get(key)
            if job["state"] != "queued":
                return
            job.update(lease=lease, lease_until=tx.now + LEASE, generation=job["generation"] + 1)
            event(job, "Runner connected", "running")
            tx.save(job, "claim", "worker")
        flow = Workflow(
            self.store, job, connected=self.connected, policy=self.policy, sync=self.sync
        )
        done = threading.Event()

        def renew():
            while not done.wait(20):
                if not flow.renew():
                    return

        thread = threading.Thread(target=renew, daemon=True)
        thread.start()
        try:
            flow.execute()
        except KeyboardInterrupt:
            flow.block("Interrupted. Check pending starts before continuing.")
            raise
        except Exception as exc:  # noqa: BLE001 - never send untrusted diagnostics across the boundary.
            from .auto_agents import AgentError

            safe = "The runner could not complete this operation. Check the worker installation."
            # Runner-local diagnostics in the job's private folder. Never sent or reported.
            import traceback

            log_path = self.store.folder(job["id"]) / "worker-errors.log"
            with suppress(OSError), log_path.open("a") as log:
                log.write("".join(traceback.format_exception(exc))[-8192:] + "\n")
            if isinstance(exc, AgentError):
                safe = str(exc)
            elif isinstance(exc, (Denied, intake._Refusal)) and re.fullmatch(
                "[a-z0-9_]{3,80}", str(exc)
            ):
                safe = str(exc).replace("_", " ").capitalize() + "."
            flow.block(safe)
        finally:
            done.set()
            thread.join()

    def request(self, data, *, local=False, background=True):
        require(type(data) is dict)
        action = data["action"]
        if action == "capabilities":
            return capabilities(data.get("refresh") is True)
        if action == "recent":
            return {
                "jobs": [
                    {k: r[k] for k in ("id", "mode", "language", "state")}
                    for key in self.store.recent()
                    for r in [self.status(key)]
                ]
            }
        if action in ("status", "download"):
            if action == "download":
                require(type(data["revision"]) is int)
            return self.status(
                data["id"], download=data["revision"] if action == "download" else None
            )
        result = self.create(data, local=local) if action == "start" else self.change(data)
        if result["state"] == "queued":
            if background:
                threading.Thread(
                    target=copy_context().run, args=(self.run, result["id"]), daemon=True
                ).start()
            else:
                self.run(result["id"])
                return self.status(result["id"])
        return result
