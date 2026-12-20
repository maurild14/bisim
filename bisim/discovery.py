"""Operator-only flow discovery. Imported metadata never selects an executable driver."""

import functools
import hashlib
import json
import os
import re
import secrets
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import discovery_import as importer
from . import discovery_observations as observations
from . import discovery_reference as reference
from . import discovery_study as study
from . import inventory, rehearsal
from .project import state_directory
from .registry import EVIDENCE_TTL
from .source import ConfigurationError


def _boundary(function):
    @functools.wraps(function)
    def checked(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except (ValueError, TypeError, OSError, KeyError, RecursionError, RuntimeError):
            raise ConfigurationError(
                "Flow discovery blocked. Check the input limits, bindings and saved evidence."
            ) from None

    return checked


def _directory(scope, source=None):
    project = inventory._local_path(os.fspath(scope or Path.cwd()))
    if not project.is_dir():
        raise ValueError
    # Separate viewer projects without placing a path or path digest in a record.
    local_key = hashlib.sha256(os.fsencode(os.path.normcase(project))).hexdigest()[:24]
    roots = [project]
    if source is not None:
        roots.append(Path(source).resolve())
    return rehearsal.retire_evidence(state_directory("flows-v2-" + local_key, roots))


def _engine():
    modules = (reference, importer, observations, inventory, rehearsal, study)
    paths = [Path(module.__file__) for module in modules]
    paths.append(Path(__file__))
    paths.append(Path(__file__).with_name("schemas") / "flow-observations.json")
    return rehearsal.fingerprint([hashlib.sha256(p.read_bytes()).hexdigest() for p in paths])


def _envelope(kind, state, reason, next_action, **fields):
    record = dict(
        schema_version=2,
        schema=f"flow-{kind}/v2",
        engine=_engine(),
        state=state,
        reason=reason,
        next_action=next_action,
        required_capabilities=[],
        **fields,
    )
    return {"id": rehearsal.fingerprint(record), **record}


def _save(root, record):
    # Recollecting exactly the same evidence may produce the same content ID.
    # Only a fresh save can renew an expired record. Reads never extend its life.
    path = root / (record["id"] + ".json")
    if path.exists() and (path.resolve() != path or path.stat().st_nlink != 1):
        raise ValueError
    rehearsal.save(root, record)


@_boundary
def suggest(source=None, *, scope=None, save=False):
    graph = importer.demo_import() if source is None else importer.discover(source)
    record = _envelope(
        "suggestions",
        "draft",
        "passive_metadata",
        "review_bindings",
        graph=graph,
        catalog=reference.catalog(),
        profile="library" if source is None else "metadata_only",
    )
    if save:
        _save(_directory(scope, source), record)
    return record


def _save_evidence(kind, evidence, scope, **fields):
    complete = evidence["state"] == "complete"
    action = {
        "exploration": "review_rule",
        "recording": "explore_controls",
        "reduction": "inspect_violation",
    }[kind]
    record = _envelope(
        kind,
        evidence["state"],
        evidence["reason"],
        action if complete else "review_gaps",
        profile="library",
        evidence=evidence,
        **fields,
    )
    _save(_directory(scope), record)
    return record


@_boundary
def record(role, actions, *, write_budget, scope=None):
    evidence = reference.record(role, actions, write_budget=write_budget)
    return _save_evidence("recording", evidence, scope, write_budget=write_budget)


@_boundary
def explore(*, write_budget, criticality=None, recording_id=None, scope=None):
    if recording_id is not None:
        recording = _read(scope, recording_id)
        if recording["schema"] != "flow-recording/v2" or recording["state"] != "complete":
            raise ConfigurationError("Choose a complete recording from the library reference.")
    evidence = reference.explore(write_budget=write_budget, criticality=criticality)
    if recording_id is not None:
        evidence["coverage"] = reference.coverage([*evidence["cases"], recording["evidence"]])
    return _save_evidence(
        "exploration",
        evidence,
        scope,
        recording_id=recording_id,
        write_budget=write_budget,
        criticality=criticality or {},
    )


def _read(scope, key):
    if type(key) is not str or not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError
    path = _directory(scope) / (key + ".json")
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError
    if not 0 <= time.time() - path.stat().st_mtime < EVIDENCE_TTL:
        raise ConfigurationError("This discovery record expired. Collect fresh evidence.")
    with path.open("rb") as stream:
        raw = stream.read(rehearsal.LIMIT + 1)
    if len(raw) > rehearsal.LIMIT:
        raise ValueError
    saved = json.loads(raw)
    if type(saved) is not dict or rehearsal.canonical(saved) != raw or saved.pop("id") != key:
        raise ValueError
    if (
        saved["schema_version"] != 2
        or saved["engine"] != _engine()
        or rehearsal.fingerprint(saved) != key
    ):
        raise ValueError
    return {"id": key, **saved}


@_boundary
def show(record_id, *, scope=None):
    saved = _read(scope, record_id)
    if saved["schema"] == "flow-contract/v2":
        evidence = _read(scope, saved["contract"]["evidence_id"])
        if _contract(evidence, saved["contract"]["rule"], scope) != saved["contract"]:
            raise ValueError
        secret = _challenge_seed(_directory(scope), saved["contract"], create=False)
        if (
            hashlib.sha256(secret).hexdigest() != saved["challenge_digest"]
            or saved["challenge"] != {"state": "passed", "count": 2}
            or saved["state"] != "frozen"
        ):
            raise ValueError
    if saved["schema"] == "flow-mapping/v2":
        for key in ("source_id", "target_id"):
            _read(scope, saved[key])
    if saved["schema"] == "flow-specification/v2" and saved != pin(
        **saved["inputs"], confirm=True, scope=scope, persist=False
    ):
        raise ValueError
    return saved


def _contract(record, rule, scope):
    if (
        record["schema"] != "flow-exploration/v2"
        or record["state"] != "complete"
        or record["profile"] != "library"
    ):
        raise ConfigurationError("Complete both reference replays for every control first.")
    evidence = record["evidence"]
    if evidence["state"] != "complete" or evidence["coverage"]["unreplayed"]:
        raise ConfigurationError("Resolve missing controls before approval.")
    supported = any(
        item["id"] == rule
        and item["state"] == "supported"
        and item["support"]
        and item["challenges"]
        and not item["counterexamples"]
        for item in evidence["rules"]
    )
    if not supported:
        raise ConfigurationError("Choose a supported rule with an observed counterexample test.")
    cases = list(evidence["cases"])
    catalog = {case["name"]: case for case in reference.catalog()["cases"]}
    if (
        len(cases) != len(catalog)
        or {c["name"] for c in cases} != set(catalog)
        or not all(
            all(case[key] == value for key, value in catalog[case["name"]].items())
            and reference.supports_record(case, rule)
            for case in cases
        )
    ):
        raise ConfigurationError("The recorded controls do not establish the selected rule.")
    recording_id = record["recording_id"]
    if recording_id is not None:
        recording = _read(scope, recording_id)
        if recording["schema"] != "flow-recording/v2" or not reference.supports_record(
            recording["evidence"], rule
        ):
            raise ConfigurationError(
                "The selected rule did not hold on the recorded demonstration."
            )
        cases.append(dict(recording["evidence"], name="owner_demonstration"))
    coverage = reference.coverage(cases)
    if coverage != evidence["coverage"]:
        raise ValueError
    return {
        "operation": "library.return",
        "rule": rule,
        "evidence_id": record["id"],
        "recording_id": recording_id,
        "controls": [case["name"] for case in cases],
        "required_effects": ["one_release_per_loan", "other_branch_preserved"],
        "uncovered_transitions": coverage["uncovered_transitions"],
        "assumptions": ["synthetic_fixture", "isolated_reference", "fresh_reset_per_replay"],
        "exclusions": [*coverage["exclusions"], "production_data"],
    }


def _challenge_seed(root, contract, *, create):
    # Install a complete seed once, including when two reviewers confirm concurrently.
    path = root / ("challenge-" + rehearsal.fingerprint(contract) + ".seed")
    if create and not path.exists():
        with NamedTemporaryFile(dir=root, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(secrets.token_bytes(32))
        try:
            try:
                if os.name == "nt":
                    # Windows rename installs atomically and refuses an existing destination.
                    temporary.rename(path)
                else:
                    os.link(temporary, path)
            except FileExistsError:
                pass
        finally:
            temporary.unlink(missing_ok=True)
    if (
        path.resolve() != path
        or not path.is_file()
        or path.stat().st_size != 32
        or not 0 <= time.time() - path.stat().st_mtime < EVIDENCE_TTL
        or path.stat().st_nlink != 1
    ):
        raise ValueError
    with path.open("rb") as stream:
        secret = stream.read(33)
    if len(secret) != 32:
        raise ValueError
    return secret


@_boundary
def freeze(record_id, *, rule, confirm, scope=None):
    if confirm is not True:
        raise ConfigurationError("Review the rule and authorize the verifier challenge first.")
    contract = _contract(_read(scope, record_id), rule, scope)
    root = _directory(scope)
    secret = _challenge_seed(root, contract, create=True)
    challenge = reference.challenge(rule, seed=int.from_bytes(secret[:8], "big"))
    if challenge != {"state": "passed", "count": 2}:
        raise ConfigurationError("The verifier challenge did not confirm this rule.")
    result = _envelope(
        "contract",
        "frozen",
        "operator_approved_reference_scope",
        "review_candidate_bindings",
        contract=contract,
        challenge=challenge,
        challenge_digest=hashlib.sha256(secret).hexdigest(),
    )
    _save(root, result)
    return result


@_boundary
def mapping(source_id, target_id, sources, targets, *, confirm, scope=None):
    records = [_read(scope, key) for key in (source_id, target_id)]
    if any(r["schema"] != "flow-suggestions/v2" for r in records):
        raise ValueError
    reviewed = importer.review_mapping(records[0]["graph"], records[1]["graph"], sources, targets)
    result = _envelope(
        "mapping",
        "approved" if confirm is True else "draft",
        "operator_review" if confirm is True else "review_required",
        "review_runtime" if confirm is True else "confirm_mapping",
        source_id=source_id,
        target_id=target_id,
        mapping=reviewed,
    )
    if confirm is True:
        _save(_directory(scope), result)
    return result


@_boundary
def locate(record_id, source, operation, *, document=None, scope=None):
    saved = _read(scope, record_id)
    if saved["schema"] != "flow-suggestions/v2":
        raise ValueError
    node = importer.operation_id(source, operation, saved["graph"]["digest"], document=document)
    return _envelope("binding", "located", "unique_operation", "review_bindings", node=node)


@_boundary
def reduce(role, actions, *, write_budget, scope=None):
    evidence = reference.reduce_history(role, actions, write_budget=write_budget)
    return _save_evidence("reduction", evidence, scope, write_budget=write_budget)


@_boundary
def review_observations(graph_id, evidence_path, *, scope=None):
    graph = _read(scope, graph_id)
    if graph["schema"] != "flow-suggestions/v2":
        raise ValueError
    result = observations.review(graph["graph"], evidence_path)
    reviewed = _envelope(
        "observations",
        result["state"],
        result["reason"],
        "review_supplied_evidence",
        profile="operator_supplied",
        graph_id=graph_id,
        evidence=result,
    )
    _save(_directory(scope), reviewed)
    return reviewed


@_boundary
def pin(retry, control, holdout, slot, *, confirm, scope=None, persist=True):
    records = [_read(scope, key) for key in (retry, control, holdout)]
    try:
        contract = observations.retry_scope(*records, slot)
    except (KeyError, ValueError):
        raise ConfigurationError(
            "Check both retries, the contrasting control and a distinct reserved history on one graph."
        ) from None
    graph = _read(scope, records[0]["graph_id"])
    if graph["schema"] != "flow-suggestions/v2" or graph["profile"] != "metadata_only":
        raise ValueError
    result = _envelope(
        "specification",
        "frozen" if confirm is True else "draft",
        "operator_supplied",
        "review_candidate_bindings" if confirm is True else "confirm_rule",
        profile="operator_supplied",
        contract=contract,
        inputs={"retry": retry, "control": control, "holdout": holdout, "slot": slot},
    )
    if persist and confirm is True:
        _save(_directory(scope), result)
    return result


@_boundary
def seal(roster_path, *, scope=None):
    roster = study.roster(roster_path)
    result = _envelope("study", "sealed", "owner_list_frozen", "inspect_source", **roster)
    _save(_directory(scope), result)
    return result


@_boundary
def score(study_id, graph_id, review_path, *, scope=None):
    sealed = _read(scope, study_id)
    graph = _read(scope, graph_id)
    if (
        sealed["schema"] != "flow-study/v2"
        or sealed["state"] != "sealed"
        or graph["schema"] != "flow-suggestions/v2"
        or graph["profile"] != "metadata_only"
    ):
        raise ConfigurationError("Choose a sealed list and a saved project graph.")
    metrics = study.score(sealed, graph, review_path, lambda key: _read(scope, key))
    result = _envelope(
        "study",
        "scored",
        "operator_supplied",
        "review_missing_operations",
        study_id=study_id,
        graph_id=graph_id,
        critical_count=sealed["critical_count"],
        **metrics,
    )
    _save(_directory(scope), result)
    return result


@_boundary
def handoff(contract_id, *, scope=None):
    approved = show(contract_id, scope=scope)
    if approved["schema"] != "flow-contract/v2":
        raise ConfigurationError("Choose an approved discovery contract.")
    contract = approved["contract"]
    exploration = _read(scope, contract["evidence_id"])
    cases = list(exploration["evidence"]["cases"])
    if contract["recording_id"]:
        demo = _read(scope, contract["recording_id"])["evidence"]
        cases.append(dict(demo, name="owner_demonstration"))
    # Build the author projection from the approved public fields. Its content
    # depends only on synthetic cases and obligations, never the challenge seed.
    examples = [
        {
            "name": case["name"],
            "role": case["role"],
            "actions": case["actions"],
            "checkpoints": [
                {key: step[key] for key in ("action", "branch", "outcome", "facts", "barriers")}
                for step in case["observations"][0]["history"]
            ],
        }
        for case in cases
    ]
    return _envelope(
        "handoff",
        "ready",
        "approved_synthetic_examples",
        "implement_candidate",
        operation=contract["operation"],
        rule=contract["rule"],
        required_effects=contract["required_effects"],
        uncovered_transitions=contract["uncovered_transitions"],
        assumptions=contract["assumptions"],
        exclusions=contract["exclusions"],
        examples=examples,
    )


class ViewerSession:
    """Restrict browser actions to evidence reviewed through this session."""

    def __init__(self, root):
        self.root = root
        self.recording = self.exploration = self.contract = None

    def dispatch(self, payload):
        if payload == {}:
            return suggest(scope=self.root)
        if payload == {"operation": "inspect"}:
            return suggest(source=self.root, scope=self.root)
        if type(payload) is not dict:
            raise ValueError
        operation = payload.get("operation")
        if operation == "handoff" and set(payload) == {"operation", "id"}:
            if not self.contract or payload["id"] != self.contract:
                raise ConfigurationError("Approve the contract in this session first.")
            return handoff(self.contract, scope=self.root)
        if payload.get("confirm") is not True:
            raise ValueError
        fields = set(payload) - {"operation", "confirm"}
        if operation in ("record", "reduce") and fields == {"role", "actions", "write_budget"}:
            replay = record if operation == "record" else reduce
            if operation == "record":
                self.recording = self.exploration = self.contract = None
            result = replay(
                payload["role"],
                payload["actions"],
                write_budget=payload["write_budget"],
                scope=self.root,
            )
            if operation == "record" and result["state"] == "complete":
                self.recording = result["id"]
            return result
        if operation == "explore" and fields - {"criticality"} == {"recording_id", "write_budget"}:
            recording_id = payload["recording_id"]
            if recording_id is not None and recording_id != self.recording:
                raise ConfigurationError("Replay the selected recording in this session first.")
            self.exploration = self.contract = None
            result = explore(
                write_budget=payload["write_budget"],
                recording_id=recording_id,
                criticality=payload.get("criticality"),
                scope=self.root,
            )
            if result["state"] == "complete":
                self.exploration = result["id"]
            return result
        if operation == "freeze" and fields == {"id", "rule"}:
            if not self.exploration or payload["id"] != self.exploration:
                raise ConfigurationError("Replay the cases in this session before freezing.")
            result = freeze(self.exploration, rule=payload["rule"], confirm=True, scope=self.root)
            self.contract = result["id"]
            return result
        raise ValueError
