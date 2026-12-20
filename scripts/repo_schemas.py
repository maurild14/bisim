"""Regenerate closed repository contracts after reviewed model changes."""

import json
from pathlib import Path

from bisim.repo_agent import Proposal
from bisim.repo_profile import Operation, Profile, Scope
from bisim.repo_records import Attempt, Decision, Delivery, Observation, Runtime


def schemas():
    folder = Path(__file__).resolve().parents[1] / "bisim" / "schemas"
    for model in (
        Profile,
        Operation,
        Scope,
        Proposal,
        Runtime,
        Attempt,
        Observation,
        Decision,
        Delivery,
    ):
        body = model.model_json_schema()
        name = body["properties"]["schema"]["const"].replace("/", "-")
        yield folder / (name + ".json"), json.dumps(body, sort_keys=True, indent=2) + "\n"


if __name__ == "__main__":
    for path, content in schemas():
        path.write_text(content, encoding="utf8", newline="\n")
