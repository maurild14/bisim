"""Local-only shared checkout coordination. No remote transport or verdict setter."""

import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__
from .comparison import check_reference, compare
from .coordinator import FLOWS, _summary
from .disclosure import public_report
from .project import DEFAULT_STORE, FLASK_STORE, make_plan, private_directory, resolve
from .shared_queue import LEASE, LINK, Policy, Queue, audit, digest, encode, valid_identity
from .source import ConfigurationError

Scope = tuple[str, str]
REFERENCE = "4968138589ce6ce2147d1168fc5ed8fe22587bc8"
CANDIDATES = {
    "flask": "224eceb14938c771fc6211fdb8694308646f6615",
    "fix": "994423313e840a6bf1331ee2197fb993ae1cd762",
    "discount": "1c9ef4974a7130da15570a503ce5e9c1de97f43a",
    "duplicate": "bf8275676adadb74ab8e3171a45a2bb5eed37a9b",
}


@dataclass(frozen=True)
class Lease:
    job: str
    secret: bytes = field(repr=False)
    plan: dict = field(repr=False)


def _allow(condition):
    if not condition:
        raise PermissionError("Shared resource unavailable.")


def _identity_pair(value):
    return type(value) is tuple and len(value) == 2 and all(valid_identity(part) for part in value)


def _evaluate(plan, observations):
    """Recompute with trusted rules. No runner-supplied verdict, case order or coverage."""
    if type(observations) is not dict or observations.keys() != set(FLOWS):
        raise ValueError("Expected both checkout flows.")
    cases = []
    for flow in FLOWS:
        first, repeat, candidate = observations[flow]
        problem = check_reference(flow, first, repeat)
        cases.append(problem or compare(flow, first, repeat, candidate))
    return _summary(cases, plan)


