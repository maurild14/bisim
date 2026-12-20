"""Deterministic Temporal workflow for managed waits. PostgreSQL keeps every decision.

One workflow per job asks `tick` for the next database fact, then waits for a signal or a
timer. History holds identifiers and states only. Requires the `managed` extra.
"""

from __future__ import annotations

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.client import Client
from temporalio.common import RetryPolicy, WorkflowIDConflictPolicy
from temporalio.worker import Worker

QUEUE = "bisim-control-v1"
ROUNDS = 200


@workflow.defn(name="bisim-job-v1")
class JobWorkflow:
    def __init__(self):
        self.woken = False

    @workflow.signal
    def wake(self):
        self.woken = True

    @workflow.run
    async def run(self, tenant: str, job: str) -> str:
        for _ in range(ROUNDS):
            self.woken = False
            fact = await workflow.execute_activity(
                "tick",
                args=[tenant, job],
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(maximum_interval=timedelta(seconds=30)),
            )
            if fact["terminal"]:
                return fact["state"]
            try:
                await workflow.wait_condition(
                    lambda: self.woken, timeout=timedelta(seconds=fact["wait"])
                )
            except asyncio.TimeoutError:
                pass
        # Bound the history. The next run starts from the same database facts.
        workflow.continue_as_new(args=[tenant, job])


def activities(control):
    @activity.defn(name="tick")
    def tick(tenant: str, job: str) -> dict:
        from .repo_store import Denied

        try:
            return control.tick(tenant, job)
        except Denied as error:
            if str(error) == "record_unavailable":
                return {"state": "expired", "terminal": True, "wait": 0}
            raise

    return [tick]


async def dispatch(client, tenant, job):
    """Start the job's only workflow or wake the running one. Repeating it is safe."""
    await client.start_workflow(
        JobWorkflow.run,
        args=[tenant, job],
        id=f"{tenant}-{job}",
        task_queue=QUEUE,
        start_signal="wake",
        id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
    )


async def orchestrate(control, address, stop: threading.Event, *, namespace="default", idle=0.5):
    """Relay the outbox and serve workflow tasks until stopped. Run one or more replicas."""
    client = await Client.connect(address, namespace=namespace)
    loop = asyncio.get_running_loop()

    def deliver(tenant, job, kind):
        asyncio.run_coroutine_threadsafe(dispatch(client, tenant, job), loop).result(15)

    with ThreadPoolExecutor(8) as pool:
        async with Worker(
            client,
            task_queue=QUEUE,
            workflows=[JobWorkflow],
            activities=activities(control),
            activity_executor=pool,
        ):
            swept = 0.0
            while not stop.is_set():
                try:
                    if loop.time() - swept > 3600:
                        swept = loop.time()
                        await asyncio.to_thread(control.sweep)
                    sent = await asyncio.to_thread(control.relay, deliver)
                except Exception:  # noqa: BLE001 - undelivered rows stay in the outbox
                    sent = 0
                    await asyncio.sleep(2)
                if not sent:
                    await asyncio.sleep(idle)
