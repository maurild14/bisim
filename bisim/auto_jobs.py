"""Durable v1 intents and controller-owned transitions for automatic migrations."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

from . import repo_intake as intake
from . import repo_technologies as tech
from .repo_store import Denied, Store, digest, require, uid, valid

ACTIVE = {"running", "queued"}
LIMIT = 7
SECONDS = 1800
LEASE = 90
NAMESPACE = "autonomous-v1"


def enabled():
    return os.getenv("BISIM_AUTONOMOUS", "1") == "1"


def event(job, message, state=None):
    if state:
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
            "progress",
        }
    }
    pending = any(a["outcome"] == "reserved" for a in job["attempts"])
    allowed = (
        enabled() and time.time() < job["expires"] and not pending and not job.get("exhausted")
    )
    return dict(
        view,
        schema="automatic-report/v1",
        revision=len(job["events"]),
        project_verified=False,
        resumable=allowed and job["state"] == "blocked" and job["starts"] < LIMIT,
        repairable=allowed
        and job["mode"] == "compare"
        and job["state"] == "difference"
        and not job["intent"]["local"]
        and job.get("profile") == "typed-library",
        download=job["state"] == "verified",
        max_starts=LIMIT,
    )


def code(report, project=False):
    if report["state"] == "difference":
        return 1
    if report["state"] == "cancelled":
        return 5
    if report["state"] in ("verified", "matched") and not project:
        return 0
    return 2


def capabilities(refresh=False):
    from .auto_agents import capabilities as catalog

    return dict(
        catalog(refresh=refresh),
        languages=tech.languages(),
        enabled=enabled(),
        online=True,
        location="Local runner",
        max_starts=LIMIT,
        repairs=2,
        minutes=30,
    )


def validate_start(data, *, local=False):
    require(
        set(data)
        <= {"action", "key", "mode", "source", "target", "language", "settings", "export", "local"}
    )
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
    def __init__(self, *, namespace=NAMESPACE, authorize=None, connected=lambda: True):
        self.namespace = namespace
        self.authorize = authorize
        self.connected = connected
        self.store = Store(namespace=namespace)
        with self.store.transaction() as tx:
            tx.db.execute("""CREATE TABLE IF NOT EXISTS automatic_readings_v1(
                job TEXT REFERENCES repo_records(id) ON DELETE CASCADE,
                generation INTEGER, at_ms INTEGER, eligible INTEGER, body TEXT)""")
            tx.db.execute("CREATE INDEX IF NOT EXISTS readings_job ON automatic_readings_v1(job)")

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
        intent = {
            "schema": "job-intent/v1",
            "source": data["source"],
            "target": data.get("target"),
            "mode": mode,
            "language": lang,
            "local": bool(roots),
            "export": data.get("export", False),
            "settings": resolved,
            "expires": now + SECONDS,
            "limit": LIMIT,
            "runner": os.getenv("BISIM_REPO_ISOLATION", "runsc"),
            "disclosure": "public" if mode == "migrate" else "none",
        }
        job = {
            "schema": "automatic-job/v1",
            "id": key,
            "intent": intent,
            "request": request,
            "mode": mode,
            "language": lang,
            "started": now,
            "expires": now + SECONDS,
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
                if job["state"] == "verified":
                    payload = (self.store.folder(key) / "delivery.zip").read_bytes()
                    require(
                        hashlib.sha256(payload).hexdigest() == job["receipt"]["artifact_digest"]
                    )
            except (OSError, ValueError, KeyError):
                with self.store.transaction() as tx:
                    current = tx.get(key)
                    if current["version"] == job["version"]:
                        current["receipt"].update(revoked=True)
                        event(current, "Evidence changed. Run a fresh comparison.", "disputed")
                        tx.save(current, "revoke")
                    job = current
        if download is not None:
            require(
                len(job["events"]) == download and job["state"] == "verified" and payload,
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
        require(action in ("resume", "stop", "repair") and type(data["revision"]) is int)
        job = self.store.read(key)
        if job.get("last_action") == digest(data):
            return self.status(key)
        require(len(job["events"]) == data["revision"], "stale_revision")
        if action == "stop":
            require(job["state"] in ACTIVE, "already_stopped")
            job.update(
                lease=None, reason="Stopped. A pending provider request may still be billed."
            )
            event(job, job["reason"], "cancelled")
        else:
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
        flow = Workflow(self.store, job, connected=self.connected)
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
                threading.Thread(target=self.run, args=(result["id"],), daemon=True).start()
            else:
                self.run(result["id"])
                return self.status(result["id"])
        return result
