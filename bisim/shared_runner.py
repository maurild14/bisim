"""Single trusted pool worker. Only synthetic store bytes reach the sandbox."""

from pathlib import Path

from .comparison import check_reference
from .coordinator import FLOWS
from .project import DEFAULT_STORE, FLASK_STORE, restore
from .sandbox import Sandbox
from .shared import LocalCoordinator, Scope
from .source import ConfigurationError


def run_once(coordinator: LocalCoordinator, scope: Scope, key: bytes, root: Path) -> bool:
    """Consume at most one job. Never resume an interrupted checkout."""
    lease = coordinator.claim(scope, key)
    if lease is None:
        return False

    def check_lease():
        # Sandbox calls this between operations and while collecting browser output.
        coordinator.renew(scope, key, lease)
        return False

    try:
        sandbox = Sandbox(check_lease)
        sandbox.lease = lease.job
        if sandbox.diagnose() != lease.plan["runtime"]:
            raise ConfigurationError("Checkout runtime changed.")
        plan = dict(lease.plan, folder=DEFAULT_STORE)
        if plan["candidate"]["router"] == "flask":
            plan["candidate_folder"] = FLASK_STORE
        stores, _ = restore(root, plan)
        observations = {}
        for flow in FLOWS:
            first = sandbox.observe(stores["reference"], flow, reader=True)
            repeat = sandbox.observe(stores["reference"], flow, reader=True)
            candidate = None
            if check_reference(flow, first, repeat) is None:
                candidate = sandbox.observe(stores["candidate"], flow, reader=True)
            observations[flow] = (first, repeat, candidate)
        coordinator.finish(scope, key, lease, observations)
    except PermissionError:
        # The worker has lost authority. Its results must never be committed.
        raise
    except Exception:  # noqa: BLE001 - withhold untrusted browser errors
        coordinator.finish(scope, key, lease, None)
        raise ConfigurationError("Shared checkout failed. Inspect the trusted setup.") from None
    return True
