"""Measure the pinned synthetic pilot on warmed Next.js services and Chromium.

Run with python -m scripts.measure. Only sanitized aggregate metrics leave this script.
No user-selected store, client registration or provider is involved.
"""

import argparse
import json
import math
import secrets
import statistics
import subprocess
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextlib import ExitStack
from pathlib import Path
from time import monotonic

from bisim.comparison import check_reference, compare
from bisim.sandbox import _FLAGS, Sandbox
from bisim.source import ConfigurationError, snapshot

ROOT = Path(__file__).resolve().parents[1]
PAGES = "4968138589ce6ce2147d1168fc5ed8fe22587bc8"
APP = "994423313e840a6bf1331ee2197fb993ae1cd762"
TIERS = ("wholesale", "retail")
PATHS = ("direct", "switch", "reselect", "revisit", "correct")
CONTROLS = [(tier, path) for path in PATHS for tier in TIERS]
# Freeze expected fields and severity before a run. Each mutation runs in both tiers.
FAULTS = (
    ("cent_up", "amount", "critical"),
    ("cent_down", "amount", "critical"),
    ("wrong_tier", "amount", "critical"),
    ("zero_amount", "amount", "critical"),
    ("missing", "count", "critical"),
    ("duplicate", "count", "critical"),
    ("triplicate", "count", "critical"),
    ("wrong_currency", "currency", "high"),
    ("wrong_item", "sku", "high"),
    ("double_quantity", "quantity", "high"),
)


