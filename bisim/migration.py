"""One approved flow, one immutable candidate, one team decision."""

import hashlib
import hmac
import json
import re
import secrets
from pathlib import Path

from . import __version__
from .comparison import compare
from .coordinator import FLOWS
from .disclosure import public_report
from .project import DEFAULT_STORE, FLASK_STORE, STEPS, make_plan, resolve
from .registry import Registry
from .repair_patch import approved_source, editable, replacement
from .sandbox import Sandbox
from .source import ConfigurationError
from .worker import launch

_SIDES = ("reference", "candidate")
_TARGETS = {"flask": (FLASK_STORE, "checkout.py"), "app": (DEFAULT_STORE, "lib/orders.js")}
_FLASK_SHA = "62d20d4f28b394d17bbd9aceb437e3cbf49c2a99efbacfa877d222b643f6eeab"
_CLOSED = "This migration task is closed. Review the plan in the viewer."


def _require(ok, message="Invalid migration request."):
    if not ok:
        raise ConfigurationError(message)


def _check_id(key):
    _require(isinstance(key, str) and re.fullmatch("[a-f0-9]{32}", key))


def _source(store):
    """Authorize disclosure by exact public file contents, independent of the revision name."""
    if store.router == "app" and "lib/orders.js" in editable(store):
        return approved_source(store, "lib/orders.js")
    if store.router == "flask":
        data = store.files()["checkout.py"]
        if hashlib.sha256(data).hexdigest() == _FLASK_SHA:
            return data.decode()
    return None


def _resolve(root, target, flow, missing, revisions):
    folder, name = _TARGETS[target]
    config = {"folder": DEFAULT_STORE, **revisions}
    if target == "flask":
        config["candidate_folder"] = folder
    stores = resolve(root, config)
    _require(
        stores["reference"].router == "pages" and stores["candidate"].router == target,
        "Choose a Pages Router reference and a candidate matching the selected target.",
    )
    share = not missing and _source(stores["candidate"]) is not None
    scope = {
        "target": target,
        "flow": flow,
        "dependencies": [f for f in FLOWS if f != flow],
        "file": f"{folder}/{name}" if share else None,
        **{side: stores[side].descriptor(side not in missing) for side in _SIDES},
    }
    return scope, stores


def _missing(scope):
    return [s for s in _SIDES if not scope[s]["reader"]]


def _restore(root, item):
    scope = item["scope"]
    resolved, stores = _resolve(
        root,
        scope["target"],
        scope["flow"],
        _missing(scope),
        {s: scope[s]["revision"] for s in _SIDES},
    )
    _require(
        scope == resolved and item["engine"] == __version__,
        "The migration source or verifier changed. Review a new plan.",
    )
    return stores


def _plan(scope, stores, runtime):
    folder, _ = _TARGETS[scope["target"]]
    return make_plan(
        stores,
        DEFAULT_STORE,
        "migration",
        [scope["flow"], *scope["dependencies"]],
        _missing(scope),
        runtime,
        candidate_folder=folder,
    )


def _overlay(scope, stores, content):
    _require(scope["file"], "Only reviewed synthetic files with both readers may be shared.")
    folder, name = _TARGETS[scope["target"]]
    base = stores["candidate"]
    patch = replacement(base, folder, name, _source(base), content)
    stores["candidate"] = patch.candidate
    return patch.diff


