"""Review bounded synthetic observations supplied by an operator's external harness."""

import json
import os
import re

from . import inventory

MAX_STEPS = 32
MAX_SLOTS = 16
EXPECTED_EFFECTS = {"none", "read", "write"}
STEP_KEYS = {"actor", "branch", "checkpoint", "operation", "effect"}


def _fields(item, keys):
    if type(item) is not dict or item.keys() != keys:
        raise ValueError


def _array(item, maximum, minimum=0):
    if type(item) is not list or not minimum <= len(item) <= maximum:
        raise ValueError
    return item


def _integer(item, minimum, maximum):
    if type(item) is not int or not minimum <= item <= maximum:
        raise ValueError
    return item


def _step(item, nodes, planned):
    extra = "required" if planned else "observations"
    _fields(item, STEP_KEYS | {extra})
    if item["operation"] not in nodes:
        raise ValueError
    if item["effect"] not in (EXPECTED_EFFECTS if planned else EXPECTED_EFFECTS | {"unknown"}):
        raise ValueError
    for name in ("actor", "branch", "checkpoint"):
        _integer(item[name], 1, 32)
    if planned:
        slots = [_integer(slot, 1, 32) for slot in _array(item[extra], MAX_SLOTS, 1)]
        values = sorted(slots)
    else:
        slots = []
        values = []
        for obs in _array(item[extra], MAX_SLOTS):
            _fields(obs, {"slot", "value"})
            slots.append(_integer(obs["slot"], 1, 32))
            if type(obs["value"]) is not bool:
                _integer(obs["value"], -1024, 1024)
            values.append({"slot": obs["slot"], "value": obs["value"]})
        values.sort(key=lambda row: row["slot"])
    if len(set(slots)) != len(slots):
        raise ValueError
    return {**{k: item[k] for k in sorted(STEP_KEYS)}, extra: values}


def _decision(plan, metadata, histories):
    if len(histories) != 2:
        return "missing_run"
    if metadata[0][0] == metadata[1][0]:
        return "reused_reset"
    if metadata[0][1:] != metadata[1][1:]:
        return "different_controls"
    for history in histories:
        if len(history) != len(plan):
            return "history_mismatch"
        for step, expected in zip(history, plan):
            if step["effect"] == "unknown":
                return "unknown_effect"
            if any(step[k] != expected[k] for k in STEP_KEYS):
                return "history_mismatch"
            slots = [obs["slot"] for obs in step["observations"]]
            if slots != expected["required"]:
                return "observation_scope_mismatch"
    # JSON equality distinguishes a logical flag from an integer with the same value.
    if json.dumps(histories[0], sort_keys=True) != json.dumps(histories[1], sort_keys=True):
        return "unstable_reference"
    return "matching_histories"


def review(source_graph, evidence_path):
    """Review evidence for a pinned discovery graph. Never invoke a harness."""
    try:
        path = inventory._local_path(os.fspath(evidence_path))
        data = inventory._json(inventory._read(path).decode("utf8"))
        _fields(data, {"schema_version", "graph_digest", "steps", "runs"})
        _integer(data["schema_version"], 1, 1)
        if (
            not re.fullmatch(r"[a-f0-9]{64}", data["graph_digest"])
            or data["graph_digest"] != source_graph["digest"]
        ):
            raise ValueError
        nodes = {
            n["id"]
            for n in source_graph["nodes"]
            if n["kind"] == "operation" and re.fullmatch(r"n[1-9][0-9]{0,3}", n["id"])
        }
        plan = [_step(s, nodes, True) for s in _array(data["steps"], MAX_STEPS, 1)]
        metadata = []
        histories = []
        for run in _array(data["runs"], 2):
            _fields(run, {"reset", "seed", "clock", "steps"})
            metadata.append(
                (
                    _integer(run["reset"], 1, 64),
                    _integer(run["seed"], 0, 65535),
                    _integer(run["clock"], 0, 65535),
                )
            )
            histories.append([_step(s, nodes, False) for s in _array(run["steps"], MAX_STEPS)])
        reason = _decision(plan, metadata, histories)
        return {
            "schema_version": 1,
            "provenance": "operator_supplied",
            "state": "stable" if reason == "matching_histories" else "blocked",
            "reason": reason,
            "graph_digest": source_graph["digest"],
            "steps": plan,
            "runs": [{"steps": history} for history in histories],
        }
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        raise ValueError("invalid_observations") from None


def retry_scope(retry, control, holdout, slot):
    """Challenge a proposed invariant on a single measured logical effect."""
    _integer(slot, 1, 32)
    records = (retry, control, holdout)
    if any(
        r["schema"] != "flow-observations/v2"
        or r["state"] != "stable"
        or r["graph_id"] != retry["graph_id"]
        for r in records
    ):
        raise ValueError
    histories = [r["evidence"]["runs"][0]["steps"] for r in records]
    baseline, counter, hidden = histories
    operation = baseline[-1]["operation"]

    def context(step):
        return step["actor"], step["branch"]

    def value(step):
        if step["operation"] != operation or step["effect"] != "write":
            raise ValueError
        values = {obs["slot"]: obs["value"] for obs in step["observations"]}
        return values[slot]

    def repeat(history):
        if len(history) < 2 or context(history[-2]) != context(history[-1]):
            raise ValueError
        first, second = map(value, history[-2:])
        if type(first) is not type(second) or first != second:
            raise ValueError
        return first

    expected = repeat(baseline)
    alternative = value(counter[-1])
    if (
        baseline[-1]["actor"] == counter[-1]["actor"]
        or baseline[-1]["branch"] != counter[-1]["branch"]
        or baseline[-1]["branch"] == hidden[-1]["branch"]
        or baseline[-1]["actor"] != hidden[-1]["actor"]
        or type(expected) is not type(alternative)
        or alternative == expected
        or type(repeat(hidden)) is not type(expected)
    ):
        raise ValueError

    # A different checkpoint number alone cannot create an independent challenge.
    def path(history):
        return [(s["operation"], s["effect"], *context(s)) for s in history]

    if path(hidden) in (path(baseline), path(counter)):
        raise ValueError
    return {
        "operation": operation,
        "rule": "retry_preserves_slot",
        "slot": slot,
        "controls": ["retry", "different_context"],
        "required_effects": ["stable_repeated_value", "distinct_control_value"],
        "assumptions": ["operator_supplied_resets", "synthetic_inputs", "same_logical_request"],
        "exclusions": ["independent_execution", "unobserved_effects", "target_behavior"],
    }
