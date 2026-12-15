"""Replay the reviewed library operation against a bounded SQLite application."""

import sqlite3
from contextlib import closing
from itertools import product

from . import discovery_reference as reference

FILES = ("return.sql", "availability.sql")
PUBLIC = ("baseline", "availability", "retry", "role_denied")
CASES = (*PUBLIC, "holdout")

_SCHEMA = (
    "CREATE TABLE loans (branch TEXT NOT NULL, local INTEGER NOT NULL, "
    "released INTEGER NOT NULL, PRIMARY KEY (branch, local))"
)
_UPDATE = "UPDATE loans SET released = {value} WHERE branch = {branch} AND local = {local}{fresh}{role};\n"
_SELECT = "SELECT {column} FROM loans WHERE branch = {branch} AND local = {local};\n"
_KEY = {"branch": [":branch", "'north'"], "local": [":local", "17"]}
_WRITE = {
    **_KEY,
    "value": ["1", "released + 1"],
    "fresh": [" AND released = 0", ""],
    "role": [" AND :role = 'librarian'", ""],
}
_READ = {**_KEY, "column": ["released", "0", "1"]}
CONTRACT = {
    "operation": "library.return",
    "schema": _SCHEMA,
    "rules": [
        "A librarian releases only the requested (branch, local) once. A member cannot release.",
        "Return the number of rows changed. A retry or denial must change zero rows.",
        "Read the requested copy's committed release count, initially zero.",
    ],
    "format": "Fill every placeholder from its choices. Keep exact spaces and one final LF.",
    "statements": {
        "return.sql": {"template": _UPDATE, "choices": _WRITE},
        "availability.sql": {"template": _SELECT, "choices": _READ},
    },
}


def _statements(template, choices):
    # The entire grammar is finite. Execute only strings constructed here.
    options = {}
    for selection in product(*choices.values()):
        sql = template.format(**dict(zip(choices, selection)))
        options[sql] = sql
    return options


_ALLOWED = {path: _statements(**spec) for path, spec in CONTRACT["statements"].items()}


def validate(tree):
    if type(tree) is not dict or len(tree) > len(FILES):
        raise ValueError("invalid_application_tree")
    for name, sql in tree.items():
        if type(name) is not str or name not in FILES:
            raise ValueError("invalid_application_tree")
        if type(sql) is not str or len(sql) > 256 or sql not in _ALLOWED[name]:
            raise ValueError("invalid_application_sql")


def recipe(kind):
    if kind not in ("correct", "branch", "dependency", "repeat"):
        raise ValueError("unknown_recipe")
    return {
        "return.sql": _UPDATE.format(
            value="released + 1" if kind == "repeat" else "1",
            branch="'north'" if kind == "branch" else ":branch",
            local=":local",
            fresh="" if kind == "repeat" else " AND released = 0",
            role=" AND :role = 'librarian'",
        ),
        "availability.sql": _SELECT.format(
            column="0" if kind == "dependency" else "released", branch=":branch", local=":local"
        ),
    }


PARTIAL = {"return.sql": recipe("branch")["return.sql"]}


def _source(case, role, local):
    actions = {
        "baseline": reference.BASE,
        "availability": reference.BASE,
        "retry": (*reference.BASE, "retry"),
        "role_denied": reference.BASE,
        "holdout": (*reference.OTHER, "retry", *reference.BASE),
    }[case]
    pair = [reference._observe(role, actions, i, "reference", local) for i in range(2)]
    recording = {"state": "complete", "role": role, "actions": list(actions), "observations": pair}
    if not reference.supports_record(recording, "one_release_per_loan"):
        raise ValueError("unverified_reference")

    def project(trace):
        if case == "availability":
            return [{"availability": trace["facts"]}]
        steps = []
        for event in trace["history"]:
            if event["action"] in reference.WRITES:
                step = {
                    "branch": event["branch"],
                    "changed": int(event["outcome"] == "returned"),
                    "committed": event["facts"],
                }
                if case == "holdout":
                    step["availability"] = event["facts"]
                steps.append(step)
        return steps

    return [project(trace) for trace in pair]


def _committed(writer, local):
    # Freeze only after commit. The verifier owns a separate, query-only connection,
    # and neither database needs a file in the checkout or the user's temp directory.
    if writer.in_transaction:
        raise ValueError("uncommitted_effect")
    with closing(sqlite3.connect(":memory:")) as reader:
        reader.execute("PRAGMA query_only = ON")
        writer.backup(reader)
        return _read(reader, local)


