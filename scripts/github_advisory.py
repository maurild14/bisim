"""GitHub Actions transport for the fixed, synthetic checkout advisory."""

import json
import os
import re
import sys
from http.client import HTTPSConnection
from pathlib import Path

from bisim.sandbox import Sandbox
from scripts.advisory import (
    Review,
    approve,
    canonical,
    judge,
    object_id,
    require,
    sha,
    store_tree,
    verify,
)

WORKFLOW = ".github/workflows/advisory.yml"


def request(repository: str, endpoint: str, body=None):
    """Only the API of the event repository. No redirects, retries or response logs."""
    api = HTTPSConnection("api.github.com", timeout=15)
    try:
        api.request(
            "POST" if body else "GET",
            f"/repos/{repository}/{endpoint}",
            body=canonical(body) if body else None,
            headers={
                "User-Agent": "Bisim-advisory",
                "Authorization": "Bearer " + os.environ["GH_TOKEN"],
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
            },
        )
        response = api.getresponse()
        require(response.status == (201 if body else 200))
        return json.loads(response.read(4 * 1024 * 1024))
    finally:
        api.close()


def review_event(env, event) -> Review:
    repo = env["GITHUB_REPOSITORY"]
    require(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo))
    require(
        event["repository"]["full_name"] == repo and event["repository"]["default_branch"] == "main"
    )
    require(env["GITHUB_REF"] == "refs/heads/main")
    trusted = sha(env["GITHUB_SHA"])
    require(env["GITHUB_WORKFLOW_REF"] == f"{repo}/{WORKFLOW}@refs/heads/main")
    require(trusted == env["GITHUB_WORKFLOW_SHA"] == object_id("HEAD"))
    pull = None
    if env["GITHUB_EVENT_NAME"] == "workflow_run":
        # Consume only GitHub metadata. Never trust a PR job's code or artifacts.
        source = event["workflow_run"]
        require(event["action"] == "requested" and source["event"] == "pull_request")
        require(source["path"] == ".github/workflows/checkout-request.yml")
        require(source["repository"]["full_name"] == repo)
        links = source["pull_requests"]
        require(isinstance(links, list) and len(links) == 1)
        pr = links[0]
        pull = pr["number"]
        require(type(pull) is int and pull > 0)
        require(pr["base"]["repo"]["id"] == event["repository"]["id"])
        require(pr["base"]["ref"] == "main")
        base, head = pr["base"]["sha"], pr["head"]["sha"]
        require(base == trusted and head == source["head_sha"])
    else:
        require(env["GITHUB_EVENT_NAME"] == "workflow_dispatch")
        base, head = event["inputs"]["reference"], event["inputs"]["candidate"]
    return Review(
        repo,
        trusted,
        sha(base),
        sha(head),
        int(env["GITHUB_RUN_ID"]),
        int(env["GITHUB_RUN_ATTEMPT"]),
        pull,
    )


def current(review):
    """Reject drift, closure and retargeting, even if an older job has completed."""
    tip = request(review.repository, "git/ref/heads/main")
    require(tip["object"]["sha"] == review.trusted)
    if review.pull:
        live = request(review.repository, f"pulls/{review.pull}")
        require(live["state"] == "open" and live["base"]["ref"] == "main")
        require(live["base"]["sha"] == review.reference and live["head"]["sha"] == review.candidate)


def candidate_tree(review):
    if not review.pull:
        return store_tree(review.candidate)
    # Read only object IDs. Never download a candidate archive, file, or action.
    commit = request(review.repository, "git/commits/" + review.candidate)
    require(commit["sha"] == review.candidate)
    digest = sha(commit["tree"]["sha"])
    for name in ("examples", "store"):
        tree = request(review.repository, "git/trees/" + digest)
        require(tree["sha"] == digest and tree["truncated"] is False)
        matches = [item for item in tree["tree"] if item["path"] == name and item["type"] == "tree"]
        require(len(matches) == 1)
        digest = sha(matches[0]["sha"])
    return digest


