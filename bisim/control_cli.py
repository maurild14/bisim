"""Operate the managed control plane. Secrets come from the environment, never from arguments."""

import argparse
import asyncio
import json
import os
import re
import signal
import sys
import threading
import time
from pathlib import Path

from .repo_store import Denied, require, uid

GRANT = ("read", "start", "operate")


def control():
    from .control import Control
    from .control_objects import Objects

    folder = Path(os.environ["BISIM_OBJECTS"])
    require(folder.is_absolute() and folder.is_dir(), "objects_directory_required")
    keys = json.loads(os.environ["BISIM_TENANT_KEYS"])
    return Control(os.environ["DATABASE_URL"], Objects(folder, keys))


def issuer():
    """GitHub App credentials are optional. Without them private sources stay unavailable."""
    if "BISIM_GITHUB_APP_ID" not in os.environ:
        return None
    from .github_app import issuer as build

    pem = Path(os.environ["BISIM_GITHUB_APP_KEY_FILE"]).read_bytes()
    return build(os.environ["BISIM_GITHUB_APP_ID"], pem)


def funnel(owner):
    """Every accepted input by outcome. Open, stopped and blocked jobs are not successes.

    Blocker text belongs to tenants, so the service login cannot read it across them.
    """
    import psycopg

    with psycopg.connect(owner) as db:
        rows = db.execute(
            "SELECT capability,state,eligibility,reason,count(*) FROM bisim_control.jobs"
            " GROUP BY 1,2,3,4 ORDER BY 5 DESC,1,2,3,4"
        ).fetchall()
    keys = ("capability", "state", "eligibility", "reason", "jobs")
    return {
        "schema": "control-funnel/v1",
        "inputs": sum(r[4] for r in rows),
        "successes": sum(r[4] for r in rows if r[2] == "verified"),
        "outcomes": [dict(zip(keys, r, strict=True)) for r in rows],
    }


