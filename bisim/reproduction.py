"""Opt-in checkout diagnostics on pinned synthetic fixtures. Never publishes a result."""

import json
from pathlib import Path

from .cli import Parser
from .comparison import check_reference, compare
from .coordinator import FLOWS
from .project import DEFAULT_STORE, STEPS
from .sandbox import Sandbox
from .source import ConfigurationError, project_root, snapshot

REFERENCE = "4968138589ce6ce2147d1168fc5ed8fe22587bc8"
CANDIDATES = {
    rev[:7]: rev
    for rev in (
        "1c9ef4974a7130da15570a503ce5e9c1de97f43a",
        "6e4c39e24fb065c7b1c24dd8591fff769536228e",
        "bf8275676adadb74ab8e3171a45a2bb5eed37a9b",
        "994423313e840a6bf1331ee2197fb993ae1cd762",
        "340d823e8f56362bd863be5dde5ca303c7140e30",
        "fcccaeb668cade97ab481d8ce986ce63f18976a1",
    )
}
DIRECT = ["select_customer", "review", "save", "confirm"]
BEFORE_SAVE = ["select_customer", "review_initial", "back", "review"]


def _trial(engine, stores, flow, direct):
    def observe(side):
        raw = engine.observe(
            stores[side], flow, reader=True, experiment="direct" if direct else None
        )
        if raw.get("issue") is None:
            if direct and raw.get("steps") != DIRECT:
                return {"issue": "invalid_evidence"}
            if not direct and "trace" not in raw:
                return {"issue": "invalid_evidence"}
        return raw

    first, repeat = observe("reference"), observe("reference")
    case = check_reference(flow, first, repeat) or compare(
        flow, first, repeat, observe("candidate")
    )
    return {key: case[key] for key in ("verdict", "reason", "coverage", "first_difference")}


def reduce_checkout(engine, stores, flow):
    """Only the initial review and Back can be removed without changing the operation."""
    original = _trial(engine, stores, flow, False)
    report = {"original": original, "trials": [], "steps": STEPS.copy(), "shortened": False}
    difference = original["first_difference"]
    if not original["coverage"]["complete"] or not difference or difference["actual"] is False:
        # The comparator redacts unknown identifiers as False. Equality is then unknowable.
        return report
    for _ in range(2):
        try:
            trial = _trial(engine, stores, flow, True)
        except (ConfigurationError, OSError):
            report["interrupted"] = True
            return report
        report["trials"].append(trial)
        if not trial["coverage"]["complete"]:
            return report
    if all(trial["first_difference"] == difference for trial in report["trials"]):
        report.update(steps=DIRECT.copy(), shortened=True)
    return report


def _route(raw):
    if type(raw) is not dict or set(raw) != {
        "script_body_bytes",
        "unnamed_buttons",
        "missing_metadata",
    }:
        return None
    if not all(type(value) is int and 0 <= value < 2**53 for value in raw.values()):
        return None
    if not raw["script_body_bytes"] or raw["missing_metadata"] > 2:
        return None
    return raw


def preview_save(engine, stores, flow):
    """Join two dry runs of one intent. Neither browser receives a Save click."""
    sides = {}
    reference_total = None
    for side in ("reference", "candidate"):
        raw = engine.observe(stores[side], flow, reader=True, experiment="preview-save")
        if side == "reference":
            reference_total = raw.get("review")
        mapped = (
            raw.get("mapped") is True
            and raw.get("issue") is None
            and raw.get("steps") == BEFORE_SAVE
            and raw.get("confirmation") is None
            and raw.get("orders") is None
            and type(raw.get("review")) is int
            and 0 <= raw["review"] <= 999999999
            and raw["review"] == reference_total
        )
        sides[side] = {
            "mapped": mapped,
            "ambiguous": raw.get("issue") == "ambiguous",
            "route": _route(raw.get("route")),
        }
    baseline, candidate = (sides[side]["route"] for side in ("reference", "candidate"))
    above = None
    if baseline and candidate:
        above = [key for key in baseline if candidate[key] > baseline[key]]
    return {
        "intent": "save",
        "mapped": all(side["mapped"] for side in sides.values()),
        "sides": sides,
        "above_reference": above,
    }


def main():
    parser = Parser(prog="python -m bisim.reproduction", description=__doc__)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--candidate", required=True, choices=CANDIDATES)
    parser.add_argument("--flow", required=True, choices=FLOWS)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--reduce", action="store_true", help="Replay synthetic orders on fresh data")
    mode.add_argument(
        "--preview-save", action="store_true", help="Check both mappings without Save"
    )
    try:
        args = parser.parse_args()
        root = project_root(args.project)
        engine = Sandbox()
        engine.diagnose()
        revisions = {"reference": REFERENCE, "candidate": CANDIDATES[args.candidate]}
        stores = {side: snapshot(root, rev, DEFAULT_STORE) for side, rev in revisions.items()}
        if any(store.revision != revisions[side] for side, store in stores.items()):
            raise ConfigurationError("Unexpected fixture revision.")
        if args.preview_save:
            report = preview_save(engine, stores, args.flow)
            code = 0 if report["mapped"] else 2
        else:
            report = reduce_checkout(engine, stores, args.flow)
            code = {"pass": 0, "regression": 1, "inconclusive": 2}[report["original"]["verdict"]]
        print(json.dumps({**revisions, "flow": args.flow, **report}, sort_keys=True))
        return code
    except KeyboardInterrupt:
        return 5
    except (OSError, ConfigurationError):
        print("Check --help, the trusted image and the full pilot clone.")
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
