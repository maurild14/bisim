"""Run real C1/C2 trials from private prepared image recipes via public Bisim commands."""

import argparse
import json
import os
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

from scripts.qualification_pack import KINDS, SINGLETON, echo, filters

PAIRS = {"C1": ("jq", "gojq"), "C2": ("httpbin", "go-httpbin")}


def group(pair, probes, mode):
    """Exercise related assertions in one interaction per case on each fresh generation."""
    grouped = []
    for index, kind in enumerate(KINDS):
        if pair == "C2":
            interactions = [probes[0]["cases"][index], probes[1]["cases"][index]]
        else:
            shared = probes[0]["cases"]
            interactions = [shared[2 * index], shared[2 * index + 1]]
            if mode == "strict":
                interactions.extend([probes[1]["cases"][index], shared[6 + 2 * index]])
                interactions.append(shared[-1])
        case = {
            "id": pair.lower() + "." + kind,
            "kind": kind,
            "actor": "operator",
            "entity": "sample",
            "steps": [],
            "rules": [],
        }
        for i, probe in enumerate(interactions):
            step = f"action{i}"
            item = deepcopy(probe["steps"][0])
            item["id"] = step
            case["steps"].append(item)
            for rule in probe["rules"]:
                r = {**rule, "step": step}
                if pair == "C2" and r["id"] == "tags":
                    if mode in ("compatible", "fault"):
                        r.update(SINGLETON)
                    elif mode == "swapped" and isinstance(r["expected"], str):
                        r["expected"] = [r["expected"]]
                r["id"] = step + "." + r["id"]
                case["rules"].append(r)
        grouped.append(case)
    if pair == "C1" and mode == "fault":
        # The truncation fault invalidates both repeated-value controls. Keep the
        # original cases and add a nonempty control that does not repeat a row.
        one = deepcopy(grouped[0])
        one["id"] = "c1.single"
        for step in one["steps"]:
            for side in ("source", "target"):
                binding = step[side]
                if binding["channel"] == "file":
                    container, key = binding["files"], "sample.json"
                else:
                    container, key = binding, "stdin"
                payload = json.loads(container[key])
                payload["items"] = payload["items"][:1]
                container[key] = json.dumps(payload)
        for rule in one["rules"]:
            if rule["path"] == "/stdout":
                rule["expected"] = json.dumps(json.loads(rule["expected"])[:1]) + "\n"
        grouped.append(one)
    return {
        "schema": "scope/v1",
        "selected": ["probe"],
        "operations": [{"schema": "operation/v3", "id": "probe", "cases": grouped}],
    }


def record(path, data):
    with path.open("x", encoding="utf8") as f:
        json.dump(data, f, ensure_ascii=True)
    return str(path)


def validate_outcome(pair, mode, result):
    """Unexpected regressions and incomplete observations must never pass a trial."""
    if not result["coverage"]["complete"] or not result["checks"]:
        raise ValueError("The requested comparisons are incomplete.")
    if mode == "compatible" or (mode == "swapped" and pair == "C1"):
        if result["verdict"] != "pass" or not all(row["matched"] for row in result["checks"]):
            raise ValueError("The compatibility control did not pass.")
        return
    if result["verdict"] != "regression" or not result.get("violations"):
        raise ValueError("No discrepancy was proved.")
    violations = result["violations"]
    if pair == "C2":
        expected, observed = "blue", ["blue"]
        if mode == "swapped":
            expected, observed = observed, expected
        if mode == "fault":
            expected, observed = ["blue", "red"], ["blue"]
        if all(v["path"] == "/body/args/tag" for v in violations) and any(
            v["expected"] == expected and v["observed"] == observed for v in violations
        ):
            return
    elif mode == "fault":
        if all(v["location"] == "/stdout/length" for v in violations) and any(
            v["expected"] == [2, 2] and v["observed"] == [2] for v in violations
        ):
            return
    else:
        # Invalid JSON is a separate control. Its failure must never be
        # attributed to the unsupported sorted-key switch.
        rejected = {
            v["case"]
            for v in violations
            if v["path"] == "/exit" and v["expected"] == 0 and v["observed"] == 2
        }
        if all(v["step"] == "action2" for v in violations) and rejected == {
            "c1." + kind for kind in KINDS
        }:
            return
    raise ValueError("Unexpected trial outcome. Review the actual observations.")


def run(pair, mode, root, dest, replay):
    def cli(action, *args, allowed=(0,)):
        process = subprocess.run(
            [sys.executable, "-m", "bisim", "repo", action, *args, "--json"],
            check=False,
            capture_output=True,
        )
        data = json.loads(process.stdout)
        record(dest / (action + ".json"), data)
        print(action, process.returncode, data.get("reason"), data.get("verdict"), flush=True)
        if process.returncode not in allowed:
            raise SystemExit(process.returncode or 3)
        return data

    frozen = root / (pair + ".json")
    if not frozen.exists():
        record(frozen, echo(False) if pair == "C2" else filters())
    scope = group(pair, json.loads(frozen.read_bytes()), mode)
    a, b = PAIRS[pair]
    if mode == "fault":
        b += "-fault"
    if mode == "swapped":
        a, b = b, a
    left, right = [json.loads((root / (name + ".json")).read_bytes()) for name in (a, b)]
    profile = {
        "schema": "runner-profile/v1",
        "release": os.environ["BISIM_REPO_RELEASE"],
        "source": left["env"],
        "target": right["env"],
    }
    opened = cli("open", "--mode", "compare", "--source", left["root"], "--target", right["root"])
    if opened["pins"] != {"source": left["digest"], "target": right["digest"]}:
        raise ValueError("Staged source does not match compiled inputs.")
    key = opened["id"]
    cli("profile", key, "--import", record(dest / "runner.json", profile))
    cli("plan", key, "--import", record(dest / "scope.json", scope))
    cli("doctor", key)
    capture = cli("capture", key, "--confirm")
    cli("approve", key, "--confirm", "--digest", capture["digest"])
    result = cli("run", key, "--confirm", allowed=(0, 1))
    ci = cli("ci", result["id"], allowed=(0, 1))
    if (
        any(ci[k] != result[k] for k in ("id", "digest", "verdict", "scope"))
        or not result["coverage"]["complete"]
    ):
        raise ValueError("Partial result or conflicting receipts.")
    if replay and result["first_difference"]:
        first = result["first_difference"]
        repeat = cli("replay", result["id"], "--case", first["case"], "--confirm", allowed=(1,))
        if (
            not repeat.get("first_difference")
            or repeat["id"] == result["id"]
            or not repeat["coverage"]["complete"]
            or any(
                repeat["first_difference"][field] != first[field]
                for field in ["case", "step", "rule", "expected", "observed"]
            )
        ):
            raise ValueError("The discrepancy did not reproduce.")
    validate_outcome(pair, mode, result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pair", choices=PAIRS)
    parser.add_argument("mode", choices=["strict", "compatible", "fault", "swapped"])
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--confirm", action="store_true", required=True)
    a = parser.parse_args()
    for path in (a.out, a.prepared):
        if path.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
            parser.error("Keep preparation and result files outside the Bisim checkout.")
    a.out.mkdir(mode=0o700, parents=True)
    run(a.pair, a.mode, a.prepared, a.out, a.replay)


if __name__ == "__main__":
    main()
