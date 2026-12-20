"""S06 capacity trial: ten tenants, 80% of demand from one, and a burst of 500 submissions.

Run from the repository root with `PYTHONPATH=".;tests" python scripts/qualify_capacity.py OUT`
(`.:tests` on POSIX). It starts one disposable PostgreSQL, the real HTTP service and real worker
leases. Workers inspect a small cached inventory and execute no repository code, so these
numbers measure the control plane and never a migration.
"""

import json
import os
import platform
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from control_fixture import Lab, postgres

from bisim.control import Control
from bisim.control_http import Client, Server
from bisim.control_objects import Objects
from bisim.repo_store import Denied, uid

TENANTS = [f"tenant-{n}" for n in range(10)]
TARGETS = {"receipt_p95": 2.0, "inventory_p95": 60.0, "first_run_p95": 120.0}
BODY = {
    "mode": "inspect",
    "language": "",
    "source": "https://github.com/demo/app/commit/" + "a" * 40,
}


def p95(values):
    ordered = sorted(values)
    return round(ordered[max(0, -(-95 * len(ordered) // 100) - 1)], 4) if ordered else None


def timed(action, *args):
    start = time.perf_counter()
    result = action(*args)
    return time.perf_counter() - start, result


def demand(count):
    """80% of the submissions come from the first tenant."""
    return [TENANTS[0] if n % 5 else TENANTS[1 + n // 5 % 9] for n in range(count)]


def workers(api, tokens, stop, done):
    def serve(token):
        while not stop.is_set():
            lease = api.claim(token, "capacity")
            if not lease:
                stop.wait(0.05)
                continue
            fence = lease["fence"]
            api.sync(token, fence, events=[{"source": "1", "message": "Reading the inventory"}])
            api.put(token, fence, "checkpoint", json.dumps(lease["request"]).encode() * 40)
            report = {"state": "inspected", "inventory": {"files": 12}}
            api.finish(token, fence, report)
            done.append((lease["tenant"], lease["id"], time.time()))

    return [threading.Thread(target=serve, args=(t,), daemon=True) for t in tokens]


def trial(owner, dsn, folder, *, cold):
    lab = Lab(owner, dsn, folder, tenants=TENANTS, max_queued=600, max_running=20)
    # A cold trial opens every database connection again. A warm one reuses the pool.
    control = lab.control if not cold else Control(dsn, Objects(folder, lab.keys), size=16)
    control.pool.queue.extend([None] * 8)
    server = Server(control)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    api = Client(f"http://127.0.0.1:{server.server_port}")
    tokens = [lab.worker(engine="capacity") for _ in range(12)]
    stop, done = threading.Event(), []
    if not cold:
        for tenant in TENANTS:
            api.view(lab.users[tenant], api.submit(lab.users[tenant], uid(), BODY)["id"])
        lab.sql("DELETE FROM bisim_control.jobs")
    result, crew = {"cold": cold}, []
    try:
        with ThreadPoolExecutor(32) as pool:
            # One hundred concurrent jobs across ten tenants.
            begun = time.time()
            first = list(
                pool.map(lambda t: timed(api.submit, lab.users[t], uid(), BODY), demand(100))
            )
            crew = workers(api, tokens, stop, done)
            for thread in crew:
                thread.start()
            while len(done) < 100 and time.time() - begun < 120:
                time.sleep(0.02)
            result["completed"] = len(done)
            result["inventory_p95"] = p95([at - begun for _, _, at in done])
            quiet = [at - begun for tenant, _, at in done if tenant != TENANTS[0]]
            loud = [at - begun for tenant, _, at in done if tenant == TENANTS[0]]
            result["quiet_tenants_last"], result["loud_tenant_last"] = (
                round(max(quiet), 3),
                round(max(loud), 3),
            )

            def burst(tenant):
                try:
                    return timed(api.submit, lab.users[tenant], uid(), BODY)
                except Denied as error:
                    return None, str(error)

            rows = list(pool.map(burst, demand(500)))
            accepted = [seconds for seconds, _ in rows if seconds is not None]
            result["burst_accepted"] = len(accepted)
            result["burst_refused"] = len(rows) - len(accepted)
            result["receipt_p95"] = p95([s for s, _ in first] + accepted)
            until = time.time() + 180
            while len(done) < 100 + len(accepted) and time.time() < until:
                time.sleep(0.05)
            result["drained"] = len(done) - 100
            result["drain_seconds"] = round(time.time() - until + 180, 2)
            waits = lab.sql("SELECT first_run-created FROM bisim_control.jobs WHERE first_run>0")
            result["first_run_p95"] = p95([float(w[0]) for w in waits])
            result["duplicates"] = len(done) - len({(t, j) for t, j, _ in done})
            result["alerts"] = control.metrics()["alerts"]
    finally:
        stop.set()
        for thread in crew:
            thread.join(10)
        server.shutdown()
        server.server_close()
        control.close()
    result["passed"] = (
        all(result[k] < limit for k, limit in TARGETS.items())
        and result["drained"] == result["burst_accepted"] == 500
        and result["duplicates"] == 0
        and result["quiet_tenants_last"] < result["loud_tenant_last"]
    )
    return result


def main():
    with postgres() as (owner, dsn):
        rows = []
        for cold in (True, True, True, False, False, False):
            with tempfile.TemporaryDirectory() as folder:
                rows.append(trial(owner, dsn, folder, cold=cold))
                print(json.dumps(rows[-1]), flush=True)
    report = {
        "schema": "capacity-trial/v1",
        "targets": TARGETS,
        "host": {"cpus": os.cpu_count(), "system": platform.system()},
        "workers": 12,
        "trials": rows,
        "passed": all(r["passed"] for r in rows),
    }
    Path(sys.argv[1]).write_text(json.dumps(report, indent=1) + "\n", encoding="utf8")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
