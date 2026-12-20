"""Passive repository planning and source-only expectation discovery."""

import json
import re
from copy import deepcopy

from . import repo_profile, repo_technologies
from .repo_discover import discover
from .repo_evaluate import INVALID, equal, pointer
from .repo_probes import generate
from .repo_store import Denied, digest, require


def _scope(ws, operations, args, profile):
    client = args.get("client", "cli")
    native = client in ("codex", "claude")
    writing = ws["mode"] == "migrate" or ws.get("fix")
    require(writing or client == "cli", "comparison_has_no_author")
    require(not native or args.get("share_context"), "disclosure_required")
    selected = [op["id"] for op in operations]
    tasks = []
    if writing:
        contract = ws["target"]
        env = profile["target"]
        files = repo_technologies.layout(contract["language"])
        require(files, "review_target_layout")
        if "target" in ws["inputs"]:
            actual = repo_technologies.details(ws["inputs"]["target"])
            require(
                actual["language"] == repo_technologies.canonical(contract["language"])
                and actual["entrypoint"],
                "review_target_layout",
            )
            files = [actual["entrypoint"]]
        else:
            files.append("README.md")
        if ws["target"]["data"] == "move":
            files.append("schema.sql")
        channel = operations[0]["cases"][0]["steps"][0]["source"]["channel"]
        instruction = {
            "cli": "Read one string argument. Preserve exact stdout, stderr and exit status.",
            "library": "Expose a reusable single-string function. Include a CLI taking one argument and emitting one compact JSON value and a newline.",
            "http": "Serve the specified HTTP interface on the assigned port. Preserve response types and committed database effects.",
            "browser": "Serve the interface on the assigned PORT. Use semantic HTML and preserve the approved user flows.",
        }[channel]
        first_input = operations[0]["cases"][0]["steps"][0]["target"]
        if channel == "cli" and first_input.get("stdin"):
            instruction = (
                "Read one line from standard input. Preserve exact stdout, stderr and exit status."
            )
        elif channel == "cli" and len(first_input.get("argv", [])) == 2:
            instruction = (
                "Read the value following "
                + first_input["argv"][0]
                + ". Preserve exact output and exit status."
            )
        context = (
            "Build an independent implementation with installation instructions and tests. "
            "Never invoke the source or the verifier. No network access. "
            + instruction
            + " Target "
            + json.dumps(contract, sort_keys=True)
            + ". Run "
            + json.dumps(env.get("start") or env.get("invoke"))
        )
        if channel == "http":
            routes = []
            for operation in operations:
                first = operation["cases"][0]["steps"][0]
                bind = first["target"]
                routes.append([bind["method"], bind["path"], first["changes"]])
            context += (
                " Readiness " + env["ready"] + ". Example routes and effects " + json.dumps(routes)
            )
        if ws["target"]["data"] == "move":
            from .repo_transfer import application_schema

            context += (
                " Connect via DATABASE_URL. Copy this DDL exactly into schema.sql.\n"
                + application_schema(ws["imported"]["plan"])
            )
        require(len(context) < 3000, "review_target_layout")
        tasks.append(
            {"id": "implementation", "operations": selected, "files": files, "context": context}
        )
    return {
        "schema": "scope/v1",
        "operations": operations,
        "selected": selected,
        "components": {
            c["id"]: "migrate" if writing else "retain"
            for c in ws["inputs"]["source"]["components"]
        },
        "tasks": tasks,
        "client": client,
        "share_context": native,
        "max_starts": 3 if native else 0,
        "inventory_reviewed": False,
    }


