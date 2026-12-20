"""Managed worker. It runs one leased job in a disposable local store and owns no decision.

Every workflow step is committed to the control plane before the next effect. A replacement
worker continues from the last encrypted checkpoint. A provider start is recorded as
dispatched before launch, so a lost worker leaves it uncertain and never repeats it silently.
"""

from __future__ import annotations

import base64
import io
import json
import shutil
import threading
import time
import zipfile
from contextlib import suppress
from pathlib import Path, PurePosixPath

from . import repo_intake
from .auto_jobs import ACTIVE, Jobs, event, public
from .control_objects import OBJECT_LIMIT
from .project import state_directory
from .repo_profile import engine
from .repo_store import Denied, digest, require, valid

HEARTBEAT = 10
ORPHAN_SWEEP = 3600
TABLES = {
    "automatic_readings_v1": 5,
    "automatic_observations_v1": 8,
    "automatic_outbox_v1": 4,
}
CHARGES = {"complete": "settled"}
LOST = ("lease_lost", "invalid_worker", "grant_expired", "time_limit", "repository_not_authorized")


def export_checkpoint(jobs, job):
    """The job record, its journal rows and its files, without retrieved dependencies."""
    root = jobs.store.folder(job["id"])
    record = dict(job)
    skip = {"worker-errors.log"}
    if job.get("reference") and (root / job["reference"] / "node_modules").exists():
        # Installed again from the lock on the next worker.
        skip.add(record.pop("reference"))
    with jobs.store.transaction() as tx:
        rows = {
            name: [
                list(r) for r in tx.db.execute(f"SELECT * FROM {name} WHERE job=?", (job["id"],))
            ]
            for name in TABLES
        }
    raw, total = io.BytesIO(), 0
    with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("record.json", json.dumps({"job": record, "rows": rows}))
        for path in sorted(root.rglob("*")):
            name = path.relative_to(root)
            if name.parts[0] in skip or path.is_symlink() or not path.is_file():
                continue
            total += path.stat().st_size
            require(total <= 4 * OBJECT_LIMIT, "checkpoint_limit")
            archive.write(path, "files/" + name.as_posix())
    require(raw.tell() <= OBJECT_LIMIT, "checkpoint_limit")
    return raw.getvalue()