def _fingerprint(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()


def restore_migration(root: Path, registry: Registry, row: dict) -> dict:
    """Reconstruct the approved checkout without reading any files from the worktree."""
    with registry.migration(run_id=row["id"]) as (item, linked, *_):
        _require(linked["plan"] == row["plan"] and not item["decision"], _CLOSED)
    stores = _restore(root, item)
    if "content" in item:
        _require(_overlay(item["scope"], stores, item["content"]) == item["diff"])
    plan = _plan(item["scope"], stores, row["plan"]["runtime"])
    _require(plan == row["plan"] and item["fingerprint"] == _fingerprint(plan))
    return stores


def _passed(item, row):
    """Check the exact registered plan and re-evaluate the six required observations."""
    scope = item["scope"]
    if (
        row["state"] != "finished"
        or row["exit_code"] != 0
        or row["cancel_requested"]
        or _missing(scope)
        or item["engine"] != __version__
        or item["fingerprint"] != _fingerprint(row["plan"])
    ):
        return False
    try:
        result = public_report(row)["result"]
        flows = [scope["flow"], *scope["dependencies"]]
        return (
            result["verdict"] == "pass"
            and result["first_difference"] is None
            and result["coverage"] == {"complete": True, "omitted": [], "unfinished": []}
            and [case["flow"] for case in result["cases"]] == flows
            and all(
                case["verdict"] == "pass" and case == compare(case["flow"], **case["evidence"])
                for case in result["cases"]
            )
        )
    except (ConfigurationError, KeyError, TypeError, ValueError):
        return False


def _status(item, row):
    if not item:
        return None
    state = item["decision"]
    if not state:
        state = "ready" if not row else "checking" if row["exit_code"] is None else "review"
    return {
        **item["scope"],
        "id": item["id"],
        "state": state,
        "run_id": row["id"] if row else None,
        "diff": item.get("diff"),
        "can_accept": state == "review" and _passed(item, row),
    }


def _start(root, registry, key, content=None):
    """A baseline and a submission race for the same single-use authorization."""
    with registry.migration(key) as (item, row, *_):
        _require(not item["decision"], _CLOSED)
        if row:
            _require(item.get("content") == content, _CLOSED)
            return _status(item, row)
    stores = _restore(root, item)
    diff = _overlay(item["scope"], stores, content) if content is not None else None
    plan = _plan(item["scope"], stores, Sandbox().diagnose())
    with registry.migration(key) as (current, row, _, enqueue, audit):
        if row and not current["decision"] and current.get("content") == content:
            return _status(current, row)
        _require(current == item and not row, _CLOSED)
        row = enqueue(plan)
        current["fingerprint"] = _fingerprint(plan)
        if diff is not None:
            current.update(content=content, diff=diff)
            audit("migration_submitted", "client")
        else:
            audit("migration_baseline")
    launch(root, registry, row["id"])
    return _status(current, row)


def handoff(root: Path, registry: Registry, key: str, content: str | None = None) -> dict:
    """CLI clients can only read a reviewed source file or submit one replacement."""
    _check_id(key)
    if content is not None:
        _start(root, registry, key, content)
        return {"submitted": True}
    with registry.migration(key) as (item, row, *_):
        _require(not row and not item["decision"] and item["scope"]["file"], _CLOSED)
    stores = _restore(root, item)
    scope = item["scope"]
    with registry.migration(key) as (current, row, _, _, audit):
        _require(current == item and not row, _CLOSED)
        audit("migration_read", "client")
        return {
            "file": scope["file"],
            "source": _source(stores["candidate"]),
            "flow": scope["flow"],
            "dependencies": scope["dependencies"],
            "steps": STEPS,
            "expected": {
                "wholesale": 9000,
                "retail": 10000,
                "currency": "USD",
                "unit": "cents",
                "sku": "SKU-01",
                "quantity": 1,
                "order_count": 1,
            },
        }


class Migrations:
    def __init__(self, root: Path, registry: Registry):
        self.root, self.registry = root, registry
        self.key = secrets.token_bytes()

    def dispatch(self, op: str, data: dict):
        if op in ("migrationpreview", "migrationapprove"):
            return self._approval(data, op == "migrationapprove")
        if op == "migrationstatus":
            _require(not data or set(data) in ({"run_id"}, {"id"}))
            if data:
                _check_id(next(iter(data.values())))
            with self.registry.migration(data.get("id"), run_id=data.get("run_id")) as (
                item,
                row,
                *_,
            ):
                return _status(item, row)
        key = data.get("id")
        _check_id(key)
        if op == "migrationrun":
            _require(set(data) == {"id"})
            return _start(self.root, self.registry, key)
        _require(op in ("migrationaccept", "migrationreject") and set(data) == {"id", "run_id"})
        return self._decide(key, data["run_id"], op == "migrationaccept")

    def _approval(self, data, approve):
        _require(
            set(data) == {"target", "flow", *_SIDES, "missing"} | ({"proof"} if approve else set())
            and isinstance(data["target"], str)
            and data["target"] in _TARGETS
            and data["flow"] in FLOWS
            and all(type(data[s]) is str for s in _SIDES)
            and type(data["missing"]) is list
            and len(data["missing"]) <= len(_SIDES)
            and all(s in _SIDES for s in data["missing"])
        )
        revisions = {s: data[s] for s in _SIDES}
        scope, _ = _resolve(self.root, data["target"], data["flow"], data["missing"], revisions)
        with self.registry.migration() as (item, row, generation, _, audit):
            payload = json.dumps([scope, generation, __version__], sort_keys=True).encode()
            proof = hmac.digest(self.key, payload, "sha256").hex()
            if not approve:
                return {**scope, "proof": proof}
            _require(all(scope[s]["revision"] == revisions[s] for s in _SIDES))
            if item and data["proof"] == item["proof"] and item["scope"] == scope:
                return _status(item, row)
            _require(
                type(data["proof"]) is str
                and data["proof"].isascii()
                and hmac.compare_digest(data["proof"], proof),
                "The migration preview changed. Review the new plan.",
            )
            _require(
                not item or item["decision"], "Review the current migration before continuing."
            )
            item.clear()
            item.update(
                id=secrets.token_hex(16),
                scope=scope,
                engine=__version__,
                proof=proof,
                decision=None,
            )
            audit("migration_approved")
            return _status(item, None)

    def _decide(self, key, run_id, accept):
        decision = "accepted" if accept else "rejected"
        with self.registry.migration(key) as (item, row, *_):
            status = _status(item, row)
            _require(status["run_id"] == run_id, "Review the current migration result.")
            if item["decision"] == decision:
                return status
            _require(status["state"] in ("ready", "review"), _CLOSED)
            if accept:
                _require(status["can_accept"], "Both flows must pass with complete evidence.")
        if accept:
            restore_migration(self.root, self.registry, row)
        with self.registry.migration(key) as (current, linked, _, _, audit):
            _require(current == item and linked == row, "The migration changed during review.")
            current["decision"] = decision
            if not accept:
                current.pop("content", None)
                current.pop("diff", None)
            audit("migration_" + decision)
            return _status(current, linked)
