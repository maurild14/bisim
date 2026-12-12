"""Launch a durable comparison outside the caller's pipe or terminal."""

import os
import subprocess
import sys
from pathlib import Path

from .registry import Registry
from .source import ConfigurationError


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