def configure(store, ws, paths, args):
    """Create an editable draft. Setup never runs project code or starts an author."""
    from .repo_service import summary

    require(ws["target"]["data"] != "only", "use_transfer")
    require(
        ws["state"] == "draft"
        and not any(ws.get(k) for k in ("grant", "baseline", "task", "candidate", "plan")),
        "fresh_draft_required",
    )
    details = {k: repo_technologies.details(v) for k, v in ws["inputs"].items()}
    ws["discoveries"] = discover(paths, ws["inputs"])
    ws["discovered"] = True
    profile = deepcopy(ws.get("profile") or repo_profile.template(ws))
    info = {"detected": details, "learn": True}
    try:
        operations = generate(ws, paths, profile, details)
        scope = _scope(ws, operations, args, profile)
        info["operations"] = [op["id"] for op in operations]
        require(
            profile.get("release") and all(profile[k].get("image") for k in ("source", "target")),
            "worker_images_required",
        )
        validated = repo_profile.validate_profile(profile)
        plan = repo_profile.validate_scope(scope, {**ws, "profile": validated}, learning=True)
        for task in plan["tasks"]:
            cost = sum(
                f["size"]
                for f in ws["inputs"].get("target", {}).get("files", [])
                if f["path"] in task["files"]
            )
            require(cost < task["max_bytes"], "review_target_size")
    except Denied as exc:
        if str(exc) in ("disclosure_required", "comparison_has_no_author"):
            raise
        result = summary(ws)
        result.update(
            reason=str(exc),
            blocking=str(exc),
            automation=info,
            profile=profile,
            next="Check the detected entry point and approved worker images, or edit the profile and scope.",
        )
        if "scope" in locals():
            result["draft_scope"] = scope
        return result, 2
    ws.update(
        profile=validated,
        plan=plan,
        automation=info,
        reason="generated_draft",
        next="Review commands and synthetic inputs. Capture twice to derive expected values before approval.",
    )
    ws["digest"] = repo_profile.commitment(ws)
    with store.transaction() as tx:
        tx.save(ws, "auto")
    return summary(ws), 0


def _expected(case, records):
    facts = []
    for side in ("R1", "R2"):
        item = records[side]
        require(not item.get("gaps"), "incomplete_source")
        facts.append(item["facts"])
    for rule in case["rules"]:
        block = [record[rule["step"]][rule["at"]] for record in facts]
        left, right = [pointer(b, rule["path"]) for b in block]
        require(equal(left, right), "unstable_source")
        rule["expected"] = left
    return facts[0]


def _http_example(case, step, profile, public_ids):
    """Disclose status and keys composed solely of public synthetic input numbers."""
    from .repo_effects import contracts

    bind = step["target"]
    item = {"method": bind["method"], "path": bind["path"]}
    for rule in case["rules"]:
        if rule["step"] != step["id"] or rule["at"] != "response":
            continue
        value = rule["expected"]
        if rule["path"] == "/status" and type(value) is int and 100 <= value <= 599:
            item["status"] = value
        if rule["path"] == "/has_body" and type(value) is bool:
            item["has_body"] = value
    if step.get("changes"):
        deltas = contracts(case, profile)
        for reader in profile["target"]["readers"]:
            for action, before, after in deltas.get((step["id"], reader["table"]), []):
                row = before if before is not None else after
                keys = reader.get("identity") or reader["order"]
                key = {k: row[reader["columns"].index(k)] for k in keys}
                if all(type(v) is int and v in public_ids for v in key.values()):
                    item.setdefault("effects", []).append(
                        {"table": reader["table"], "action": action, "key": key}
                    )
    return item


def _examples(op, profile):
    """Bound the author brief to synthetic stimuli and small scalar results. Never share challenges."""
    examples = []
    public = [case for case in op["cases"] if case["kind"] in ("control", "counterexample")]
    public_ids = {
        int(suffix)
        for case in public
        for step in case["steps"]
        if step["target"]["channel"] == "http"
        and (suffix := step["target"]["path"].rsplit("/", 1)[-1]) in ("1", "2")
    }
    for case in public:
        for step in case["steps"]:
            bind = step["target"]
            if bind["channel"] == "http":
                examples.append(_http_example(case, step, profile, public_ids))
                continue
            if bind["channel"] == "browser":
                continue
            row = {"arg": bind["argv"][-1]} if bind["argv"] else {"stdin": bind["stdin"]}
            for rule in case["rules"]:
                if rule["step"] != step["id"] or rule["path"] != "/stdout":
                    continue
                value = rule["expected"]
                if isinstance(value, str) and re.fullmatch(
                    r"(?:true|false|-?[0-9]{1,8}(?:\.[0-9]{1,6})?)\r?\n?", value
                ):
                    row["stdout"] = value
                    examples.append(row)
    return examples


