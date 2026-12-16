"""Qualification is a client of the ordinary service. The pack lives outside the engine."""

import re

from .repo_intake import GITHUB, SHA1
from .repo_service import execute
from .repo_store import Store, digest, require


def qualify(args):
    from .repo_cli import failure

    require(args.get("confirm"), "confirmation_required")
    pack = args.get("document")
    if pack is None:
        return failure("reviewed_pack_required", 2)
    require(set(pack) == {"schema", "trials"} and pack["schema"] == "qualification/v1")
    trial = pack["trials"][args["case"]]
    require(set(trial) == {"open", "profile", "plan", "approval"})
    inputs = trial["open"]
    require(
        not set(inputs)
        - {
            "mode",
            "source",
            "target",
            "source_ref",
            "target_ref",
            "source_component",
            "target_component",
            "language",
            "store",
            "platform",
            "runtime",
            "framework",
            "data",
        }
    )
    require(
        inputs["mode"] in ("compare", "migrate")
        and inputs.get("data", "retain") in ("only", "move", "retain")
    )
    for side in ("source", "target"):
        if side in inputs:
            require(
                GITHUB.fullmatch(inputs[side]) and SHA1.fullmatch(inputs[side + "_ref"]),
                "full_public_pin_required",
            )
    approval = trial["approval"]
    if approval is not None:
        # Reuse only an existing reviewer approval. A file cannot grant authority.
        migration = inputs["mode"] == "migrate"
        fields = {"workspace", "digest"}
        if migration:
            fields.add("delivery")
        require(set(approval) == fields and re.fullmatch("[a-f0-9]{64}", approval["digest"]))
        key = approval["workspace"]
        ws = Store().read(key)
        require(
            ws.get("grant") == approval["digest"]
            and ws["mode"] == inputs["mode"]
            and not ws.get("fix")
            and ws["target"] == {k: data_default(inputs).get(k) for k in ws["target"]}
            and set(ws["inputs"]) == {"source", "target"}.intersection(inputs),
            "existing_approval_required",
        )
        for side, info in ws["inputs"].items():
            require(
                info["origin"] == "github"
                and info["revision"] == inputs[side + "_ref"]
                and info["component"] == inputs.get(side + "_component", ".")
                and info["project"]
                == inputs[side].removeprefix("https://github.com/").removesuffix(".git"),
                "pack_drift",
            )
        from .repo_profile import validate_profile, validate_scope

        require(
            digest(ws["profile"]) == digest(validate_profile(trial["profile"]))
            and digest(ws["plan"]) == digest(validate_scope(trial["plan"], ws)),
            "pack_drift",
        )
        if migration:
            require(
                ws.get("accepted") and approval["delivery"] == ws.get("delivery", {}).get("id"),
                "accepted_delivery_required",
            )
            report, code = execute(
                {"action": "verify", "confirm": True, "id": approval["delivery"]}
            )
        else:
            report, code = execute({"action": "run", "confirm": True, "id": key, "client": "cli"})
        if report["schema"] == "decision/v3":
            return execute({"action": "ci", "id": report["id"]})
        return failure("qualification_not_finished", 2)
    opened, _ = execute(dict(data_default(inputs), action="open", fetch=True))
    key = opened["id"]
    draft, _ = execute({"action": "discover", "id": key})
    result = {
        "schema": "qualification-result/v1",
        "id": key,
        "state": "needs-input",
        "verdict": None,
        "pins": draft["pins"],
        "coverage": {"complete": False, "hypotheses": len(draft["discoveries"])},
        "inventory": {
            side: {k: info[k] for k in ("revision", "pin", "file_count", "gaps")}
            for side, info in draft["inventory"].items()
        },
        "reason": "review_profile_required",
        "blocking": "profile",
        "next": "Review toolchains, offline locks, observers and scope before capture.",
    }
    if trial["profile"] and trial["profile"].get("release") and trial["plan"]:
        for action in ("profile", "plan"):
            execute({"action": action, "id": key, "document": trial[action]})
        doctor, code = execute({"action": "doctor", "id": key})
        if code:
            result.update({k: doctor[k] for k in ("reason", "blocking", "next")})
        else:
            result.update(
                reason="capture_required",
                blocking="review",
                next="Capture the source and approve this workspace before running.",
            )
    return result, 2


def data_default(inputs):
    return {"data": "retain", **inputs}