def import_checkpoint(jobs, data, key, charges, remaining=None):
    """Restore one job. Starts that the checkpoint never saw stay counted as spent."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        members = archive.infolist()
        require(sum(m.file_size for m in members) <= 5 * OBJECT_LIMIT, "checkpoint_limit")
        saved = json.loads(archive.read("record.json"))
        job = saved["job"]
        require(job["id"] == valid(key), "invalid_checkpoint")
        root = jobs.store.folder(key)
        root.mkdir(mode=0o700)
        for member in members:
            name = PurePosixPath(member.filename)
            if member.filename == "record.json":
                continue
            require(
                name.parts[0] == "files"
                and len(name.parts) > 1
                and ".." not in name.parts
                and "\\" not in member.filename
                and ":" not in member.filename,
                "invalid_checkpoint",
            )
            target = root.joinpath(*name.parts[1:])
            require(target.resolve().is_relative_to(root), "invalid_checkpoint")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, target.open("xb") as out:
                shutil.copyfileobj(source, out)
    known = {a["id"]: a for a in job["attempts"]}
    for charge in charges:
        state = charge["state"]
        attempt = known.get(charge["id"])
        if attempt is None and state != "released":
            attempt = {k: v for k, v in charge.items() if k not in ("state", "acknowledged")}
            job["attempts"].append(attempt | {"outcome": "uncertain"})
        elif attempt and attempt["outcome"] in ("reserved", "dispatched"):
            attempt["outcome"] = "released" if state == "released" else "uncertain"
    spent = [a for a in job["attempts"] if a["outcome"] != "released"]
    job["starts"] = len(spent)
    job["author_starts"] = sum(a["role"] == "author" for a in spent)
    job["repairs"] = sum(bool(a.get("repair")) for a in spent)
    if remaining is not None:
        # The owner asked to continue, which grants this job a new time limit.
        job["expires"] = job["intent"]["expires"] = int(time.time() + remaining)
        job["grants"].append(digest(job["intent"]))
    job["lease"] = None
    job.pop("lease_until", None)
    job.pop("version", None)
    if job["state"] in ACTIVE:
        event(job, "Continued by another worker", "queued")
    with jobs.store.transaction() as tx:
        tx.save(job, "import", "worker")
        for name, width in TABLES.items():
            marks = ",".join("?" * width)
            for row in saved["rows"][name]:
                # The outbox assigns its own sequence.
                values = [None, *row[1:]] if name == "automatic_outbox_v1" else row
                tx.db.execute(f"INSERT INTO {name} VALUES({marks})", values)
    return job


class Session:
    """One lease. Losing it stops every later effect and discards the local copy."""

    def __init__(self, api, token, lease, *, heartbeat=HEARTBEAT):
        self.api, self.token, self.lease = api, token, lease
        self.fence = lease["fence"]
        self.until = time.monotonic() + 50
        self.heartbeat = heartbeat
        self.sent = {c["id"]: c["state"] for c in lease["charges"]}
        self.seen = 0
        self.rows = dict.fromkeys(TABLES, 0)
        self.step = None
        self.namespace = f"managed-{lease['id'][:16]}-{lease['generation']}"
        shutil.rmtree(state_directory(self.namespace, []), ignore_errors=True)
        self.jobs = Jobs(namespace=self.namespace, connected=self.alive, sync=self.push)

    def alive(self):
        return time.monotonic() < self.until

    def remote(self, name, *args, **kw):
        """Repeat an idempotent call while the lease lasts. A lost lease ends every effect."""
        while True:
            try:
                return getattr(self.api, name)(self.token, self.fence, *args, **kw)
            except Denied as error:
                if str(error) in LOST:
                    self.until = 0
                raise
            except OSError:
                if not self.alive():
                    raise Denied("lease_lost") from None
                time.sleep(1)

    def call(self, **batch):
        answer = self.remote("sync", **batch)
        self.until = time.monotonic() + max(0, answer["lease_seconds"] - 5)

    def beat(self, done):
        while not done.wait(self.heartbeat):
            try:
                self.call()
            except Denied:
                return

    def _charges(self, job):
        # A released start may be reserved again under the same identity. The last one counts.
        for attempt in {a["id"]: a for a in job["attempts"]}.values():
            state = CHARGES.get(attempt["outcome"], attempt["outcome"])
            if self.sent.get(attempt["id"]) in (state, "uncertain", "settled"):
                continue
            keys = ("id", "role", "purpose", "ordinal", "provider", "started", "repair")
            row = {k: attempt[k] for k in (*keys, "reconciled") if k in attempt}
            cost = attempt.get("cost", {}).get("usd")
            with suppress(TypeError, ValueError):
                row["cost"] = float(cost)
            yield row | {"state": state}

    def _observations(self, job):
        with self.jobs.store.transaction() as tx:
            rows = tx.db.execute(
                "SELECT rowid,* FROM automatic_observations_v1 WHERE job=? AND eligible=1"
                " AND rowid>? ORDER BY rowid",
                (job["id"], self.rows["automatic_observations_v1"]),
            ).fetchall()
            conflicts = tx.db.execute(
                "SELECT seq,body FROM automatic_outbox_v1 WHERE job=? AND kind='conflict'"
                " AND seq>?",
                (job["id"], self.rows["automatic_outbox_v1"]),
            ).fetchall()
        found = []
        for row in rows:
            fact = digest([row["revision"], *[row[k] for k in ("case_id", "side", "repetition")]])
            found.append({"fact": f"{fact}:{row['attempt']}", "digest": row["digest"]})
        # Both values of a local contradiction reach the decision service.
        for row in conflicts:
            fact = digest(["conflict", row["body"]])
            found += [{"fact": fact, "digest": "first"}, {"fact": fact, "digest": "second"}]
        if rows:
            self.rows["automatic_observations_v1"] = rows[-1]["rowid"]
        if conflicts:
            self.rows["automatic_outbox_v1"] = conflicts[-1]["seq"]
        return found

    def push(self, job, *, final=False):
        """Checkpoint first, then decide. A settled start always has a recoverable result."""
        # A final report never opens a reservation. The control plane releases unsent ones.
        charges = [c for c in self._charges(job) if not (final and c["state"] == "reserved")]
        if job["step"] != self.step or any(c["state"] == "settled" for c in charges):
            data = export_checkpoint(self.jobs, job)
            self.remote("put", "checkpoint", data)
            self.step = job["step"]
        self.call(
            charges=charges,
            observations=self._observations(job),
            events=[
                {"source": str(e["seq"]), "message": e["message"]}
                for e in job["events"]
                if e["seq"] > self.seen
            ],
            report=public(job),
        )
        self.seen = len(job["events"])
        self.sent.update({c["id"]: c["state"] for c in charges})

    def prepare(self):
        lease, jobs = self.lease, self.jobs
        if lease["checkpoint"]:
            data = self.remote("get", lease["checkpoint"])
            remaining = lease["remaining"] if lease["command"] else None
            job = import_checkpoint(jobs, data, lease["id"], lease["charges"], remaining)
            self.step, self.seen = job["step"], len(job["events"])
        else:
            request = {k: v for k, v in lease["request"].items() if k != "private"}
            job = jobs.create({**request, "action": "start"})
            require(job["id"] == lease["id"], "invalid_lease")
            lost = [c for c in lease["charges"] if c["state"] != "released"]
            require(not lost, "checkpoint_unavailable")
        command = lease["command"]
        if command and jobs.store.read(lease["id"])["state"] not in ACTIVE:
            revision = jobs.status(lease["id"])["revision"]
            jobs.change({**command, "id": lease["id"], "revision": revision})

    def run(self):
        done = threading.Event()
        pulse = threading.Thread(target=self.beat, args=(done,), daemon=True)
        pulse.start()
        token = None
        try:
            if self.lease["installation"]:
                secret = self.remote("source_token")["token"]
                token = repo_intake.TOKEN.set(secret)
            self.prepare()
            self.jobs.run(self.lease["id"])
            return self.finish()
        except Denied as error:
            if not self.alive():
                return None
            report = {"schema": "automatic-report/v1", "id": self.lease["id"], "state": "blocked"}
            report["reason"] = str(error).replace("_", " ").capitalize() + "."
            with suppress(Denied):  # The owner stopped it meanwhile.
                return self.remote("finish", report)
        finally:
            if token:
                repo_intake.TOKEN.reset(token)
            done.set()
            pulse.join(20)
            shutil.rmtree(state_directory(self.namespace, []), ignore_errors=True)

    def finish(self):
        key = self.lease["id"]
        report = self.jobs.status(key)
        if not self.alive():
            return None
        if report["download"]:
            packed = self.jobs.status(key, download=report["revision"])["zip"]
            self.remote("put", "bundle", base64.b64decode(packed))
        job = self.jobs.store.read(key)
        # A blocked transition happens outside a step, so send its facts before the decision.
        self.step = None
        self.push(job, final=True)
        return self.remote("finish", report)


class Worker:
    def __init__(self, api, token, *, heartbeat=HEARTBEAT, catalog=None):
        self.api, self.token, self.heartbeat = api, token, heartbeat
        self.catalog, self.engine = catalog, engine()

    def once(self):
        lease = self.api.claim(self.token, self.engine, self.catalog and self.catalog())
        if not lease:
            return False
        Session(self.api, self.token, lease, heartbeat=self.heartbeat).run()
        return True

    def serve(self, stop, *, idle=2):
        swept = None
        while not stop.is_set():
            if swept is None or time.monotonic() - swept >= ORPHAN_SWEEP:
                sweep_orphans()
                swept = time.monotonic()
            try:
                busy = self.once()
            except OSError:
                busy = False  # The control plane is unreachable. Nothing runs without it.
            if not busy:
                stop.wait(idle)


def sweep_orphans(age=86400 - ORPHAN_SWEEP):
    """Delete working copies that a killed worker left behind."""
    home = state_directory("managed-sweep", []).parent
    for folder in Path(home).glob("managed-*-*"):
        if folder.is_dir() and time.time() - folder.stat().st_mtime > age:
            shutil.rmtree(folder, ignore_errors=True)
