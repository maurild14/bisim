"""Trusted synthetic checkout policy and evidence validation, independent of GitHub."""

import hashlib
import json
import re
import subprocess
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from bisim import __version__
from bisim.comparison import compare
from bisim.coordinator import FLOWS, execute
from bisim.project import CONTRACT, DEFAULT_STORE, STEPS, make_plan
from bisim.registry import Registry
from bisim.source import Snapshot, snapshot

ROOT = Path(__file__).resolve().parents[1]
# Reviewed Git trees point to immutable, local copies in the trusted history.
# Never run a PR checkout, even for a PR changing the verification policy.
REVIEWED = {
    "04e5b90fb36d31645e14476a38b9ae822bd1b7e8": "4968138589ce6ce2147d1168fc5ed8fe22587bc8",
    "b3babbced6da2584594f422380c9a479f5a00c2b": "994423313e840a6bf1331ee2197fb993ae1cd762",
    "086edde2f05bc71d9120a6f3832b1983571fa5c9": "340d823e8f56362bd863be5dde5ca303c7140e30",
    "83f7d4f521749304195a5b9642ba39aae19f7897": "1c9ef4974a7130da15570a503ce5e9c1de97f43a",
    "3366b5bc05a0cd6d71b3c54b3888d9196b8c68b7": "6e4c39e24fb065c7b1c24dd8591fff769536228e",
    "ae3e7cffdce8a9a6cc00dbc5703ccaf77755d660": "bf8275676adadb74ab8e3171a45a2bb5eed37a9b",
    "7b769d9879814b1451c4fa9ef6b3152dc990562e": "fcccaeb668cade97ab481d8ce986ce63f18976a1",
}
BASELINES = {
    "04e5b90fb36d31645e14476a38b9ae822bd1b7e8",
    "b3babbced6da2584594f422380c9a479f5a00c2b",
    "086edde2f05bc71d9120a6f3832b1983571fa5c9",
}
SIDES = ("reference", "repeat", "candidate")


@dataclass(frozen=True)
class Review:
    repository: str
    trusted: str
    reference: str
    candidate: str
    run: int
    attempt: int
    pull: int | None = None


@dataclass(frozen=True)
class Approval:
    manifest: dict
    stores: dict[str, Snapshot]


def require(condition):
    if not condition:
        raise ValueError("Unverified comparison.")


def sha(value: str) -> str:
    require(isinstance(value, str) and re.fullmatch("[a-f0-9]{40}", value))
    return value


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def object_id(revision: str) -> str:
    output = subprocess.check_output(
        ["git", "--no-replace-objects", "rev-parse", "--verify", "--end-of-options", revision],
        cwd=ROOT,
        stderr=subprocess.DEVNULL,
        timeout=15,
        text=True,
    )
    return sha(output.strip())


def store_tree(revision: str) -> str:
    return object_id(f"{sha(revision)}:{DEFAULT_STORE}")


@lru_cache(maxsize=len(REVIEWED))
def reviewed(tree: str) -> Snapshot:
    require(tree in REVIEWED and store_tree(REVIEWED[tree]) == tree)
    return snapshot(ROOT, REVIEWED[tree], DEFAULT_STORE)


def approve(review: Review, head_tree: str) -> Approval:
    """Bind the event to exact trusted inputs. Only a reviewed subtree can run."""
    sha(review.trusted)
    sha(review.candidate)
    base_tree = store_tree(review.reference)
    require(base_tree in BASELINES)
    if review.pull is None:
        require(store_tree(review.candidate) == head_tree)
    stores = {"reference": reviewed(base_tree), "candidate": reviewed(head_tree)}
    policy = {
        "contract": CONTRACT,
        "comparator": hashlib.sha256((ROOT / "bisim/comparison.py").read_bytes()).hexdigest(),
        "flows": FLOWS,
        "steps": STEPS,
        "reader": "sqlite",
        "allowed": REVIEWED,
        "baselines": sorted(BASELINES),
    }
    manifest = {
        **asdict(review),
        "engine": __version__,
        "policy": hashlib.sha256(canonical(policy).encode()).hexdigest(),
        "base_tree": base_tree,
        "head_tree": head_tree,
        "sources": {
            side: {"origin": store.revision, "sha256": store.digest}
            for side, store in stores.items()
        },
    }
    return Approval(manifest, stores)


def _project(case: dict) -> dict:
    """Exclude traces, paths, free text, and screenshots even from inter-job output."""
    evidence = {}
    for side in SIDES:
        fields = case["evidence"][side]
        evidence[side] = (
            None
            if fields is None
            else {key: fields[key] for key in ("review", "confirmation", "orders", "issue")}
        )
    return {"flow": case["flow"], "evidence": evidence}


def _proof(manifest, image, result):
    return {
        "manifest": manifest,
        "image": image,
        "complete": result["coverage"]["complete"],
        "verdict": result["verdict"],
        "cases": [_project(case) for case in result["cases"]],
    }


def verify(approval: Approval, runner, image: str) -> dict:
    """Run the production coordinator in a one-use registry."""
    runtime = runner.diagnose()
    require(
        runtime["image"] == image
        and runtime["network"] == "loopback"
        and runtime["privileged"] is False
        and runtime["reader"] == "sqlite"
    )
    plan = make_plan(approval.stores, DEFAULT_STORE, "compare", FLOWS, [], runtime)
    with TemporaryDirectory() as directory:
        registry = Registry(Path(directory))
        row, _ = registry.register(plan)
        row = execute(registry, row["id"], approval.stores, runner)
    require(row["state"] == "finished" and row["plan"] == plan)
    result = row["result"]
    require(row["exit_code"] == {"pass": 0, "regression": 1, "inconclusive": 2}[result["verdict"]])
    require(not result["coverage"]["omitted"] and not result["coverage"]["unfinished"])
    proof = _proof(approval.manifest, image, result)
    judge(approval, image, "success", canonical(proof))
    return proof


def judge(approval: Approval, image: str, job: str, raw: str) -> dict:
    """Recompute every mandatory case and fail closed on any metadata mismatch."""
    require(job == "success" and re.fullmatch("sha256:[0-9a-f]{64}", image))
    require(0 < len(raw) <= 16384)
    proof = json.loads(raw)
    require(isinstance(proof, dict) and type(proof.get("cases")) is list)
    require(len(proof["cases"]) == len(FLOWS))
    cases = []
    for flow, submitted in zip(FLOWS, proof["cases"]):
        require(type(submitted) is dict and type(submitted.get("evidence")) is dict)
        evidence = submitted["evidence"]
        require(set(evidence) == set(SIDES))
        case = compare(flow, *(evidence[side] for side in SIDES))
        # The public pilot uses only these synthetic prices and one item.
        for fields in case["evidence"].values():
            if fields is not None:
                require(fields["review"] in (9000, 10000, None))
                require(fields["confirmation"] in (9000, 10000, None))
                for order in fields["orders"] or []:
                    require(order["amount"] in (9000, 10000) and order["quantity"] == 1)
        cases.append(case)
    complete = all(case["coverage"]["complete"] for case in cases)
    regression = any(case["first_difference"] for case in cases)
    result = {
        "cases": cases,
        "coverage": {"complete": complete},
        "verdict": "regression" if regression else "pass" if complete else "inconclusive",
    }
    # A bool must never compare equal to an integer in submitted evidence.
    expected = _proof(approval.manifest, image, result)
    require(canonical(expected) == canonical(proof))
    return result