def _learn_operation(op, evidence):
    positive = False
    outcomes = set()
    for case in op["cases"]:
        facts = _expected(case, evidence[case["id"]])
        for step in case["steps"]:
            row = facts[step["id"]]
            response = row["response"]
            if step["source"]["channel"] == "browser":
                body = response["body"]
                require(
                    200 <= response["status"] < 300
                    and isinstance(body, list)
                    and body
                    and all(isinstance(item, str) and item.strip() for item in body),
                    "missing_browser_read",
                )
                outcomes.add(digest(body))
                positive = True
            elif step["source"]["channel"] == "http":
                if step["source"]["method"] == "GET" and "?" in step["source"]["path"]:
                    outcomes.add(digest([response["status"], response.get("body")]))
                if 200 <= response["status"] < 300 and (
                    response.get("has_body") or step["changes"]
                ):
                    positive = True
            else:
                if response["exit"] == 0 and response["stdout"].strip():
                    positive = True
                outcomes.add(digest([response["exit"], response["stdout"], response["stderr"]]))
    require(positive, "no_successful_source_control")
    require(len(outcomes) != 1, "no_observable_input_effect")


def learn(ws, evidence):
    """Only two matching observations can populate a private expectation."""
    draft = deepcopy(ws["plan"])
    info = ws["automation"]
    info.pop("gap", None)
    try:
        for op in draft["operations"]:
            _learn_operation(op, evidence)
        for task in draft["tasks"]:
            samples = [item for op in draft["operations"] for item in _examples(op, ws["profile"])]
            prefix = task["context"].partition(" Synthetic examples ")[0]
            for count in range(min(len(samples), 12), 0, -1):
                payload = json.dumps(samples[:count], separators=(",", ":"))
                context = prefix + " Synthetic examples " + payload
                if len(context) <= 4096:
                    task["context"] = context
                    break
        ws["plan"] = repo_profile.validate_scope(draft, ws)
        return ws["plan"]
    except INVALID as exc:
        info["gap"] = str(exc) if isinstance(exc, Denied) else "incomplete_source"
        return ws["plan"]


def check_capture(ws, evaluation):
    info = ws["automation"]
    if info.get("gap"):
        evaluation["coverage"]["gaps"].append({"reason": info["gap"]})
        evaluation["coverage"]["complete"] = False
        evaluation["verdict"] = "inconclusive"
    if evaluation["verdict"] == "pass":
        info["learn"] = False
        info["source_derived"] = True
        return
    # Propose a different input transport once. A new capture still requires permission.
    if (
        info.get("gap") in ("no_successful_source_control", "no_observable_input_effect")
        and not info.get("adjustment")
        and ws["plan"]["selected"] == ["command"]
        and not ws["profile"]["source"]["readers"]
    ):
        draft = deepcopy(ws["plan"])
        for case in draft["operations"][0]["cases"]:
            for step in case["steps"]:
                for side in ("source", "target"):
                    bind = step[side]
                    if not bind["argv"] or bind["stdin"]:
                        return
                    bind["stdin"] = bind["argv"].pop() + "\n"
                    bind["argv"] = []
        for task in draft["tasks"]:
            task["context"] += (
                " Correction: read one line from standard input instead of command-line arguments."
            )
        ws["plan"] = repo_profile.validate_scope(draft, ws, learning=True)
        info["adjustment"] = "try_standard_input"
