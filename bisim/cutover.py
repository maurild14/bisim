"""Rehearse a progressive switchover and its recovery between two loopback services.

The databases enforce who may write. This controller records decisions, routes lab traffic
and refuses every step whose authority, synchronization or inverse is missing. It never
executes a production cutover.
"""

import hashlib
import http.client
import json
import sqlite3
import threading
import time
from urllib.parse import urlsplit

from .repo_store import Denied, digest, require
from .transfer_stream import Stream, invert_plan

STEPS = (1, 10, 50, 100)
THRESHOLDS = {"seconds": 600, "requests": 1000, "error_points": 0.5, "latency_ratio": 1.2}
RECOVERY_SECONDS = 900
_BOUND = ("artifact", "environment", "operator", "inverse")
# Where reads and writes go at each durable stage. No writer means that writes must wait.
_STAGES = {
    "opened": "old",
    "synchronized": "old",
    "shadow": "old",
    "reads": "old",
    "ready": "old",
    "rolled_back": "old",
    "aborted": "old",
    "draining": None,
    "fenced": None,
    "reconciled": None,
    "journaling": None,
    "switched": "new",
    "reverting": None,
    "reverted": "old",
}
_MIRRORED = ("shadow", "reads", "ready")
_SWITCHING = ("draining", "fenced", "reconciled", "journaling")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS events(
  seq INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL,
  chain TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS events_update BEFORE UPDATE ON events
  BEGIN SELECT RAISE(ABORT, 'append_only'); END;
CREATE TRIGGER IF NOT EXISTS events_delete BEFORE DELETE ON events
  BEGIN SELECT RAISE(ABORT, 'append_only'); END;
CREATE TABLE IF NOT EXISTS samples(
  step INTEGER NOT NULL, old_ok INTEGER NOT NULL, new_ok INTEGER NOT NULL,
  old_ms REAL NOT NULL, new_ms REAL NOT NULL, wrong INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS writes(key TEXT PRIMARY KEY, side TEXT NOT NULL, at REAL NOT NULL);
"""


# --- pure decisions ---


def routes_new(key, percent):
    """Route one request key. A key that moved stays on the new side in later steps."""
    bucket = int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big") % 10_000
    return bucket < percent * 100


def _p95(values):
    return sorted(values)[-(-len(values) * 95 // 100) - 1]


def evaluate(samples, seconds, limits):
    """Judge (old ok, new ok, old ms, new ms, wrong) samples from one step.

    Differences and errors stop the ramp at any sample size. Latency needs a full step.
    """
    count = len(samples)
    stop, pause = [], []
    if any(sample[4] for sample in samples):
        stop.append("integrity")
    if count:
        failures = [sum(not sample[side] for sample in samples) for side in (0, 1)]
        # Integer arithmetic on the left keeps an exact 0.5 point increase acceptable.
        if (failures[1] - failures[0]) * 100 > limits["error_points"] * count:
            stop.append("error_rate")
    if seconds < limits["seconds"]:
        pause.append("insufficient_time")
    if count < limits["requests"]:
        pause.append("insufficient_requests")
    if not pause:
        old, new = (_p95([sample[side] for sample in samples]) for side in (2, 3))
        if new > old * limits["latency_ratio"]:
            stop.append("latency")
    if stop:
        return {"decision": "stop", "reasons": stop, "requests": count}
    return {"decision": "pause" if pause else "advance", "reasons": pause, "requests": count}


def authorize(subject, approvals, now):
    """Refuse unless current approvals bind every component of this exact change."""
    require(all(subject.get(name) for name in _BOUND), "missing_authority")

    def check(role, identity):
        """The newest approval of a role replaces its earlier ones."""
        approval = next((item for item in reversed(approvals) if item["role"] == role), None)
        require(approval is not None, "missing_authority")
        require(not approval["revoked"], "authority_revoked")
        require(
            all(approval[name] == subject[name] for name in _BOUND)
            and identity(approval["identity"]),
            "authority_changed",
        )
        require(approval["not_before"] <= now < approval["not_after"], "authority_expired")
        return approval

    operator = check("operator", lambda value: value == subject["operator"])
    if subject["kind"] == "production":
        try:
            check("owner", lambda value: value != operator["identity"])
        except Denied:
            raise Denied("separate_owner_required") from None
    return operator


# --- loopback traffic ---


def _endpoint(url):
    try:
        parts = urlsplit(url)
        valid = (
            parts.scheme == "http"
            and parts.hostname in ("127.0.0.1", "::1")
            and parts.port
            and parts.username is None
            and not (parts.path or parts.query or parts.fragment)
        )
    except (ValueError, AttributeError):
        valid = False
    require(valid, "endpoint_not_loopback")
    return url


def _request(base, method, path, body, key):
    parts = urlsplit(base)
    connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=10)
    try:
        headers = {"X-Request-Key": key, "Content-Type": "application/json"}
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        data = response.read(2**20 + 1)
        return (response.status, data) if len(data) <= 2**20 else (599, b"")
    except (OSError, http.client.HTTPException):
        return 599, b""
    finally:
        connection.close()


def _meaning(answer):
    status, data = answer
    try:
        return status, json.dumps(json.loads(data), sort_keys=True)
    except ValueError:
        return status, data


# --- tested inverse ---


def rehearse_inverse(old, new, plan, *, writer, probe, artifact, environment, excluded=()):
    """Switch, write and return on two disposable databases. The record becomes approvable."""
    inverse = invert_plan(plan, excluded=excluded)
    with (
        Stream(old, new, plan, name="drill_forward", writer=writer) as forward,
        Stream(new, old, inverse, name="drill_back", writer=writer) as back,
    ):
        try:
            forward.start()
            forward.fence()
            forward.drain()
            require(forward.reconcile()["pass"], "reconciliation_failed")
            back.start_inverse()
            forward.enable_writes()
            probe(new)
            back.fence()
            applied = back.drain()["applied"]
            require(applied > 0, "untested_inverse")
            require(back.reconcile()["pass"], "reconciliation_failed")
            back.enable_writes()
        finally:
            forward.retire()
            back.retire()
    return {
        "plan": digest(inverse),
        "artifact": artifact,
        "environment": environment,
        "applied": applied,
        "pass": True,
    }


# --- controller ---


class Controller:
    """One durable rehearsal. Reopen the same file after a crash and repeat the last call.

    ``observe`` returns the current artifact and environment digests. ``pending`` counts
    queued work. ``count_write(side, key)`` counts one acknowledged write in a database.
    """

    def __init__(
        self,
        path,
        *,
        kind,
        operator,
        observe,
        inverse,
        effects,
        forward,
        reverse,
        old_url,
        new_url,
        pending,
        count_write=None,
        lab=None,
        clock=time.time,
        timer=time.perf_counter,
        drain_seconds=30,
        hook=lambda stage: None,
    ):
        require(kind in ("lab", "production"), "invalid_environment")
        self.limits = dict(THRESHOLDS)
        if lab is not None:
            require(kind == "lab", "lab_setting_refused")
            require(
                set(lab) == {"seconds", "requests", "reason"}
                and all(
                    type(lab[name]) is int and lab[name] > 0 for name in ("seconds", "requests")
                )
                and isinstance(lab["reason"], str)
                and lab["reason"],
                "lab_setting_refused",
            )
            self.limits.update(seconds=lab["seconds"], requests=lab["requests"])
        self.urls = {"old": _endpoint(old_url), "new": _endpoint(new_url)}
        self.kind, self.operator, self.observe, self.lab = kind, operator, observe, lab
        self.inverse, self.effects = inverse, effects
        self.forward, self.reverse = forward, reverse
        self.pending, self.count_write = pending, count_write
        self.clock, self.timer, self.hook = clock, timer, hook
        self.drain_seconds = drain_seconds
        self.lock = threading.Condition(threading.RLock())
        self.streams = threading.RLock()
        self.writing = 0
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        try:
            self.db.executescript(_SCHEMA)
            self._load()
            opened = {
                "kind": kind,
                "operator": operator,
                "lab": lab,
                "effects": effects,
                "inverse": inverse,
                "plan": forward and digest(forward.plan),
            }
            if self.events:
                require(self.events[0]["body"] == opened, "rehearsal_changed")
            else:
                self._record("opened", **opened)
        except BaseException:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    # Durable decisions

    def _load(self):
        self.events, self.chain = [], ""
        self.stage, self.percent, self.step, self.last = None, 0, 0, {}
        for seq, at, kind, body, chain in self.db.execute("SELECT * FROM events ORDER BY seq"):
            event = {"seq": seq, "at": at, "kind": kind, "body": json.loads(body)}
            require(
                seq == len(self.events) + 1 and chain == self._link(seq, at, kind, body),
                "damaged_history",
            )
            self._reduce(event, chain)

    def _link(self, seq, at, kind, body):
        return digest([self.chain, seq, repr(at), kind, body])

    def _reduce(self, event, chain):
        self.events.append(event)
        self.chain = chain
        if event["kind"] in _STAGES:
            self.stage, self.last = event["kind"], event["body"]
            self.step = event["seq"]
            self.percent = event["body"].get("percent", 0)

    def _record(self, kind, /, **body):
        with self.lock:
            seq, at = len(self.events) + 1, float(self.clock())
            text = json.dumps(body, sort_keys=True)
            chain = self._link(seq, at, kind, text)
            try:
                self.db.execute(
                    "INSERT INTO events VALUES (?,?,?,?,?)", (seq, at, kind, text, chain)
                )
            except sqlite3.IntegrityError:
                raise Denied("stale_controller") from None
            self._reduce({"seq": seq, "at": at, "kind": kind, "body": json.loads(text)}, chain)
            self.lock.notify_all()
        if kind in _STAGES:
            self.hook(kind)
        return seq

    def _current(self):
        """Another controller on the same file makes this one stale."""
        count = self.db.execute("SELECT count(*) FROM events").fetchone()[0]
        require(count == len(self.events), "stale_controller")

    # Authority

    def approve(
        self,
        role,
        identity,
        *,
        artifact,
        environment,
        inverse,
        operator,
        not_before,
        not_after,
        compensations=(),
    ):
        """Record what an authenticated person approved. The caller verifies the identity."""
        require(role in ("owner", "operator") and identity, "invalid_approval")
        require(not_before < not_after, "invalid_approval")
        return self._record(
            "approval",
            role=role,
            identity=identity,
            artifact=artifact,
            environment=environment,
            inverse=inverse,
            operator=operator,
            not_before=not_before,
            not_after=not_after,
            compensations=list(compensations),
        )

    def revoke(self, approval):
        self._record("revocation", approval=approval)

    def _authorize(self):
        self._current()
        inverse = self.inverse
        require(
            isinstance(inverse, dict)
            and inverse.get("pass") is True
            and self.reverse is not None
            and inverse.get("plan") == digest(self.reverse.plan),
            "untested_inverse" if self.reverse is not None else "missing_inverse_journal",
        )
        observed = self.observe()
        revoked = {e["body"]["approval"] for e in self.events if e["kind"] == "revocation"}
        approvals = [
            {**event["body"], "revoked": event["seq"] in revoked}
            for event in self.events
            if event["kind"] == "approval"
        ]
        subject = {
            "kind": self.kind,
            "artifact": observed.get("artifact"),
            "environment": observed.get("environment"),
            "operator": self.operator,
            "inverse": digest(inverse),
        }
        approval = authorize(subject, approvals, self.clock())
        require(
            all(inverse.get(name) == subject[name] for name in ("artifact", "environment")),
            "untested_inverse",
        )
        # Both approvals are necessary for production, never sufficient for this controller.
        require(self.kind == "lab", "production_not_executed")
        return approval

    def _synchronized(self):
        require(
            self.forward is not None
            and self.stage != "opened"
            and self.forward.status()["status"] == "streaming",
            "missing_synchronization",
        )
        require(self.forward.monitor()["within_limit"], "retention_limit")

    def _compensated(self, approval):
        require(self.effects is not None, "effects_undeclared")
        for effect in self.effects:
            if not effect["reversible"]:
                require(effect["compensation"], "irreversible_effect")
                require(digest(effect) in approval["compensations"], "compensation_not_approved")

    # Traffic

    def handle(self, method, path, body=None, *, key):
        """Route one lab request. Only reads are ever sent to both sides."""
        if method not in ("GET", "HEAD"):
            return self._write(method, path, body, key)
        with self.lock:
            stage, percent, step = self.stage, self.percent, self.step
        if stage not in _MIRRORED:
            side = "new" if percent else "old"
            return _request(self.urls[side], method, path, None, key)
        answers, spent = {}, {}
        for side in ("old", "new"):
            started = self.timer()
            answers[side] = _request(self.urls[side], method, path, None, key)
            spent[side] = (self.timer() - started) * 1000
        ok = {side: answer[0] < 500 for side, answer in answers.items()}
        wrong = None
        if all(ok.values()) and _meaning(answers["old"]) != _meaning(answers["new"]):
            wrong = self._difference(method, path, key)
        with self.lock:
            self.db.execute(
                "INSERT INTO samples VALUES (?,?,?,?,?,?)",
                (step, ok["old"], ok["new"], spent["old"], spent["new"], wrong is not None),
            )
            if wrong and self.stage in _MIRRORED:
                self._record("rolled_back", reasons=[wrong])
        return answers["new" if routes_new(key, percent) else "old"]

    def _difference(self, method, path, key):
        """Separate replication lag from a lasting difference."""
        for _ in range(3):
            try:
                with self.streams:
                    self.forward.drain()
            except Denied:
                return "synchronization_lost"
            old, new = (
                _request(self.urls[side], method, path, None, key) for side in ("old", "new")
            )
            if _meaning(old) == _meaning(new):
                return None
        return "integrity"

    def _write(self, method, path, body, key):
        with self.lock:
            side = _STAGES[self.stage]
            if side is None:
                return 503, b'{"error":"writes_paused"}'
            self.writing += 1
        try:
            answer = _request(self.urls[side], method, path, body, key)
            if 200 <= answer[0] < 300:
                with self.lock:  # Recorded before the caller sees the acknowledgement.
                    self.db.execute(
                        "INSERT OR IGNORE INTO writes VALUES (?,?,?)", (key, side, self.clock())
                    )
            return answer
        finally:
            with self.lock:
                self.writing -= 1
                self.lock.notify_all()

    def _quiesce(self):
        """Wait for admitted requests and queued work. New writes are already refused."""
        deadline = time.monotonic() + self.drain_seconds
        with self.lock:
            done = self.lock.wait_for(lambda: not self.writing, self.drain_seconds)
        require(done, "drain_timeout")
        while self.pending() != 0:
            require(time.monotonic() < deadline, "drain_timeout")
            time.sleep(0.05)

    # Progressive reads

    def prepare(self):
        self._authorize()
        require(self.forward is not None, "missing_synchronization")
        with self.streams:
            self.forward.start()
            self.forward.drain()
        if self.stage == "opened":
            self._record("synchronized")

    def shadow(self):
        """Start, or restart after a rollback, with every answer served by the old side."""
        self._authorize()
        with self.streams:
            self._synchronized()
        require(self.stage in ("synchronized", "rolled_back", "aborted"), "out_of_order")
        self._record("shadow")

    def advance_reads(self):
        """Judge the current step, then move one step, pause or send every read back."""
        self._authorize()
        with self.streams:
            self._synchronized()
            with self.lock:
                require(self.stage in _MIRRORED, "out_of_order")
                samples = self.db.execute(
                    "SELECT old_ok, new_ok, old_ms, new_ms, wrong FROM samples WHERE step=?",
                    (self.step,),
                ).fetchall()
                seconds = self.clock() - self.events[self.step - 1]["at"]
                result = evaluate(samples, seconds, self.limits)
                stage, step, percent = self.stage, self.step, self.percent
            if result["decision"] == "advance":
                self.forward.drain()
            with self.lock:
                require(self.step == step, "out_of_order")  # A reader found a difference.
                if result["decision"] == "stop":
                    self._record("rolled_back", **result)
                elif result["decision"] == "pause":
                    self._record("paused", step=step, **result)
                elif stage != "ready":
                    later = [value for value in STEPS if value > percent]
                    if later:
                        self._record("reads", percent=later[0], evidence=result)
                    else:
                        self._record("ready", percent=percent, evidence=result)
        return result

    def roll_back_reads(self, reason):
        """Returning reads to the old side never needs fresh authority."""
        require(self.stage in _MIRRORED, "out_of_order")
        self._record("rolled_back", reasons=[reason])

    # Switchover

    def switch(self):
        """Drain, fence, reconcile, start the inverse journal, then transfer authority once."""
        with self.streams:
            self._current()
            if self.stage == "switched":
                return {"repeated": True}
            require(self.stage in ("ready", *_SWITCHING), "reads_incomplete")
            if self._enabled(self.forward):  # A crash hid the transfer that already happened.
                return self._switched()
            require(self.forward is not None, "missing_synchronization")
            require(self.pending is not None, "missing_queue_evidence")
            try:
                self._compensated(self._authorize())
                self._synchronized()
                self._switch_steps()
            except Denied as error:
                if self.stage in _SWITCHING and not self._enabled(self.forward):
                    self.abort(str(error))
                raise
            return self._switched()

    def _switch_steps(self):
        if self.stage == "ready":
            self._record("draining", percent=100)
        if self.stage == "draining":
            self._quiesce()
            self.forward.fence()
            self._record("fenced", percent=100)
        if self.stage == "fenced":
            self.forward.drain()
            report = self.forward.reconcile()
            require(report["pass"], "reconciliation_failed")
            rows = sum(item["target"] for item in report["rows"].values())
            self._record("reconciled", percent=100, position=report["position"], rows=rows)
        if self.stage == "reconciled":
            self.reverse.start_inverse()
            self._record("journaling", percent=100)
        self._compensated(self._authorize())  # The window can close while draining.

    def _switched(self):
        epoch = self.forward.enable_writes()["epoch"]
        self.hook("enabled")
        self._record("switched", percent=100, epoch=epoch)
        return {"repeated": False}

    @staticmethod
    def _enabled(transfer):
        return transfer is not None and transfer.status()["status"] == "enabled"

    def abort(self, reason):
        """Reopen the old writer. The database refuses once the new side owns writes."""
        with self.streams:
            self._current()
            require(self.stage in _SWITCHING, "out_of_order")
            self.forward.unfence()
            if self.reverse is not None:
                self.reverse.retire()
            self._record("aborted", reasons=[reason])

    # Recovery

    def revert(self, reason):
        """Freeze, replay the inverse journal, reconcile and return authority to the old side.

        An expired window cannot block recovery: the approval already bound this inverse.
        """
        with self.streams:
            self._current()
            if self.stage == "reverted":
                self._retire()
                return {"repeated": True}
            require(self.stage in ("switched", "reverting"), "out_of_order")
            require(self.reverse is not None, "missing_inverse_journal")
            if self.stage == "switched":
                self._record("reverting", percent=100, reasons=[reason])
            if not self._enabled(self.reverse):
                self._quiesce()
                self.reverse.fence()
                self.reverse.drain()
                require(self.reverse.reconcile()["pass"], "reconciliation_failed")
            epoch = self.reverse.enable_writes()["epoch"]
            self.hook("returned")
            self._record("reverted", epoch=epoch)
            self._retire()
            return {"repeated": False}

    def _retire(self):
        self.reverse.retire()
        if self.forward is not None:
            self.forward.retire()

    def cancel_revert(self):
        """Keep the new side when its journal cannot restore the old one."""
        with self.streams:
            self._current()
            require(self.stage == "reverting", "out_of_order")
            self.reverse.unfence()
            self._record("switched", percent=100, reasons=["recovery_cancelled"])

    # Evidence

    def report(self):
        """Summarize decisions and look for every acknowledged write on the current owner."""
        with self.lock:
            keys = [row[0] for row in self.db.execute("SELECT key FROM writes ORDER BY key")]
            samples = self.db.execute("SELECT count(*), sum(wrong) FROM samples").fetchone()
        side = _STAGES[self.stage]
        lost = duplicated = None
        if self.count_write is not None and side is not None:
            found = [self.count_write(side, key) for key in keys]
            lost, duplicated = found.count(0), sum(count > 1 for count in found)
        times = {event["kind"]: event["at"] for event in self.events}
        seconds = None
        if self.stage == "reverted":
            # Count from the first freeze, including interrupted and cancelled attempts.
            first = next(event["at"] for event in self.events if event["kind"] == "reverting")
            seconds = times["reverted"] - first
        rows = [event["body"]["rows"] for event in self.events if event["kind"] == "reconciled"]
        return {
            "environment": self.kind,
            "stage": self.stage,
            "lab": self.lab,
            "limits": dict(self.limits),
            "decisions": [
                {"seq": event["seq"], "at": event["at"], "kind": event["kind"]}
                for event in self.events
            ],
            "history": self.chain,
            "mirrored_reads": samples[0],
            "differences": samples[1] or 0,
            "volume_rows": rows[-1] if rows else None,
            "writes": {"acknowledged": len(keys), "lost": lost, "duplicated": duplicated},
            "recovery_seconds": seconds,
            "pass": self.stage == "reverted"
            and lost == 0
            and duplicated == 0
            and seconds < RECOVERY_SECONDS,
        }