def duplicate(review):
    """A repeated PR event can refer only to the very same completed workflow."""
    if not review.pull or review.attempt != 1:
        return None
    runs = request(
        review.repository,
        "actions/workflows/advisory.yml/runs"
        f"?event=workflow_run&branch=main&head_sha={review.trusted}&status=success&per_page=20",
    )
    for run in runs["workflow_runs"]:
        if (
            run["id"] != review.run
            and type(run["id"]) is int
            and run["head_sha"] == review.trusted
            and run["head_branch"] == "main"
            and run["event"] == "workflow_run"
            and run["path"] == WORKFLOW
            and run["conclusion"] == "success"
            and run["status"] == "completed"
            and run["display_title"] == f"Checkout PR {review.pull} at {review.candidate}"
        ):
            return run["id"]
    return None


def output(key, value):
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
        print(f"{key}={value}", file=stream)


def summary(text):
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as stream:
        print(text, file=stream)


def report(approval, image, decision):
    manifest = approval.manifest
    lines = [
        f"## Checkout advisory · {decision['verdict']}",
        "",
        "| Flow | Verdict | Coverage | First difference |",
        "| --- | --- | --- | --- |",
    ]
    for case in decision["cases"]:
        diff = case["first_difference"]
        first = "—"
        if diff:
            first = f"{diff['step']} · {diff['field']} · {diff['expected']} → {diff['actual']}"
        coverage = "complete" if case["coverage"]["complete"] else case["reason"]
        lines.append(f"| {case['flow']} | {case['verdict']} | {coverage} | {first} |")
    lines += [
        "",
        "Amounts in USD cents. Synthetic checkout only.",
        "",
        "| Source | Commit | Store SHA-256 |",
        "| --- | --- | --- |",
    ]
    for side in ("reference", "candidate"):
        lines.append(f"| {side} | `{manifest[side]}` | `{manifest['sources'][side]['sha256']}` |")
    lines += [
        "",
        f"Engine `{manifest['engine']}` at `{manifest['trusted']}`",
        "",
        f"Policy `{manifest['policy']}`",
        "",
        f"Runtime `{image}`",
    ]
    return "\n".join(lines)


def run_link(review, run):
    return f"https://github.com/{review.repository}/actions/runs/{run}"


def run(stage: str, review: Review):
    if stage == "verify":
        # No API credentials in the job step that launches Docker.
        approval = approve(review, os.environ["TREE"])
        proof = verify(approval, Sandbox(), os.environ["IMAGE"])
        output("proof", canonical(proof))
        return True

    current(review)
    if stage == "status":
        require(review.pull is not None)
        passed = os.environ["REPORT_JOB"] == "success" and os.environ.get("REPORT_ATTEMPT") == str(
            review.attempt
        )
        request(
            review.repository,
            "statuses/" + review.candidate,
            {
                "state": "success" if passed else "failure",
                "context": "Bisim / advisory",
                "description": "Both synthetic checkout flows passed"
                if passed
                else "Checkout failed or incomplete",
                "target_url": run_link(review, review.run),
            },
        )
        return passed

    tree = candidate_tree(review)
    approval = approve(review, tree)
    if stage == "prepare":
        output("tree", tree)
        if previous := duplicate(review):
            output("previous", previous)
        return True

    require(stage == "report" and os.environ["VERIFY_JOB"] == "success")
    if previous := os.environ.get("PREVIOUS"):
        require(not os.environ.get("PROOF") and int(previous) == duplicate(review))
        summary(
            f"Duplicate event. [Review the same verified change]({run_link(review, int(previous))})."
        )
        return True
    image = os.environ["IMAGE"]
    decision = judge(approval, image, os.environ["VERIFY_JOB"], os.environ["PROOF"])
    current(review)
    summary(report(approval, image, decision))
    return decision["verdict"] == "pass"


def main():
    try:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
        review = review_event(os.environ, event)
        if not run(sys.argv[1], review):
            return 1
        if sys.argv[1] == "report":
            output("attempt", review.attempt)
        return 0
    except Exception:  # noqa: BLE001 - never include input or API payloads in public logs
        summary(
            "Checkout unverified. Check the current revisions, approved store trees and job outcomes."
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
