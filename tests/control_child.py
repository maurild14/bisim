"""A managed worker process for the recovery drill. Its scripted roles start no paid client.

Each launch appends one line to BISIM_DRILL_LOG. With BISIM_DRILL_HOLD set, the process stops
making progress after that many settled starts, so the drill can kill it between two effects.
"""

import os
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

from test_auto_jobs import JobsTests

from bisim import auto_agents
from bisim.control_http import Client
from bisim.control_worker import Session, Worker


def main():
    case = JobsTests("test_policy_delivery_is_current_across_consumers")
    case.setUp()
    log, hold = Path(os.environ["BISIM_DRILL_LOG"]), int(os.environ.get("BISIM_DRILL_HOLD", "9"))
    real = Session.push

    def launch(role, *args, **options):
        with log.open("a") as out:
            out.write(role + "\n")
        return case.launch(role, *args, **options)

    def push(session, job, **kw):
        real(session, job, **kw)
        if sum(a["outcome"] == "complete" for a in job["attempts"]) >= hold:
            log.with_suffix(".held").touch()
            time.sleep(600)

    with (
        patch.object(auto_agents, "launch", side_effect=launch),
        patch.object(auto_agents, "unchanged", return_value=True),
        patch("bisim.auto_flow.engine", return_value="e1"),
        patch("bisim.control_worker.engine", return_value="e1"),
        patch.object(Session, "push", push),
    ):
        token = os.environ.pop("BISIM_WORKER_TOKEN")
        Worker(Client(sys.argv[1]), token).serve(threading.Event(), idle=0.2)


if __name__ == "__main__":
    main()
