"""Launch a durable comparison outside the caller's pipe or terminal."""

import os
import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .connections import Access
from .coordinator import recover
from .project import work
from .registry import Registry
from .source import ConfigurationError


def listen(root: Path, client: str) -> dict:
    """Keep the coordinator independent of a short-lived agent process tree."""
    access = Access(root, client)
    access.check(write=True)
    reg = Registry(access.path.parent)
    recover(reg)
    token = secrets.token_hex(24)
    job = active = None
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            reg.poll_worker(access.owner, access.grant["id"], token)
            print(
                f"Bisim worker ready for {client}. Press Ctrl+C to stop.",
                file=sys.stderr,
                flush=True,
            )
            while True:
                try:
                    access.check(write=True)
                except ConfigurationError:
                    break
                pending = reg.poll_worker(access.owner, access.grant["id"], token)
                if job is not None and job.done():
                    job.result()
                    job = active = None
                if job is None and pending:
                    active = pending
                    job = pool.submit(work, root, pending)
                time.sleep(0.4)
        except KeyboardInterrupt:
            pass
        finally:
            reg.stop_worker(access.owner, token)
            if active:
                reg.cancel(active, actor="worker")
    return {"client": client, "worker": "stopped"}


def launch(root: Path, registry: Registry, run_id: str) -> None:
    try:
        _launch(root, run_id)
    except OSError:
        registry.finish(run_id, {"verdict": "inconclusive", "reason": "launch_failed"}, 4)
        raise ConfigurationError("Unable to start the local worker.") from None


def _launch(root: Path, run_id: str) -> None:
    flags = {}
    if os.name == "nt":
        flags["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        flags["start_new_session"] = True
    # Resolve the worker from the verifier installation, never from a candidate.
    subprocess.Popen(
        [sys.executable, "-E", "-s", "-m", "bisim.project", str(root), run_id],
        cwd=Path(__file__).resolve().parents[1],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **flags,
    )