class LocalCoordinator:
    """The trusted operator supplies the sign-in verifier, project ACLs and keys."""

    def __init__(
        self,
        root: Path,
        keys: dict[str, bytes],
        projects: dict[Scope, Policy],
        verify: Callable[[object], tuple[str, str]],
        *,
        runtime: dict,
        remote: bool = False,
    ):
        if remote is not False:
            raise ConfigurationError("Remote execution is disabled pending independent review.")
        if (
            not callable(verify)
            or any(type(key) is not bytes or len(key) != 32 for key in keys.values())
            or len(set(keys.values())) != len(keys)
        ):
            raise ConfigurationError(
                "Supply a verifier and a distinct 256-bit key per organization."
            )
        runners = {digest(key) for key in keys.values()}
        self._queues = {}
        self._root = root.resolve()
        self._verify = verify
        self._runtime = runtime.copy()
        for scope, policy in projects.items():
            if (
                not _identity_pair(scope)
                or scope[0] not in keys
                or runners.intersection(policy.runners)
            ):
                raise ConfigurationError("Invalid project or reused runner identity.")
            runners.update(policy.runners)
            self._queues[scope] = Queue(
                private_directory(self._root), scope, policy, keys[scope[0]], __version__
            )

    def _member(self, scope, proof):
        _allow(_identity_pair(scope))
        queue = self._queues.get(scope)
        try:
            identity = self._verify(proof)
        except Exception:  # noqa: BLE001 - never expose identity provider failures
            raise PermissionError("Sign-in required.") from None
        _allow(_identity_pair(identity))
        org, subject = identity
        _allow(queue and org == scope[0] and subject in queue.policy.members)
        return queue, digest(queue.scope + encode(subject))

    def _runner(self, scope, key):
        _allow(_identity_pair(scope))
        queue = self._queues.get(scope)
        _allow(queue and type(key) is bytes and len(key) == 32)
        runner = digest(key)
        _allow(runner in queue.policy.runners)
        return queue, runner

    def submit(self, scope: Scope, proof, request: str, fixture: str) -> str:
        queue, owner = self._member(scope, proof)
        if type(request) is not str or not 1 <= len(request) <= 128 or fixture not in CANDIDATES:
            raise ValueError("Select a reviewed fixture and a bounded request key.")
        config = {"folder": DEFAULT_STORE, "reference": REFERENCE, "candidate": CANDIDATES[fixture]}
        if fixture == "flask":
            config["candidate_folder"] = FLASK_STORE
        sources = resolve(self._root, config)
        plan = make_plan(
            sources,
            DEFAULT_STORE,
            "compare",
            FLOWS,
            (),
            self._runtime,
            candidate_folder=config.get("candidate_folder"),
        )
        plan = public_report({"plan": plan})["plan"]
        _allow(plan["engine"] == queue.engine == __version__)
        key = digest(owner + encode(request))
        fingerprint = digest(encode(plan))
        with queue.transaction() as (db, now):
            previous = db.execute(
                "SELECT id, fingerprint FROM jobs WHERE owner=? AND request=?", (owner, key)
            ).fetchone()
            if previous:
                if previous["fingerprint"] != fingerprint:
                    raise ValueError("Request already used for another plan.")
                return previous["id"]
            queue.admit(db, now)
            job = secrets.token_hex(16)
            db.execute(
                """INSERT INTO jobs(id,owner,request,fingerprint,created,state,plan,engine)
                          VALUES (?,?,?,?,?,'queued',?,?)""",
                (
                    job,
                    owner,
                    key,
                    fingerprint,
                    now,
                    queue.seal(job, owner, "plan", plan),
                    queue.engine,
                ),
            )
            audit(db, job, now, owner, "submit")
            return job

    def status(self, scope, proof, job) -> str:
        queue, owner = self._member(scope, proof)
        with queue.transaction() as (db, _now):
            row = db.execute(
                "SELECT state FROM jobs WHERE id=? AND owner=?", (job, owner)
            ).fetchone()
            _allow(row)
            return row["state"]

    def link(self, scope, proof, job) -> bytes:
        queue, owner = self._member(scope, proof)
        token = secrets.token_bytes(32)
        with queue.transaction() as (db, now):
            _allow(
                db.execute(
                    """UPDATE jobs SET link=?, deadline=?
                                 WHERE id=? AND owner=? AND report IS NOT NULL""",
                    (digest(token), now + LINK, job, owner),
                ).rowcount
            )
            audit(db, job, now, owner, "link")
            return token

    def read(self, scope, proof, job, token) -> dict:
        queue, owner = self._member(scope, proof)
        with queue.transaction() as (db, now):
            row = db.execute(
                """SELECT * FROM jobs WHERE id=? AND owner=? AND link=? AND deadline>?""",
                (job, owner, digest(token), now),
            ).fetchone()
            _allow(row)
            report = public_report(queue.open(row, "report"))
            db.execute("UPDATE jobs SET link=NULL, deadline=NULL WHERE id=?", (job,))
            audit(db, job, now, owner, "read")
            return report

    def claim(self, scope, key) -> Lease | None:
        queue, runner = self._runner(scope, key)
        with queue.transaction() as (db, now):
            busy = db.execute("SELECT runner FROM jobs WHERE state='running'").fetchall()
            if len(busy) >= queue.policy.concurrency or any(r[0] == runner for r in busy):
                return None
            row = db.execute(
                "SELECT * FROM jobs WHERE state='queued' ORDER BY rowid LIMIT 1"
            ).fetchone()
            if not row:
                return None
            plan = queue.open(row, "plan")
            _allow(
                plan["engine"] == row["engine"] == __version__
                and digest(encode(plan)) == row["fingerprint"]
            )
            secret = secrets.token_bytes(32)
            db.execute(
                """UPDATE jobs SET state='running', runner=?, lease=?, expires=? WHERE id=?""",
                (runner, digest(secret), now + LEASE, row["id"]),
            )
            audit(db, row["id"], now, runner, "claim")
            return Lease(row["id"], secret, plan)

    @staticmethod
    def _active(db, now, runner, lease):
        row = db.execute(
            """SELECT * FROM jobs WHERE id=? AND runner=? AND lease=?
                            AND state='running' AND expires>?""",
            (lease.job, runner, digest(lease.secret), now),
        ).fetchone()
        _allow(
            row
            and lease.plan.get("engine") == row["engine"] == __version__
            and digest(encode(lease.plan)) == row["fingerprint"]
        )
        return row

    def renew(self, scope, key, lease):
        queue, runner = self._runner(scope, key)
        with queue.transaction() as (db, now):
            self._active(db, now, runner, lease)
            db.execute("UPDATE jobs SET expires=? WHERE id=?", (now + LEASE, lease.job))

    def finish(self, scope, key, lease, observations: dict | None):
        queue, runner = self._runner(scope, key)
        with queue.transaction() as (db, now):
            row = self._active(db, now, runner, lease)
            data = None
            state = "error"
            if observations is not None:
                plan = queue.open(row, "plan")
                report = public_report(
                    {"id": lease.job, "plan": plan, "result": _evaluate(plan, observations)}
                )
                data = queue.seal(lease.job, row["owner"], "report", report)
                state = "finished"
            db.execute(
                """UPDATE jobs SET state=?, finished=?, plan=NULL, lease=NULL,
                          report=? WHERE id=?""",
                (state, now, data, lease.job),
            )
            audit(db, lease.job, now, runner, state)
