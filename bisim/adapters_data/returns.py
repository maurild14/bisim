"""Trusted stdio example. Each distinct returned loan releases one copy."""

import json
import re
import sys
import time


def main():
    raw = sys.stdin.buffer.read(1025)
    request = json.loads(raw.decode("ascii"))
    if (
        len(raw) > 1024
        or raw != (json.dumps(request, sort_keys=True, separators=(",", ":")) + "\n").encode()
    ):
        raise ValueError
    expected = {
        "schema": "adapter/v2",
        "id": request["id"],
        "operation": "library.return",
        "deadline_ms": request["deadline_ms"],
        "cancel": "terminate",
        "capabilities": ["reset", "invoke", "observe"],
        "case": request["case"],
        "returns": ["north/17", "north/17"],
    }
    if (
        request != expected
        or not re.fullmatch("[0-9a-f]{32}", request["id"])
        or request["case"] not in ("control", "changed", "missing", "reset-failed")
        or type(request["deadline_ms"]) is not int
        or not time.time_ns() // 1_000_000 < request["deadline_ms"] <= 2**53 - 1
    ):
        raise ValueError

    receipt = None
    facts = []
    if request["case"] != "reset-failed":
        returned = set()
        receipt = request["id"]
        for loan in request["returns"]:
            returned.add(loan)
        count = len(request["returns"]) if request["case"] == "changed" else len(returned)
        if request["case"] != "missing":
            facts.append({"rule": "available", "type": "integer", "value": count})
    reply = {
        "schema": "reply/v2",
        "id": request["id"],
        "operation": "library.return",
        "capabilities": ["reset", "invoke", "observe"],
        "reset": receipt,
        "facts": facts,
    }
    sys.stdout.buffer.write(json.dumps(reply).encode() + b"\n")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, RecursionError):
        sys.exit(1)
