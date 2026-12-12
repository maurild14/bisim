"""A bounded model turn for the native client tests.

Only approved Bisim tool replies reach the next decision. No model prompt, path,
account state, or client transcript is forwarded to the decision function.
"""

import sys
from collections.abc import Callable
from http.server import ThreadingHTTPServer

ALLOWED = (
    "get_capabilities",
    "list_flows",
    "start_comparison",
    "get_status",
    "explain_difference",
    "list_runs",
)
Decision = tuple[str, dict] | str


class ModelServer(ThreadingHTTPServer):
    """Never print client metadata or a local traceback from a request thread."""

    failed = False

    def handle_error(self, request, client_address):
        # Windows clients can reset an idle socket when a session ends.
        if not isinstance(sys.exc_info()[1], ConnectionResetError):
            self.failed = True


class Dialogue:
    def __init__(self, decide: Callable[[dict | None], Decision]):
        self.decide = decide
        self.calls: list[tuple[str, dict]] = []
        self.answer = ""
        self.failure = False

    @property
    def identifier(self):
        return f"bisim_{len(self.calls)}"

    def advance(self, reply: dict | None):
        if self.answer or self.failure:
            return
        try:
            if self.calls and (not reply or "error" in reply):
                raise AssertionError("Missing or rejected tool result.")
            action = self.decide(reply)
            if isinstance(action, str):
                if not action.strip():
                    raise AssertionError("Expected a final answer.")
                self.answer = action
                return
            name, params = action
            if name not in ALLOWED or not isinstance(params, dict) or len(self.calls) >= 30:
                raise AssertionError("Unexpected request.")
            if name == "start_comparison" and any(previous == name for previous, _ in self.calls):
                raise AssertionError("Duplicate comparison.")
            self.calls.append((name, params))
        except Exception:  # noqa: BLE001 - withhold client payloads from test logs
            self.failure = True

    def verify(self, answer):
        if self.failure or not self.answer or self.answer != answer:
            raise AssertionError("The client did not return the completed Bisim answer.")
        return {"answer": answer}


def wholesale_decisions():
    """Use the actual result at each step, including IDs assigned by Bisim."""
    capabilities = yield "get_capabilities", {}
    if not capabilities["worker_ready"]:
        raise AssertionError("No active worker.")
    catalog = yield "list_flows", {}
    if not any(item["flow"] == "wholesale" for item in catalog["flows"]):
        raise AssertionError("Missing required flow.")
    receipt = yield "start_comparison", {"request_id": "checkout-dialogue", "flows": ["wholesale"]}
    run_id = receipt["run_id"]
    after = 0
    while True:
        status = yield "get_status", {"run_id": run_id, "after": after, "wait_seconds": 10}
        for event in status["events"]:
            if event["sequence"] != after + 1:
                raise AssertionError("Out-of-order progress.")
            after = event["sequence"]
        if status["exit_code"] is not None:
            break
    if status["verdict"] != "regression":
        raise AssertionError("Expected the hidden regression.")
    explanation = yield (
        "explain_difference",
        {"run_id": run_id, "flow": status["first_difference_flow"]},
    )
    step = explanation["first_difference"]["step"]
    observed = explanation["observations"]["candidate"]
    shown = observed["confirmation"] / 100
    stored = observed["stored_amount"] / 100
    omitted = ", ".join(status["coverage"]["omitted"])
    yield f"{run_id} at {step} showed USD {shown:g} but stored USD {stored:g}. Omitted {omitted}."