def _read(reader, local):
    rows = reader.execute("SELECT branch, local, released FROM loans ORDER BY branch").fetchmany(3)
    if [(b, n) for b, n, _ in rows] != [(b, local) for b in reference.BRANCHES]:
        raise ValueError("incomplete_reader")
    if any(type(count) is not int or not 0 <= count <= 3 for _, _, count in rows):
        raise ValueError("invalid_count")
    return {branch: count for branch, _, count in rows}


def _availability(db, sql, local):
    counts = {}
    for branch in reference.BRANCHES:
        row = db.execute(sql, {"branch": branch, "local": local}).fetchone()
        # A successfully executed lookup returning no copy is a confirmed divergence.
        counts[branch] = None if row is None else row[0]
    return counts


def _target(tree, case, role, local, requests):
    # Isolate the dependent read by also running it on an independently seeded post-return copy.
    seed = {"north": int(case == "availability"), "south": 0}
    with closing(sqlite3.connect(":memory:")) as writer:
        with writer:
            writer.execute(_SCHEMA)
            writer.executemany(
                "INSERT INTO loans VALUES (?, ?, ?)",
                [(branch, local, count) for branch, count in seed.items()],
            )
        if _committed(writer, local) != seed:
            raise ValueError("invalid_reset")
        if case == "availability":
            return [{"availability": _availability(writer, tree["availability.sql"], local)}]
        results = []
        for branch in requests:
            params = {"branch": branch, "local": local, "role": role}
            with writer:
                changed = writer.execute(tree["return.sql"], params).rowcount
            result = {"branch": branch, "changed": changed, "committed": _committed(writer, local)}
            if case == "holdout":
                result["availability"] = _availability(writer, tree["availability.sql"], local)
            results.append(result)
        return results


def _check_step(wanted, got):
    # Validate the observer's envelope before retaining it. Python considers True == 1.
    if type(got) is not dict or got.keys() != wanted.keys():
        raise ValueError("incomplete_step")
    if "branch" in wanted and (
        got["branch"] != wanted["branch"]
        or type(got["changed"]) is not int
        or got["changed"] not in (0, 1)
    ):
        raise ValueError("invalid_response")
    for key in ("committed", "availability"):
        if key not in wanted:
            continue
        counts = got[key]
        if type(counts) is not dict or counts.keys() != wanted[key].keys():
            raise ValueError("incomplete_counts")
        for count in counts.values():
            if key == "availability" and count is None:
                continue
            if type(count) is not int or not 0 <= count <= 3:
                raise ValueError("invalid_count")


def _differences(case, expected, observed):
    if type(observed) is not list or len(observed) != len(expected):
        raise ValueError("incomplete_steps")
    for step, (wanted, got) in enumerate(zip(expected, observed, strict=True), 1):
        _check_step(wanted, got)
        for rule in ("committed", "changed", "availability"):
            if rule not in wanted or wanted[rule] == got[rule]:
                continue
            files = ["return.sql"]
            if rule == "availability":
                files = ["availability.sql"]
                if got.get("committed") != wanted.get("committed"):
                    files.insert(0, "return.sql")
            yield {
                "case": case,
                "step": step,
                "rule": rule,
                "expected": wanted[rule],
                "observed": got[rule],
                "files": files,
            }


def verify(tree, first=None):
    """Check one frozen tree. Never turn a missing check into a successful comparison."""
    validate(tree)
    frozen = {path: _ALLOWED[path][sql] for path, sql in tree.items()}
    if first is not None and first not in CASES:
        raise ValueError("unknown_application_case")
    order = CASES if first is None else (first, *(case for case in CASES if case != first))
    observations, differences = [], []
    for case in order:
        row = {"case": case, "complete": False}
        observations.append(row)
        if len(frozen) != len(FILES):
            row["reason"] = "missing_application_file"
            continue
        role = "member" if case == "role_denied" else "librarian"
        local = 41 if case == "holdout" else 17
        try:
            row["references"] = _source(case, role, local)
            expected = row["references"][0]
            requests = [step["branch"] for step in expected if "branch" in step]
            target = _target(frozen, case, role, local, requests)
            findings = list(_differences(case, expected, target))
        except (sqlite3.Error, OSError, ValueError):
            row["reason"] = "unavailable_observation"
            continue
        differences.extend(findings)
        row.update(complete=True, target=target)
    complete = all(row["complete"] for row in observations)
    return {
        "verdict": "regression" if differences else "pass" if complete else "inconclusive",
        "complete": complete,
        "observations": observations,
        "differences": differences,
    }