def channel(stack, engine, *args):
    """Use bounded line exchanges over Docker stdin, with no host ports or mounts."""
    reader = stack.enter_context(ThreadPoolExecutor(max_workers=1))
    process = stack.enter_context(
        subprocess.Popen(
            ["docker", "--host", engine.endpoint, *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    )
    stack.callback(process.kill)

    def exchange(value):
        process.stdin.write(json.dumps(value).encode() + b"\n")
        process.stdin.flush()
        line = reader.submit(process.stdout.readline, 16 * 1024).result(timeout=125)
        if not line.endswith(b"\n"):
            raise RuntimeError("The measurement process stopped or exceeded its output limit.")
        return json.loads(line)

    return exchange


def service(stack, engine, revision):
    """Start an isolated Next.js server and an independent read-only observer."""
    store = snapshot(ROOT, revision, "examples/store")
    if store.revision != revision:
        raise RuntimeError("Unexpected revision.")
    name = "bisim-measure-" + secrets.token_hex(12)
    volume, observer = name + "-data", name + "-browser"
    engine._run(
        "volume",
        "create",
        "--label=org.bisim.pilot=1",
        "--opt=type=tmpfs",
        "--opt=device=tmpfs",
        "--opt=o=size=16m,uid=1000,gid=1000",
        volume,
    )
    stack.callback(engine._remove, "volume", volume)
    stack.callback(engine._remove, "container", name)
    mount = f"type=volume,source={volume},target=/data"
    engine._run(
        "run",
        "-d",
        *_FLAGS,
        "--name",
        name,
        "--network=none",
        "--memory=2g",
        "--tmpfs=/work:rw,uid=1000,gid=1000,size=512m",
        "--mount",
        mount,
        engine.image,
        "timeout",
        "-s",
        "KILL",
        "3600",
        "sh",
        "/opt/bisim/start.sh",
    )
    engine._run(
        "exec", "-i", name, "sh", "-ec", "tar -xf - && touch /tmp/ready", data=store.archive
    )
    code = Path(__file__).with_suffix(".cjs").read_text(encoding="utf-8")
    reset = channel(stack, engine, "exec", "-i", name, "node", "-e", code, "reset")
    stack.callback(engine._remove, "container", observer)
    observe = channel(
        stack,
        engine,
        "run",
        "-i",
        *_FLAGS,
        "--name",
        observer,
        f"--network=container:{name}",
        "--memory=1g",
        "--mount",
        mount + ",readonly",
        engine.image,
        "timeout",
        "-s",
        "KILL",
        "3600",
        "node",
        "-e",
        code,
        "observe",
    )

    def sample(flow, path, fault=None):
        if reset(fault) is not True:
            raise RuntimeError("Fresh synthetic database unavailable.")
        return observe({"flow": flow, "path": path, "action": store.save_action})

    return sample


def trial(reference, candidate, flow, path, fault=None):
    first, second = reference(flow, path), reference(flow, path)
    problem = check_reference(flow, first, second)
    return problem or compare(flow, first, second, candidate(flow, path, fault))


def summarize(times, metrics):
    ordered = sorted(times)
    return {
        **metrics,
        "batches": len(ordered),
        "p95_batch_s": ordered[math.ceil(len(ordered) * 0.95) - 1],
        "batch_s": times,
        "median_case_bytes": statistics.median(metrics["case_bytes"]),
        "median_to_difference_s": statistics.median(metrics["difference_s"])
        if metrics["difference_s"]
        else None,
    }


def targets(report):
    """Score only the prespecified pilot sample. This grants no release authority."""
    if report["smoke"] or report["batches"] != 30 or report["controls"] != 100:
        return None
    critical = sum(level == "critical" for _, _, level in FAULTS) * len(TIERS)
    return {
        "detection": report["critical"] == critical
        and report["detected"] * 10 >= len(FAULTS) * len(TIERS) * 9,
        "stability": report["false_regressions"] <= 1 and report["inconclusive"] <= 2,
        "duration": report["p95_batch_s"] <= 300,
    }


def measure(smoke=False):
    started = monotonic()
    engine = Sandbox()
    metrics = {
        "runtime": engine.diagnose(),
        "smoke": smoke,
        "misses": [],
        "critical": 0,
        "detected": 0,
        "controls": 0,
        "false_regressions": 0,
        "inconclusive": 0,
        "case_bytes": [],
        "difference_s": [],
        "failed_controls": 0,
    }
    with ExitStack() as stack:
        reference = service(stack, engine, PAGES)
        candidate = service(stack, engine, APP)
        warm = trial(reference, candidate, "wholesale", "direct")
        if warm["verdict"] != "pass" or not warm["evidence"]["candidate"].get("trace"):
            raise RuntimeError("Rebuild the trusted runtime and check both pinned revisions.")
        metrics["preparation_s"] = round(monotonic() - started, 3)
        print("Services ready.", flush=True)
        for fault, field, severity in FAULTS:
            for tier in TIERS:
                start = monotonic()
                case = trial(reference, candidate, tier, "direct", fault)
                diff = case["first_difference"]
                if (
                    case["verdict"] == "regression"
                    and diff["step"] == "Save"
                    and diff["field"] == field
                ):
                    metrics["difference_s"].append(round(monotonic() - start, 3))
                    metrics["detected"] += 1
                    metrics["critical"] += int(severity == "critical")
                else:
                    metrics["misses"].append([fault, tier, severity])
            print(f"Seed {fault} complete. Detected {metrics['detected']} so far.", flush=True)
        times = []
        for batch in range(1 if smoke else 30):
            start = monotonic()
            for flow, path in CONTROLS:
                case = trial(reference, candidate, flow, path)
                metrics["case_bytes"].append(len(json.dumps(case, separators=(",", ":")).encode()))
                metrics["failed_controls"] += int(case["verdict"] != "pass")
                # Pre-register the first 100 as the stability sample.
                if batch < 10:
                    metrics["controls"] += 1
                    metrics["false_regressions"] += int(case["verdict"] == "regression")
                    metrics["inconclusive"] += int(case["verdict"] == "inconclusive")
            times.append(round(monotonic() - start, 3))
            print(f"Batch {batch + 1} finished in {times[-1]}s.", flush=True)
    report = summarize(times, metrics)
    del report["case_bytes"], report["difference_s"]
    report["targets"] = targets(report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true", help="Run all seeds and one timing batch.")
    args = parser.parse_args()
    try:
        print(json.dumps(measure(args.smoke), sort_keys=True))
    except (
        OSError,
        ValueError,
        RuntimeError,
        TimeoutError,
        ConfigurationError,
        subprocess.SubprocessError,
    ):
        raise SystemExit(
            "Measurement interrupted. Check the trusted image and local engine."
        ) from None
