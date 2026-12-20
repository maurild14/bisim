"""One disposable PostgreSQL 17 for the control plane suites. Loopback port, random password."""

import base64
import contextlib
import secrets
import subprocess
import time
from pathlib import Path

import psycopg

from bisim.control import Control, token_for
from bisim.control_objects import Objects
from bisim.repo_store import uid
from bisim.transfer_postgres import IMAGE

ROOT = Path(__file__).resolve().parents[1]


def docker(*args):
    return subprocess.run(
        ["docker", *args], check=True, capture_output=True, text=True, timeout=120
    ).stdout.strip()


@contextlib.contextmanager
def postgres():
    password = secrets.token_hex(24)
    cid = docker(
        *("run", "-d", "--rm", "--pull=never", "--label=org.bisim.control=1", "--memory=384m"),
        *("--tmpfs", "/var/lib/postgresql/data:rw,size=256m", "-p", "127.0.0.1::5432"),
        *("-e", "POSTGRES_PASSWORD=" + password, IMAGE, "-c", "max_connections=60"),
        *("-c", "fsync=off", "-c", "shared_buffers=48MB"),
    )
    try:
        port = docker("port", cid, "5432/tcp").splitlines()[0].rsplit(":", 1)[1]
        dsn = f"host=127.0.0.1 port={port} dbname=postgres user="
        owner = dsn + "postgres password=" + password
        for _ in range(120):
            try:
                with psycopg.connect(owner, autocommit=True, connect_timeout=2) as db:
                    db.execute("SELECT 1")
                break
            except psycopg.Error:
                time.sleep(0.5)
        with psycopg.connect(owner, autocommit=True) as db:
            schema = (ROOT / "scripts/control.sql").read_text()
            db.execute(schema)
            db.execute(schema)  # A second application changes nothing.
            db.execute(
                f"CREATE ROLE bisim_service LOGIN NOINHERIT PASSWORD '{password}'"
                " IN ROLE bisim_app, bisim_scheduler"
            )
        yield owner, dsn + "bisim_service password=" + password
    finally:
        docker("rm", "-f", cid)


class Lab:
    """Tenants, grants and workers provisioned by the owner, never by the service."""

    def __init__(self, owner, dsn, folder, tenants=("north", "south"), **limits):
        self.owner = owner
        self.keys = {t: base64.b64encode(secrets.token_bytes(32)).decode() for t in tenants}
        self.folder = Path(folder)
        self.dsn = dsn
        self.control = Control(dsn, Objects(self.folder, self.keys))
        self.users, self.ids = {}, {}
        with psycopg.connect(owner, autocommit=True) as db:
            db.execute("TRUNCATE bisim_control.tenants CASCADE")
            db.execute("TRUNCATE bisim_control.workers, bisim_control.outbox CASCADE")
            db.execute("UPDATE bisim_control.fair_clock SET v=0")
            for tenant in tenants:
                db.execute("INSERT INTO bisim_control.tenants(tenant) VALUES(%s)", (tenant,))
                for key, value in limits.items():
                    db.execute(f"UPDATE bisim_control.tenants SET {key}=%s", (value,))
                self.users[tenant] = self.grant(tenant)

    def sql(self, text, args=()):
        with psycopg.connect(self.owner, autocommit=True) as db:
            result = db.execute(text, args)
            return result.fetchall() if result.description else result.rowcount

    def grant(self, tenant, scopes=("read", "start", "operate"), ttl=3600):
        key = uid()
        token, verifier = token_for("u", tenant, key)
        self.sql(
            "INSERT INTO bisim_control.access_grants VALUES(%s,%s,%s,%s,%s,%s)",
            (tenant, key, "person", verifier, list(scopes), time.time() + ttl),
        )
        self.ids[token] = key
        return token

    def worker(self, tenant=None, capabilities=("inspect", "compare", "migrate"), **over):
        key = uid()
        token, verifier = token_for("w", "managed", key)
        row = {"providers": ["codex", "claude"], "runtimes": ["runsc"], "engine": "e1"} | over
        self.sql(
            "INSERT INTO bisim_control.workers VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                *(key, tenant, verifier, row["runtimes"], list(capabilities)),
                *(row["providers"], row["engine"], time.time() + 3600),
            ),
        )
        self.ids[token] = key
        return token