def provision(args):
    """Owner operations. They use a separate database login that the service never holds."""
    import psycopg

    from .control import token_for

    now = time.time()
    with psycopg.connect(os.environ["BISIM_CONTROL_OWNER_URL"], autocommit=True) as db:
        db.execute("SET search_path TO bisim_control")
        if args.operation == "tenant":
            db.execute(
                "INSERT INTO tenants(tenant,weight,max_running,max_queued,max_daily_starts)"
                " VALUES(%s,%s,%s,%s,%s) ON CONFLICT (tenant) DO UPDATE SET weight=excluded.weight,"
                " max_running=excluded.max_running, max_queued=excluded.max_queued,"
                " max_daily_starts=excluded.max_daily_starts",
                (args.tenant, args.weight, args.running, args.queued, args.daily_starts),
            )
            return {"tenant": args.tenant}
        if args.operation == "grant":
            key = uid()
            token, verifier = token_for("u", args.tenant, key)
            db.execute(
                "INSERT INTO access_grants VALUES(%s,%s,%s,%s,%s,%s)",
                (args.tenant, key, args.subject, verifier, args.scope, now + args.days * 86400),
            )
            return {"grant": key, "token": token}
        if args.operation == "worker":
            key = uid()
            token, verifier = token_for("w", args.tenant or "managed", key)
            db.execute(
                "INSERT INTO workers VALUES(%s,%s,%s,%s,%s,%s,'',%s)",
                (
                    *(key, args.tenant, verifier, args.runtime, args.capability),
                    *(args.provider, now + args.days * 86400),
                ),
            )
            return {"worker": key, "token": token}
        if args.operation == "repository":
            require(re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", args.project), "invalid_input")
            db.execute(
                "INSERT INTO repositories VALUES(%s,%s,%s,%s) ON CONFLICT (tenant,project)"
                " DO UPDATE SET installation=excluded.installation,expires=excluded.expires",
                (args.tenant, args.project, args.installation, now + args.days * 86400),
            )
            return {"repository": args.project}
        changed = db.execute(
            "UPDATE access_grants SET revoked=%s WHERE id=%s AND revoked IS NULL", (now, args.id)
        ).rowcount
        changed += db.execute(
            "UPDATE workers SET revoked=%s WHERE id=%s AND revoked IS NULL", (now, args.id)
        ).rowcount
        require(changed == 1, "record_unavailable")
        return {"revoked": args.id}


def register(commands):
    tenant = commands.add_parser("tenant", help="Create a tenant or change its limits")
    tenant.add_argument("tenant")
    tenant.add_argument("--weight", type=float, default=1)
    tenant.add_argument("--running", type=int, default=10)
    tenant.add_argument("--queued", type=int, default=100)
    tenant.add_argument("--daily-starts", type=int, default=200)
    grant = commands.add_parser("grant", help="Issue one expiring access token")
    grant.add_argument("tenant")
    grant.add_argument("subject")
    grant.add_argument("--scope", action="append", choices=GRANT, required=True)
    worker = commands.add_parser("worker", help="Register one worker and issue its token")
    worker.add_argument("--tenant")
    worker.add_argument("--runtime", action="append", choices=("runsc", "desktop"), required=True)
    worker.add_argument(
        "--capability", action="append", choices=("inspect", "compare", "migrate"), required=True
    )
    worker.add_argument("--provider", action="append", choices=("codex", "claude"), default=[])
    repository = commands.add_parser("repository", help="Authorize one private repository")
    repository.add_argument("tenant")
    repository.add_argument("project")
    repository.add_argument("installation", type=int)
    for item in (grant, worker, repository):
        item.add_argument("--days", type=float, default=7)
    commands.add_parser("revoke", help="Revoke a grant or worker now").add_argument("id")
    serve = commands.add_parser("serve", help="Serve the HTTP API behind a TLS proxy")
    serve.add_argument("--port", type=int, default=8080)
    serve.add_argument("--host", default="127.0.0.1")
    run = commands.add_parser("work", help="Run one managed worker")
    run.add_argument("origin")
    temporal = commands.add_parser("orchestrate", help="Relay the outbox to Temporal workflows")
    temporal.add_argument("address")
    temporal.add_argument("--namespace", default="default")
    commands.add_parser("coordinate", help="Recover and expire jobs without Temporal")
    commands.add_parser("metrics", help="Show queue, lag, spend and alerts")
    commands.add_parser("funnel", help="Count every accepted job by outcome and blocker")
    commands.add_parser("sweep", help="Apply retention once")


def main(argv):
    parser = argparse.ArgumentParser(prog="bisim control", description=__doc__)
    register(parser.add_subparsers(dest="operation", required=True))
    args = parser.parse_args(argv)
    stop = threading.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: stop.set())
    try:
        result = _run(args, stop)
    except Denied as error:
        result = {"error": str(error)}
    except KeyError as error:
        result = {"error": "Set " + str(error.args[0])}
    except ImportError:
        result = {"error": "Install the managed extra."}
    if result is not None:
        print(json.dumps(result, default=float))
    if result and "error" in result:
        return 3
    return 1 if result and result.get("alerts") else 0


def _run(args, stop):
    if args.operation == "funnel":
        return funnel(os.environ["BISIM_CONTROL_OWNER_URL"])
    if args.operation in ("tenant", "grant", "worker", "repository", "revoke"):
        return provision(args)
    if args.operation == "work":
        from .auto_jobs import capabilities
        from .control_http import Client
        from .control_worker import Worker

        token = os.environ.pop("BISIM_WORKER_TOKEN")
        Worker(Client(args.origin), token, catalog=capabilities).serve(stop)
        return None
    plane = control()
    if args.operation == "metrics":
        return plane.metrics()
    if args.operation == "sweep":
        return {"expired_objects": plane.sweep()}
    if args.operation == "serve":
        from .control_http import Server

        server = Server(plane, (args.host, args.port), issuer())
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        stop.wait()
        server.shutdown()
        return None
    if args.operation == "orchestrate":
        from .control_temporal import orchestrate

        asyncio.run(orchestrate(plane, args.address, stop, namespace=args.namespace))
        return None
    swept = 0.0
    while not stop.wait(1):
        try:
            plane.relay(lambda *_: None)
            plane.coordinate()
            if time.monotonic() - swept > 3600:
                swept = time.monotonic()
                plane.sweep()
        except Exception:  # noqa: BLE001 - the next pass reads the same committed facts
            print("Control plane unavailable. Retrying.", file=sys.stderr)
            stop.wait(5)
    return None
