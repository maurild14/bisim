"""Strictly scoped tools over the same plans and workers as the terminal."""

import time
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from . import __version__
from .connections import Access
from .coordinator import FLOWS
from .disclosure import BLOCKED, check_payload
from .project import STEPS, make_plan, resolve
from .registry import Registry
from .sandbox import Sandbox
from .source import ConfigurationError

Flow = Literal["wholesale", "retail"]
Key = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")]
Revision = Annotated[str, Field(pattern=r"^[a-f0-9]{40}([a-f0-9]{24})?$")]


class Empty(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Start(Empty):
    request_id: Key
    flows: list[Flow] = Field(min_length=1, max_length=2)
    reference: Revision | None = None
    candidate: Revision | None = None


class Run(Empty):
    run_id: str = Field(pattern="^[a-f0-9]{32}$")


class Status(Run):
    after: int = Field(0, ge=0, le=2**53 - 1)
    wait_seconds: int = Field(
        0, ge=0, le=10, description="Wait up to this many seconds for completion. Default 0."
    )


class Explain(Run):
    flow: Flow


class Repeat(Run):
    request_id: Key


# The same schemas validate invocations and describe the interface to clients.
TOOLS = {
    "get_capabilities": (Empty, "Inspect the pinned revisions, permissions and limits.", False),
    "list_flows": (Empty, "List checkout flows and required evidence.", False),
    "list_runs": (Empty, "Recover ten recent runs by ID, selected flows and verdict.", False),
    "get_status": (Status, "Read progress after an event sequence, coverage and verdict.", False),
    "explain_difference": (Explain, "Read the first difference for one flow in USD cents.", False),
    "start_comparison": (Start, "Queue the selected flows. Retry with the same request ID.", True),
    "repeat_comparison": (Repeat, "Repeat the same plan on request with a fresh request ID.", True),
    "cancel_comparison": (Run, "Request cancellation of one owned run. Safe to repeat.", True),
}


def inventory(access: Access) -> list[dict]:
    return [
        {
            "name": name,
            "description": description,
            "inputSchema": model.model_json_schema(),
            "annotations": {"readOnlyHint": not write, "openWorldHint": False},
        }
        for name, (model, description, write) in TOOLS.items()
        if not (write and access.read_only)
    ]


def _summary(row: dict) -> dict:
    return {
        "run_id": row["id"],
        "flows": row["plan"]["flows"],
        "verdict": (row["result"] or {}).get("verdict"),
        **{k: row[k] for k in ("parent_id", "state", "stage", "exit_code", "cancel_requested")},
    }


def _status(access: Access, registry: Registry, inputs: Status) -> dict:
    deadline = time.monotonic() + inputs.wait_seconds
    while True:
        access.check()
        row, events = registry.owned_run(inputs.run_id, access.owner, inputs.after)
        remaining = deadline - time.monotonic()
        if row["exit_code"] is not None or row["cancel_requested"] or remaining <= 0:
            break
        # Never hold a registry transaction while the worker is writing.
        time.sleep(min(remaining, 0.4))
    _check_reader(row)
    result = row["result"] or {}
    return {
        **_summary(row),
        "events": events,
        "first_difference_flow": next(
            (case["flow"] for case in result.get("cases", []) if case["first_difference"]), None
        ),
        **{k: result.get(k) for k in ("reason", "coverage", "first_difference")},
    }


def _check_reader(row):
    for case in (row["result"] or {}).get("cases", []):
        for evidence in case.get("evidence", {}).values():
            if not evidence:
                continue
            if evidence.get("issue") == "invalid_evidence":
                raise ConfigurationError(BLOCKED)
            if "trace" in evidence:
                check_payload(evidence["trace"], "trace")


def _observations(evidence: dict) -> dict:
    # A missing reader is distinct from a successful read of zero rows. A
    # duplicate has no single order amount. Never send entire rows to a client.
    orders = evidence.get("orders")
    return {
        "review": evidence.get("review"),
        "confirmation": evidence.get("confirmation"),
        "order_count": len(orders) if orders is not None else None,
        "stored_amount": orders[0].get("amount") if orders and len(orders) == 1 else None,
    }


def _queue(access, registry, inputs, prior=None):
    if prior:
        flows = prior["plan"]["flows"]
    else:
        flows = inputs.flows
        if len(set(flows)) != len(flows):
            raise ConfigurationError("Select each flow once.")
        for side in ("reference", "candidate"):
            if getattr(inputs, side) not in (None, access.profile[side]):
                raise ConfigurationError("Revision outside the approved project profile.")
    sources = resolve(access.root, access.profile)
    plan = make_plan(
        sources,
        access.profile["folder"],
        "compare",
        flows,
        [],
        Sandbox().diagnose(),
        candidate_folder=access.profile.get("candidate_folder"),
    )
    if prior and prior["plan"] != plan:
        raise ConfigurationError("Plan changed. Request a fresh comparison.")
    access.check(write=True)
    row, _ = registry.register(
        plan,
        inputs.request_id,
        prior["id"] if prior else None,
        owner=access.owner,
        grant=access.grant["id"],
    )
    return _summary(row)


def invoke(access: Access, name: str, arguments: dict) -> dict:
    payload = _invoke(access, name, arguments)
    if name not in ("get_capabilities", "list_flows"):
        check_payload(payload)
    return payload


def _invoke(access: Access, name: str, arguments: dict) -> dict:
    model, _, write = TOOLS[name]
    access.check(write=write)
    inputs = model.model_validate(arguments)
    if name == "get_capabilities":
        return {
            "engine": __version__,
            "client": access.client,
            "worker_ready": Registry(access.path.parent).worker_ready(
                access.owner, access.grant["id"]
            ),
            "project": access.path.parent.name[:16],
            "revisions": {side: access.profile[side] for side in ("reference", "candidate")},
            "permissions": [entry["name"] for entry in inventory(access)],
            "limits": {"active": 1, "recent_runs": 10, "max_reply_bytes": 16384},
            "evidence": ["review", "confirmation", "orders", "screenshot_digest_match"],
        }
    if name == "list_flows":
        return {
            "flows": [
                {"flow": flow, "steps": STEPS, "required": ["review", "confirmation", "sqlite"]}
                for flow in FLOWS
            ]
        }
    registry = Registry(access.path.parent)
    if name == "list_runs":
        return {"runs": [_summary(row) for row in registry.owned_runs(access.owner)]}
    if name == "start_comparison":
        return _queue(access, registry, inputs)
    if name == "get_status":
        return _status(access, registry, inputs)
    row, _ = registry.owned_run(inputs.run_id, access.owner)
    if name == "cancel_comparison":
        return _summary(registry.cancel(inputs.run_id, actor="mcp"))
    if name == "repeat_comparison":
        return _queue(access, registry, inputs, row)
    _check_reader(row)
    result = row["result"] or {}
    case = next((case for case in result.get("cases", []) if case["flow"] == inputs.flow), None)
    if not case:
        raise ConfigurationError("No evidence available for that flow.")
    diff = case["first_difference"]
    preceding = STEPS[:4] if diff and diff["step"] == "Save" else STEPS[:3] if diff else []
    return {
        **_summary(row),
        "preceding_steps": preceding,
        "unit": "USD cents for money",
        "observations": {
            side: _observations(observation)
            for side, observation in case["evidence"].items()
            if observation
        },
        "evidence_refs": [
            f"cases/{inputs.flow}/{side}"
            for side, observation in case["evidence"].items()
            if observation
        ],
        **{
            k: case[k]
            for k in (
                "flow",
                "verdict",
                "reason",
                "coverage",
                "first_difference",
                "screenshots_match",
            )
        },
    }
