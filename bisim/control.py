"""Managed control plane. PostgreSQL owns decisions, observations, budgets and grants.

Callers hold opaque tokens. Every effect rechecks the grant, the worker and the lease inside
one transaction, under a role that only sees the tenant named by that transaction.
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import secrets
from contextlib import contextmanager
from pathlib import Path

from . import auto_profiles
from .control_objects import CHUNK, OBJECT_LIMIT, Transfers
from .control_state import LIFECYCLE, advance
from .repo_intake import snapshot
from .repo_store import Denied, digest, require, uid, valid

COST_WINDOW = 7 * 86400
LEASE = 60
DELIVERIES = 3
QUEUE_AGE_ALERT = 600
ACTIVE = ("queued", "running", "waiting")
CHARGE_STATES = ("reserved", "dispatched", "settled", "released", "uncertain")


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()


def token_for(kind, tenant, key):
    """An opaque bearer token and the only value the service stores for it."""
    secret = secrets.token_hex(32)
    return f"{kind}.{tenant}.{key}.{secret}", fingerprint(secret)


def _token(value, kind):
    match = re.fullmatch(
        r"([uw])\.([a-z0-9-]{1,40})\.([0-9a-f]{32})\.([0-9a-f]{64})", str(value or "")
    )
    require(match and match[1] == kind, "sign_in" if kind == "u" else "invalid_worker")
    return match[2], match[3], fingerprint(match[4])


def _row(db, sql, args=()):
    from psycopg.rows import dict_row

    return db.cursor(row_factory=dict_row).execute(sql, args).fetchone()


def _rows(db, sql, args=()):
    from psycopg.rows import dict_row

    return db.cursor(row_factory=dict_row).execute(sql, args).fetchall()


def _needs(request):
    """Queue requirements for a validated request."""
    if request["mode"] != "migrate":
        return request["mode"], [], 0
    settings = request.get("settings", {})
    rows = [settings, *settings.get("roles", {}).values()]
    providers = sorted({r["provider"] for r in rows if r.get("provider")})
    limit = auto_profiles.PROFILES[request.get("profile", "typed-library")]["limit"]
    return "migrate", providers, limit


class Control(Transfers):
    def __init__(self, dsn, objects, *, size=8):
        self.dsn, self.objects = dsn, objects
        self.offset = 0  # Lab clock shift. Database time is the only authority.
        self.pool = queue.LifoQueue()
        for _ in range(size):
            self.pool.put(None)

    def close(self):
        while not self.pool.empty():
            if db := self.pool.get_nowait():
                db.close()

    # ---- Transactions and authority -----------------------------------------------------

    @contextmanager
    def _transaction(self, tenant=None):
        import psycopg

        try:
            db = self.pool.get(timeout=20)
        except queue.Empty:
            raise Denied("busy") from None
        try:
            if db is None or db.closed:
                db = psycopg.connect(self.dsn, autocommit=True, connect_timeout=4)
                db.execute("SET search_path TO bisim_control")
                db.execute("SET statement_timeout TO 10000")
            with db.transaction():
                self._role(db, tenant)
                now = db.execute("SELECT extract(epoch FROM clock_timestamp())").fetchone()[0]
                yield db, float(now) + self.offset
        finally:
            if db is not None and db.broken:
                db.close()
                db = None
            self.pool.put(db)

    @staticmethod
    def _role(db, tenant):
        db.execute("SET LOCAL ROLE " + ("bisim_app" if tenant else "bisim_scheduler"))
        db.execute("SELECT set_config('bisim.tenant', %s, true)", (tenant or "",))

    @contextmanager
    def _user(self, token, scope):
        tenant, key, secret = _token(token, "u")
        with self._transaction(tenant) as (db, now):
            grant = _row(db, "SELECT * FROM access_grants WHERE id=%s", (key,))
            require(
                grant
                and secrets.compare_digest(grant["verifier"], secret)
                and grant["revoked"] is None
                and grant["expires"] > now,
                "sign_in",
            )
            require(scope in grant["scopes"], "not_authorized")
            yield db, now, tenant, grant

    @staticmethod
    def _worker(db, token, now):
        _, key, secret = _token(token, "w")
        worker = _row(db, "SELECT * FROM workers WHERE id=%s", (key,))
        require(
            worker
            and secrets.compare_digest(worker["verifier"], secret)
            and worker["revoked"] is None
            and worker["expires"] > now,
            "invalid_worker",
        )
        return worker

    @contextmanager
    def _leased(self, token, fence):
        """Recheck worker, lease, generation, grant and source before any worker effect."""
        with self._transaction() as (db, now):
            worker = self._worker(db, token, now)
            require(type(fence) is dict and type(fence.get("tenant")) is str, "lease_lost")
            tenant = fence["tenant"]
            require(worker["tenant"] in (None, tenant), "lease_lost")
            self._role(db, tenant)
            job = _row(db, "SELECT * FROM jobs WHERE id=%s FOR UPDATE", (valid(fence.get("job")),))
            require(
                job
                and job["state"] == "running"
                and job["worker"] == worker["id"]
                and job["generation"] == fence.get("generation")
                and secrets.compare_digest(job["lease"], str(fence.get("lease")))
                and job["lease_until"] > now,
                "lease_lost",
            )
            require(job["deadline"] > now, "time_limit")
            self._authorized(db, job, now)
            yield db, now, job

    def _authorized(self, db, job, now):
        grant = _row(
            db, "SELECT expires,revoked FROM access_grants WHERE id=%s", (job["grant_id"],)
        )
        require(grant and grant["revoked"] is None and grant["expires"] > now, "grant_expired")
        return self._repository(db, job["request"], now) if job["request"].get("private") else None

    @staticmethod
    def _repository(db, request, now):
        found = []
        for side in ("source", "target"):
            if value := request.get(side):
                project = snapshot(value, Path("."), fetch=False)["project"]
                row = _row(
                    db,
                    "SELECT project,installation FROM repositories WHERE lower(project)=lower(%s)"
                    " AND expires>%s",
                    (project, now),
                )
                require(row, "repository_not_authorized")
                found.append(row)
        # One short-lived installation token covers one repository.
        require(all(r == found[0] for r in found), "one_private_repository")
        return found[0]

    # ---- State --------------------------------------------------------------------------

    def _event(self, db, job, now, kind, message, *, state=None, source=None, **fields):
        """Append one decision and its outbox row. The caller holds the job row lock."""
        if source and _row(
            db, "SELECT 1 FROM events WHERE job=%s AND source=%s", (job["id"], source)
        ):
            return
        job["state"] = advance(job["state"], state or job["state"])
        job["revision"] += 1
        job.update(fields)
        names = ["state", "revision", *fields]
        values = [json.dumps(job[n]) if type(job[n]) is dict else job[n] for n in names]
        db.execute(
            "UPDATE jobs SET " + ",".join(n + "=%s" for n in names) + " WHERE id=%s",
            (*values, job["id"]),
        )
        db.execute(
            "INSERT INTO events VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                *(job["tenant"], job["id"], job["revision"], now, kind, job["state"]),
                *(json.dumps({"message": message}), source),
            ),
        )
        if state:
            self._publish(db, job, now)

    @staticmethod
    def _publish(db, job, now):
        db.execute(
            "INSERT INTO outbox(tenant,job,kind,at) VALUES(%s,%s,%s,%s)",
            (job["tenant"], job["id"], job["state"], now),
        )

    @staticmethod
    def _view(job):
        keys = ("id", "state", "finding", "eligibility", "reason", "revision", "report", "trace")
        verified = job["state"] == "completed" and job["eligibility"] == "verified"
        return {k: job[k] for k in keys} | {
            "schema": "managed-job/v1",
            "created": job["created"],
            "max_starts": job["max_starts"],
            "download": verified and bool(job["bundle"]),
        }

    @staticmethod
    def _job(db, key, *, lock=False):
        sql = "SELECT * FROM jobs WHERE id=%s" + (" FOR UPDATE" if lock else "")
        job = _row(db, sql, (valid(key),))
        require(job, "record_unavailable")
        return job

    # ---- People -------------------------------------------------------------------------

    def submit(self, token, key, request):
        """Accept one intent. The same key returns the same job or a conflict."""
        from .auto_jobs import enabled, validate_start

        require(type(request) is dict and "local" not in request, "invalid_input")
        require(re.fullmatch("[a-zA-Z0-9_-]{16,96}", str(key)), "invalid_input")
        private = request.get("private", False)
        require(type(private) is bool, "invalid_input")
        with self._user(token, "start") as (db, now, tenant, grant):
            # The worker derives the same job identity from this key.
            inner = digest([tenant, key])
            start = {k: v for k, v in request.items() if k != "private"}
            mode, _, _ = validate_start({**start, "action": "start", "key": inner})
            job_id = digest(["job/v1", inner])[:32]
            db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (tenant,))
            prior = _row(db, "SELECT * FROM jobs WHERE id=%s", (job_id,))
            if prior:
                require(prior["request_digest"] == digest(request), "key_conflict")
                return self._view(prior)
            require(mode == "inspect" or enabled(), "automatic_starts_disabled")
            require(not (private and mode == "migrate"), "private_code_disclosure")
            if private:
                self._repository(db, request, now)
            limits = _row(db, "SELECT * FROM tenants")
            require(not limits["disabled"], "tenant_disabled")
            waiting = db.execute("SELECT count(*) FROM jobs WHERE state='queued'").fetchone()[0]
            require(waiting < limits["max_queued"], "queue_full")
            request_digest, request = digest(request), {**request, "mode": mode, "key": inner}
            capability, providers, starts = _needs(request)
            job = {
                "tenant": tenant,
                "id": job_id,
                "grant_id": grant["id"],
                "request_digest": request_digest,
                "request": json.dumps(request),
                "runtime": os.getenv("BISIM_REPO_ISOLATION", "runsc"),
                "capability": capability,
                "providers": providers,
                "state": "queued",
                "revision": 1,
                "max_starts": starts,
                "created": now,
                "queued": now,
                # A queued job waits at most a day. Claiming starts the profile's wall limit.
                "deadline": now + 86400,
                "trace": f"00-{secrets.token_hex(16)}-{secrets.token_hex(8)}-01",
            }
            db.execute(
                f"INSERT INTO jobs({','.join(job)}) VALUES({','.join(['%s'] * len(job))})",
                tuple(job.values()),
            )
            db.execute(
                "INSERT INTO events VALUES(%s,%s,1,%s,'submit','queued',%s,NULL)",
                (tenant, job_id, now, json.dumps({"message": "Waiting for a worker"})),
            )
            self._publish(db, job, now)
            return self._view(self._job(db, job_id))

    def view(self, token, key):
        with self._user(token, "read") as (db, _, _, _):
            return self._view(self._job(db, key))

    def recent(self, token):
        with self._user(token, "read") as (db, _, _, _):
            rows = _rows(db, "SELECT * FROM jobs ORDER BY created DESC LIMIT 24")
            return {"jobs": [self._view(r) | {"request": r["request"]} for r in rows]}

    def events(self, token, key, after, limit=200):
        require(type(after) is int and after >= 0, "invalid_cursor")
        with self._user(token, "read") as (db, _, _, _):
            self._job(db, key)
            rows = _rows(
                db,
                "SELECT seq,at,kind,state,body FROM events WHERE job=%s AND seq>%s"
                " ORDER BY seq LIMIT %s",
                (key, after, limit),
            )
            found = [{**r.pop("body"), **r} for r in rows]
            return {"events": found, "cursor": found[-1]["seq"] if found else after}

    def command(self, token, key, command_key, expected, body):
        require(type(body) is dict and type(expected) is int, "invalid_input")
        require(re.fullmatch("[a-zA-Z0-9_-]{16,96}", str(command_key)), "invalid_input")
        action = body.get("action")
        require(action in ("stop", "resume", "repair", "cases", "revoke"), "invalid_action")
        with self._user(token, "operate") as (db, now, _, grant):
            job = self._job(db, key, lock=True)
            request = digest([expected, body])
            prior = _row(
                db, "SELECT digest FROM commands WHERE job=%s AND key=%s", (key, command_key)
            )
            if prior:
                require(prior["digest"] == request, "key_conflict")
                return self._view(job)
            require(job["revision"] == expected, "stale_revision")
            if action == "stop":
                require(job["state"] in ACTIVE, "already_stopped")
                self._close_charges(db, job)
                self._event(
                    *(db, job, now, "stop", "Stopped by the owner"),
                    state="stopped",
                    lease=None,
                    finished=now,
                    reason="cancelled",
                )
            elif action == "revoke":
                require(job["eligibility"] in ("verified", "scoped"), "nothing_to_revoke")
                self._event(
                    *(db, job, now, "revoke", "The owner revoked this result"),
                    eligibility="revoked",
                )
            else:
                self._continue(db, job, now, body, grant)
            db.execute(
                "INSERT INTO commands VALUES(%s,%s,%s,%s,%s)",
                (job["tenant"], key, command_key, request, job["revision"]),
            )
            return self._view(job)

    def _continue(self, db, job, now, body, grant):
        from .auto_jobs import enabled

        action = body["action"]
        require(job["eligibility"] != "revoked", "receipt_revoked")
        states = ("waiting",) if action == "resume" else ("waiting", "completed")
        require(job["state"] in states, "cannot_resume")
        require(job["request"]["mode"] == "inspect" or enabled(), "automatic_starts_disabled")
        require(action != "repair" or not job["request"].get("private"), "private_code_disclosure")
        require("start" in grant["scopes"], "not_authorized")
        extra = self._effective(db, job, now, body)
        pending = self._uncertain(db, job)
        require(not pending or body.get("acknowledge") is True, "uncertain_start")
        # The owner accepts the uncertain start as spent. It stays counted.
        db.execute(
            "UPDATE charges SET acknowledged=%s WHERE job=%s AND state='uncertain'"
            " AND acknowledged IS NULL",
            (now, job["id"]),
        )
        self._event(
            *(db, job, now, action, "Waiting for a worker"),
            state="queued",
            command=body,
            queued=now,
            reason=None,
            deliveries=0,
            eligibility="blocked",
            grant_id=grant["id"],
            **{"finished": None, "deadline": now + 86400, **extra},
        )

    @staticmethod
    def _effective(db, job, now, body):
        """Refuse an action the worker could not perform, before the current result changes.

        Returns the queue requirements that the owner's choices alter.
        """
        from .auto_library_probes import proposed

        action, report = body["action"], job["report"] or {}
        if job["checkpoint"] or action != "resume":
            live = _row(
                db,
                "SELECT 1 FROM artifacts WHERE job=%s AND digest=%s AND complete AND expires>%s",
                (job["id"], job["checkpoint"], now),
            )
            require(live, "working_copy_expired")
        if action == "cases":
            require(
                report.get("profile") == "typed-library"
                and report.get("counts")
                and report.get("state") in ("matched", "difference", "verified", "blocked"),
                "custom_cases_unavailable",
            )
            list(proposed(body.get("cases")))
            return {}
        request = job["request"]
        if action == "repair":
            require(report.get("repairable") is True, "cannot_resume")
            request = {**request, "mode": "migrate", "settings": body.get("settings", {})}
        elif "settings" in body or "profile" in body:
            if "profile" in body:
                profile = body["profile"]
                require(
                    profile in auto_profiles.PROFILES and profile == report.get("detected_profile"),
                    "profile_changed",
                )
                request = {**request, "profile": profile}
            request = {**request, "settings": body.get("settings", request.get("settings", {}))}
        else:
            return {}
        settings = request["settings"]
        require(
            type(settings) is dict
            and type(settings.get("roles", {})) is dict
            and all(type(r) is dict for r in settings.get("roles", {}).values()),
            "invalid_input",
        )
        capability, providers, starts = _needs(request)
        return {
            "request": request,
            "capability": capability,
            "providers": providers,
            "max_starts": starts,
        }

    def download(self, token, key, revision):
        with self._user(token, "read") as (db, now, tenant, _):
            job = self._job(db, key)
            require(job["revision"] == revision, "stale_revision")
            require(self._view(job)["download"], "download_unavailable")
            item = _row(
                db,
                "SELECT chunks FROM artifacts WHERE job=%s AND digest=%s AND complete"
                " AND expires>%s",
                (key, job["bundle"], now),
            )
            require(item, "download_unavailable")
        return self.objects.read(tenant, job["bundle"], item["chunks"])

    # ---- Workers ------------------------------------------------------------------------

    def claim(self, token, engine=None, catalog=None):
        """Start-time fair queuing: the tenant with the smallest start tag runs next."""
        for _ in range(16):
            with self._transaction() as (db, now):
                worker = self._worker(db, token, now)
                worker["engine"] = engine or worker["engine"]
                db.execute(
                    "UPDATE workers SET last_seen=%s, engine=%s, catalog=coalesce(%s,catalog)"
                    " WHERE id=%s",
                    (now, worker["engine"], catalog and json.dumps(catalog), worker["id"]),
                )
                # ponytail: one global claim lock. Use a lock per runtime if claims contend.
                db.execute("SELECT pg_advisory_xact_lock(7205)")
                row = _row(
                    db,
                    """SELECT t.tenant, t.weight, j.id, greatest(t.vtime, c.v) AS tag
                       FROM tenants t CROSS JOIN fair_clock c CROSS JOIN LATERAL (
                         SELECT id FROM jobs WHERE tenant=t.tenant AND state='queued'
                           AND runtime = ANY(%s) AND capability = ANY(%s) AND providers <@ %s
                           AND (engine IS NULL OR engine=%s) ORDER BY queued, id LIMIT 1) j
                       WHERE NOT t.disabled AND (%s::text IS NULL OR t.tenant=%s)
                         AND (SELECT count(*) FROM jobs r WHERE r.tenant=t.tenant
                              AND r.state='running') < t.max_running
                       ORDER BY tag, t.tenant LIMIT 1""",
                    (
                        *(worker["runtimes"], worker["capabilities"], worker["providers"]),
                        *(worker["engine"], worker["tenant"], worker["tenant"]),
                    ),
                )
                if not row:
                    return None
                self._role(db, row["tenant"])
                job = self._job(db, row["id"], lock=True)
                if job["state"] != "queued":
                    continue
                try:
                    installation = self._authorized(db, job, now)
                except Denied as error:
                    self._wait(db, job, now, str(error))
                    continue
                lease = self._lease(db, job, worker, now, installation)
                self._role(db, None)
                db.execute(
                    "UPDATE tenants SET vtime=%s WHERE tenant=%s",
                    (row["tag"] + 1 / row["weight"], row["tenant"]),
                )
                db.execute("UPDATE fair_clock SET v=%s", (row["tag"],))
                return lease
        return None

    def _lease(self, db, job, worker, now, installation):
        profile = auto_profiles.PROFILES[job["request"].get("profile", "typed-library")]
        lease = uid()
        fields = {
            "worker": worker["id"],
            "lease": lease,
            "lease_until": now + LEASE,
            "generation": job["generation"] + 1,
            "deliveries": job["deliveries"] + 1,
            "engine": job["engine"] or worker["engine"],
            "first_run": job["first_run"] or now,
        }
        if job["deliveries"] == 0:
            fields["deadline"] = now + profile["seconds"]
        self._event(
            *(db, job, now, "claim", "A worker started this job"), state="running", **fields
        )
        charges = _rows(db, "SELECT state,body FROM charges WHERE job=%s ORDER BY at", (job["id"],))
        keys = ("id", "tenant", "generation", "request", "command", "checkpoint", "deadline")
        return {k: job[k] for k in (*keys, "trace")} | {
            # Clocks may differ between hosts, so the worker receives a duration.
            "remaining": job["deadline"] - now,
            "charges": [{**c["body"], "state": c["state"]} for c in charges],
            "installation": installation,
            "fence": {
                "tenant": job["tenant"],
                "job": job["id"],
                "generation": job["generation"],
                "lease": lease,
            },
        }

    def sync(self, token, fence, *, events=(), observations=(), charges=(), report=None):
        """Commit a whole batch and renew the lease, or commit nothing."""
        with self._leased(token, fence) as (db, now, job):
            for charge in charges:
                self._charge(db, job, now, charge)
            for row in observations:
                self._observe(db, job, now, row)
            for row in events:
                source = f"{job['generation']}:{row['source']}"
                self._event(db, job, now, "progress", str(row["message"])[:400], source=source)
            if report is not None:
                db.execute("UPDATE jobs SET report=%s WHERE id=%s", (json.dumps(report), job["id"]))
            until = min(now + LEASE, job["deadline"])
            db.execute("UPDATE jobs SET lease_until=%s WHERE id=%s", (until, job["id"]))
            return {"lease_seconds": until - now}

    def _observe(self, db, job, now, row):
        fact, value = str(row["fact"])[:400], str(row["digest"])[:128]
        done = db.execute(
            "INSERT INTO observations VALUES(%s,%s,%s,%s,%s,true) ON CONFLICT DO NOTHING",
            (job["tenant"], job["id"], fact, value, job["generation"]),
        )
        if done.rowcount:
            return
        prior = _row(
            db, "SELECT digest FROM observations WHERE job=%s AND fact=%s", (job["id"], fact)
        )
        if prior["digest"] != value:
            self._event(
                *(db, job, now, "conflict", "Two results disagree for one observation"),
                source="conflict",
            )

    def _charge(self, db, job, now, charge):
        state, key = charge.get("state"), str(charge.get("id"))
        require(state in CHARGE_STATES and re.fullmatch("[0-9a-f]{64}", key), "invalid_charge")
        prior = _row(db, "SELECT * FROM charges WHERE job=%s AND attempt=%s", (job["id"], key))
        was = prior and prior["state"]
        mine = prior and prior["generation"] == job["generation"]
        if was == state and mine or state == "released" and not prior:
            return
        body = json.dumps({k: v for k, v in charge.items() if k not in ("state", "cost")})
        if state == "reserved":
            require(was in (None, "released"), "duplicate_dispatch")
            # Submissions and reservations of one tenant share this lock.
            db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (job["tenant"],))
            used, today = db.execute(
                "SELECT count(*) FILTER (WHERE job=%s), count(*) FILTER (WHERE at>%s)"
                " FROM charges WHERE state<>'released'",
                (job["id"], now - 86400),
            ).fetchone()
            limit = _row(db, "SELECT max_daily_starts FROM tenants")["max_daily_starts"]
            require(used < job["max_starts"], "start_limit")
            require(today < limit, "daily_start_limit")
            db.execute(
                "INSERT INTO charges VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (tenant,job,attempt)"
                " DO UPDATE SET state=excluded.state,generation=excluded.generation,at=excluded.at",
                (job["tenant"], job["id"], key, state, job["generation"], now, body),
            )
            return
        require(prior, "reservation_required")
        unsent = charge.get("reconciled") == "unsent"
        legal = {
            "dispatched": ("reserved",),
            "settled": ("dispatched",),
            "uncertain": ("dispatched",),
            # A dispatched start is released only with the worker's proof of no launch.
            "released": ("reserved", "dispatched") if unsent else ("reserved",),
        }[state]
        require(mine and was in legal, "duplicate_dispatch")
        db.execute(
            "UPDATE charges SET state=%s, body=body||%s::jsonb, cost=%s"
            " WHERE job=%s AND attempt=%s",
            (state, body, charge.get("cost"), job["id"], key),
        )

    @staticmethod
    def _close_charges(db, job):
        """Without a live worker a reservation was never sent and a dispatch is uncertain."""
        db.execute(
            "UPDATE charges SET state=CASE state WHEN 'reserved' THEN 'released'"
            " ELSE 'uncertain' END WHERE job=%s AND state IN ('reserved','dispatched')",
            (job["id"],),
        )

    @staticmethod
    def _uncertain(db, job):
        return _row(
            db,
            "SELECT 1 FROM charges WHERE job=%s AND state='uncertain' AND acknowledged IS NULL",
            (job["id"],),
        )

    def finish(self, token, fence, report):
        state = report.get("state") if type(report) is dict else None
        require(state in LIFECYCLE and state not in ("queued", "running"), "invalid_report")
        with self._leased(token, fence) as (db, now, job):
            lifecycle, finding = LIFECYCLE[state]
            eligibility, reason = report.get("eligibility"), report.get("reason")
            if _row(db, "SELECT 1 FROM events WHERE job=%s AND kind='conflict'", (job["id"],)):
                lifecycle, finding, eligibility = "waiting", "unstable", "disputed"
                reason = "conflicting_observation"
            if eligibility == "verified":
                receipt = report.get("receipt") or {}
                require(
                    state == "verified"
                    and job["bundle"]
                    and receipt.get("artifact_digest") == job["bundle"]
                    and not receipt.get("revoked"),
                    "artifact_required",
                )
            elif eligibility not in ("scoped", "disputed"):
                eligibility = "blocked"
            self._close_charges(db, job)
            self._event(
                *(db, job, now, "finish", report.get("operation") or state),
                state=lifecycle,
                finding=finding,
                eligibility=eligibility,
                reason=reason,
                report=report,
                lease=None,
                command=None,
                finished=None if lifecycle == "waiting" else now,
            )
            return self._view(job)

    def installation(self, token, fence):
        """The one repository this lease may read, after every grant is rechecked."""
        with self._leased(token, fence) as (db, now, job):
            found = self._authorized(db, job, now)
            require(found, "public_repository")
            return found

    def workers(self, tenant):
        """Workers this tenant can use, without their verifiers."""
        with self._transaction() as (db, now):
            rows = _rows(
                db,
                "SELECT id,tenant,last_seen,catalog FROM workers WHERE revoked IS NULL"
                " AND expires>%s AND (tenant IS NULL OR tenant=%s) ORDER BY last_seen DESC",
                (now, tenant),
            )
            return [{**r, "online": r["last_seen"] > now - 35} for r in rows]

    def offer(self, token, fence, kind, name, size):
        require(kind in ("checkpoint", "bundle"), "invalid_artifact")
        require(type(size) is int and 0 < size <= OBJECT_LIMIT, "artifact_limit")
        chunks = -(-size // CHUNK)
        with self._leased(token, fence) as (db, now, job):
            tenant = job["tenant"]
            self._hold(db, name)
            present = self.objects.present(tenant, name, chunks)
            life = _row(db, "SELECT working_s,bundle_s FROM tenants")
            expires = now + life["bundle_s" if kind == "bundle" else "working_s"]
            db.execute(
                "INSERT INTO artifacts VALUES(%s,%s,%s,%s,%s,%s,false,%s)"
                " ON CONFLICT (tenant,job,digest) DO UPDATE SET expires=excluded.expires",
                (tenant, job["id"], name, kind, size, chunks, expires),
            )
            if len(present) == chunks:
                self._seal(db, job, name)
            return {"missing": [n for n in range(chunks) if n not in present]}

    def chunk(self, token, fence, name, number, data):
        with self._leased(token, fence) as (db, _, job):
            item = self._artifact(db, job, name)
            require(type(number) is int and 0 <= number < item["chunks"], "invalid_chunk")
            require(len(data) == min(CHUNK, item["size"] - number * CHUNK), "invalid_chunk")
            self._hold(db, name)
            self.objects.write(job["tenant"], name, number, data)
            if len(self.objects.present(job["tenant"], name, item["chunks"])) == item["chunks"]:
                self._seal(db, job, name)
            return {"stored": number}

    @staticmethod
    def _hold(db, name):
        """Keep uploads and erasure of the same bytes apart."""
        db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (str(name),))

    @staticmethod
    def _artifact(db, job, name):
        item = _row(db, "SELECT * FROM artifacts WHERE job=%s AND digest=%s", (job["id"], name))
        require(item, "artifact_unavailable")
        return item

    def _seal(self, db, job, name):
        """Accept an object only after its decrypted bytes match the declared digest."""
        item = self._artifact(db, job, name)
        try:
            self.objects.read(job["tenant"], name, item["chunks"])
        except Denied:
            self.objects.delete(job["tenant"], name)
            raise
        kind = item["kind"]
        db.execute(
            "UPDATE artifacts SET complete=true WHERE job=%s AND digest=%s", (job["id"], name)
        )
        previous, job[kind] = job[kind], name
        db.execute(f"UPDATE jobs SET {kind}=%s WHERE id=%s", (name, job["id"]))
        if kind == "checkpoint" and previous and previous != name:
            # The sweep erases it. Deleting files here would outlive a failed commit.
            db.execute(
                "UPDATE artifacts SET expires=0 WHERE job=%s AND digest=%s", (job["id"], previous)
            )

    def _erase(self, db, tenant, job, name):
        self._hold(db, name)
        db.execute("DELETE FROM artifacts WHERE job=%s AND digest=%s", (job, name))
        # Another job of this tenant may hold the same bytes.
        if not _row(db, "SELECT 1 FROM artifacts WHERE digest=%s", (name,)):
            self.objects.delete(tenant, name)

    def fetch(self, token, fence, name, number):
        with self._leased(token, fence) as (db, _, job):
            item = self._artifact(db, job, name)
            require(item["complete"] and type(number) is int, "artifact_unavailable")
            data = self.objects.read_chunk(job["tenant"], name, number)
            return {"data": data, "chunks": item["chunks"]}

    # ---- Coordination -------------------------------------------------------------------

    def _wait(self, db, job, now, reason):
        self._event(
            *(db, job, now, "wait", reason.replace("_", " ").capitalize() + "."),
            state="waiting",
            reason=reason,
            lease=None,
        )

    def tick(self, tenant, key):
        """Advance one job from database facts only. Repeating it changes nothing."""
        with self._transaction() as (db, now):
            row = _row(
                db,
                "SELECT w.revoked FROM workers w JOIN jobs j ON j.worker=w.id"
                " WHERE j.tenant=%s AND j.id=%s",
                (tenant, valid(key)),
            )
            lost = bool(row and row["revoked"] is not None)
            self._role(db, tenant)
            job = self._job(db, key, lock=True)
            if job["state"] in ("queued", "running") and job["deadline"] <= now:
                self._close_charges(db, job)
                self._event(
                    *(db, job, now, "expire", "Time limit reached"),
                    state="stopped",
                    reason="time_limit",
                    lease=None,
                    finished=now,
                )
            elif job["state"] == "running" and (lost or job["lease_until"] <= now):
                self._recover(db, job, now)
            elif job["state"] == "queued":
                try:
                    self._authorized(db, job, now)
                except Denied as error:
                    self._wait(db, job, now, str(error))
            pause = 30.0
            if job["state"] == "running":
                pause = max(1.0, min(pause, job["lease_until"] - now + 0.5))
            return {
                "state": job["state"],
                "reason": job["reason"],
                "revision": job["revision"],
                "wait": 3600.0 if job["state"] == "waiting" else pause,
                "terminal": job["state"] in ("completed", "stopped"),
            }

    def _recover(self, db, job, now):
        self._close_charges(db, job)
        if self._uncertain(db, job):
            self._wait(db, job, now, "uncertain_start")
        elif job["deliveries"] >= DELIVERIES:
            self._wait(db, job, now, "delivery_limit")
        else:
            self._event(
                *(db, job, now, "recover", "The worker disconnected. Waiting for another one"),
                state="queued",
                lease=None,
            )

    def coordinate(self):
        """One pass over active jobs, for installations without a workflow service."""
        with self._transaction() as (db, now):
            rows = db.execute(
                """SELECT j.tenant, j.id FROM jobs j LEFT JOIN workers w ON w.id=j.worker
                   WHERE j.state='queued' OR (j.state='running' AND
                     (j.lease_until<=%s OR j.deadline<=%s OR w.revoked IS NOT NULL))""",
                (now, now),
            ).fetchall()
        for tenant, key in rows:
            self.tick(tenant, key)
        return len(rows)

    def relay(self, handler, limit=100):
        """Deliver committed outbox rows at least once, in order. Handlers are idempotent."""
        with self._transaction() as (db, now):
            rows = db.execute(
                "SELECT id,tenant,job,kind FROM outbox WHERE delivered IS NULL ORDER BY id"
                " LIMIT %s FOR UPDATE SKIP LOCKED",
                (limit,),
            ).fetchall()
            for key, tenant, job, kind in rows:
                handler(tenant, job, kind)
                db.execute("UPDATE outbox SET delivered=%s WHERE id=%s", (now, key))
        return len(rows)

    def sweep(self):
        """Apply each tenant's retention. Eligibility ends before its bytes are erased."""
        with self._transaction() as (db, now):
            items = db.execute(
                "SELECT tenant,job,digest FROM artifacts WHERE expires<=%s", (now,)
            ).fetchall()
            tenants = [r[0] for r in db.execute("SELECT tenant FROM tenants").fetchall()]
        failed = 0
        for tenant, key, name in items:
            try:
                self._expire(tenant, key, name)
            except Exception:  # noqa: BLE001 - one tenant must not stop the others
                failed += 1
        for tenant in tenants:
            try:
                self._forget(tenant)
            except Exception:  # noqa: BLE001
                failed += 1
        # Overdue objects also raise an alert. The next sweep tries them again.
        require(not failed, "retention_incomplete")
        return len(items)

    def _expire(self, tenant, key, name):
        with self._transaction(tenant) as (db, now):
            job = self._job(db, key, lock=True)
            current = name in (job["checkpoint"], job["bundle"])
            if current and job["state"] in ("queued", "running"):
                return
            if current and job["state"] == "waiting":
                self._stop_waiting(db, job, now)
            if name == job["bundle"] and job["eligibility"] in ("verified", "scoped"):
                self._event(
                    *(db, job, now, "expire", "The bundle retention ended"),
                    eligibility="expired",
                )
        with self._transaction(tenant) as (db, now):
            self._job(db, key, lock=True)
            # A worker may have offered the same bytes again meanwhile.
            if _row(
                db,
                "SELECT 1 FROM artifacts WHERE job=%s AND digest=%s AND expires<=%s",
                (key, name, now),
            ):
                self._erase(db, tenant, key, name)

    def _stop_waiting(self, db, job, now):
        self._event(
            *(db, job, now, "expire", "The working copy expired"),
            state="stopped",
            reason="working_copy_expired",
            finished=now,
        )

    def _forget(self, tenant):
        with self._transaction(tenant) as (db, now):
            life = _row(db, "SELECT receipt_s,working_s FROM tenants")
            stale = db.execute(
                "SELECT id FROM jobs j WHERE state='waiting' AND queued<=%s AND NOT EXISTS"
                " (SELECT 1 FROM artifacts a WHERE a.job=j.id AND a.digest=j.checkpoint)",
                (now - life["working_s"],),
            ).fetchall()
            for (key,) in stale:
                job = self._job(db, key, lock=True)
                if job["state"] == "waiting":
                    self._stop_waiting(db, job, now)
            db.execute("DELETE FROM outbox WHERE delivered<=%s", (now - life["receipt_s"],))
            db.execute(
                "DELETE FROM jobs j WHERE finished<=%s AND state IN ('completed','stopped')"
                " AND NOT EXISTS (SELECT 1 FROM artifacts a WHERE a.job=j.id)",
                (now - life["receipt_s"],),
            )

    def metrics(self):
        """Operator view. Counts and durations only, never request or report content."""
        with self._transaction() as (db, now):
            rows = _rows(
                db,
                """SELECT tenant, count(*) FILTER (WHERE state='queued') AS queued,
                     count(*) FILTER (WHERE state='running') AS running,
                     count(*) FILTER (WHERE state='waiting') AS waiting FROM jobs GROUP BY 1""",
            )
            facts = _row(
                db,
                """SELECT max(%(now)s-queued) FILTER (WHERE state='queued') AS queue_age,
                     count(*) FILTER (WHERE state='running' AND lease_until<=%(now)s)
                       AS stalled_work,
                     percentile_cont(0.95) WITHIN GROUP (ORDER BY first_run-created) AS start_p95,
                     count(*) FILTER (WHERE capability='migrate' AND finding='match'
                       AND finished>%(since)s) AS successes
                   FROM jobs""",
                {"now": now, "since": now - COST_WINDOW},
            )
            spend = _row(
                db,
                """SELECT count(*) FILTER (WHERE state='uncertain' AND acknowledged IS NULL)
                       AS unknown_spend,
                     count(*) FILTER (WHERE state='settled' AND cost IS NULL AND at>%(since)s)
                       AS unpriced_starts,
                     coalesce(sum(cost) FILTER (WHERE at>%(since)s),0)::float AS cost
                   FROM charges""",
                {"since": now - COST_WINDOW},
            )
            lag = _row(
                db,
                "SELECT coalesce(max(%s-at),0) AS outbox_lag FROM outbox WHERE delivered IS NULL",
                (now,),
            )
            overdue = _row(
                db,
                "SELECT count(*) AS retention_overdue FROM artifacts a JOIN jobs j"
                " ON j.tenant=a.tenant AND j.id=a.job WHERE expires BETWEEN 1 AND %s"
                " AND j.state NOT IN ('queued','running')",
                (now - 7200,),
            )
        alerts = ["queue_age"] if (facts["queue_age"] or 0) > QUEUE_AGE_ALERT else []
        alerts += ["stalled_work"] if facts["stalled_work"] else []
        alerts += ["unknown_spend"] if spend["unknown_spend"] else []
        alerts += ["retention_overdue"] if overdue["retention_overdue"] else []
        wins = facts["successes"]
        return {
            "schema": "control-metrics/v1",
            "tenants": {row.pop("tenant"): row for row in rows},
            **facts,
            **spend,
            **lag,
            **overdue,
            # Failed and refused jobs count in the numerator.
            "cost_per_success": spend["cost"] / wins if wins else None,
            "alerts": alerts,
        }
