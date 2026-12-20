"""Bounded recording and exploration on the bundled, disposable library reference."""

import hashlib
import random
import secrets
import sqlite3
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier, BrokenBarrierError, Lock

from .rehearsal import canonical

ROLES = ("librarian", "member")
ACTIONS = ("select", "other", "review", "back", "cancel", "return", "retry", "parallel_return")
WRITES = frozenset(("return", "retry", "parallel_return"))
MAX_WRITES = 128
MAX_STEPS = 24
SEED = 17
# Both branches have local copy 17. Physical row IDs belong to a single reset.
BRANCHES = ("north", "south")
TRANSITIONS = {
    "list": {"select": "detail", "other": "detail"},
    "detail": {"review": "review", "cancel": "list"},
    "review": {"back": "detail", "cancel": "list", "return": "result", "parallel_return": "result"},
    "result": {"retry": "result", "select": "detail", "other": "detail"},
}


def _path(start, goal):
    """Shortest navigation-only path to a known prerequisite; never infer a write."""
    pending = deque([(start, ())])
    seen = {start}
    while pending:
        state, actions = pending.popleft()
        if state == goal:
            return actions
        for action, target in TRANSITIONS[state].items():
            if action not in WRITES and target not in seen:
                seen.add(target)
                pending.append((target, (*actions, action)))
    raise ValueError("unreachable_prerequisite")


# Generate controls by varying one known transition, role or branch of the seed intent.
REVIEW = _path("list", "review")
BASE = (*REVIEW, "return")
OTHER = ("other", *_path(TRANSITIONS["list"]["other"], "review"), "return")
CASES = {
    "baseline": ("demonstrated", "librarian", BASE),
    "concurrent": ("concurrency", "librarian", (*REVIEW, "parallel_return")),
    "retry": ("retry", "librarian", (*BASE, "retry")),
    "back": (
        "history",
        "librarian",
        (*REVIEW, "back", *_path(TRANSITIONS["review"]["back"], "review"), "return"),
    ),
    "cancel": ("negative", "librarian", (*REVIEW, "cancel")),
    "other_branch": ("control", "librarian", OTHER),
    "role_denied": ("permission", "member", BASE),
    "two_branches": ("boundary", "librarian", (*BASE, *OTHER)),
}


def _controls(state, redesigned):
    # The second presentation changes widget order and labels but retains declared action IDs.
    controls = [
        {
            "id": action,
            "intent": "choose" if action in ("select", "other") else action,
            "caption": action.replace("_", " ").title(),
        }
        for action in TRANSITIONS[state]
    ]
    if redesigned:
        controls.reverse()
        for control in controls:
            control["caption"] = "Library: " + control["caption"]
    return controls


def _bind(state, selector, redesigned):
    candidates = [
        c["id"] for c in _controls(state, redesigned) if selector in (c["id"], c["intent"])
    ]
    if len(candidates) != 1:
        raise ValueError("ambiguous_action" if candidates else "unmet_prerequisite")
    if candidates[0] != selector:
        raise ValueError("unapproved_binding")
    return candidates[0]


def _writes(role, actions):
    # The member is stopped at the permission check before invoking the writer.
    if role == "member":
        return 0
    return 2 * sum(2 if a == "parallel_return" else 1 for a in actions if a in WRITES)


def _case(name):
    kind, role, actions = CASES[name]
    return {
        "name": name,
        "kind": kind,
        "role": role,
        "actions": list(actions),
        "writes_required": _writes(role, actions),
    }


def catalog():
    return {
        "roles": list(ROLES),
        "actions": list(ACTIONS),
        "destination": "library",
        "max_writes": MAX_WRITES,
        "max_steps": MAX_STEPS,
        "cases": [_case(name) for name in CASES],
        "states": list(TRANSITIONS),
        "bindings": [
            {"from": state, "action": action, "to": after, "effect": _effect(action)}
            for state, actions in TRANSITIONS.items()
            for action, after in actions.items()
        ],
    }


def _effect(action):
    return "release" if action in WRITES else "navigate"


def _budget(value):
    if type(value) is not int or not 0 <= value <= MAX_WRITES:
        raise ValueError("invalid_write_budget")


def _reset(db, generation, fixture):
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("CREATE TABLE copies (id INTEGER PRIMARY KEY, branch TEXT UNIQUE, local INTEGER)")
    db.execute("CREATE TABLE releases (copy INTEGER UNIQUE REFERENCES copies(id))")
    ids = random.Random(fixture + generation).sample(range(100, 10000), 2)
    db.executemany("INSERT INTO copies VALUES (?, ?, ?)", zip(ids, BRANCHES, (fixture, fixture)))
    db.commit()


def _snapshot(db):
    if db.in_transaction:
        raise ValueError("uncommitted_effect")
    rows = db.execute(
        "SELECT branch, COUNT(releases.copy) FROM copies "
        "LEFT JOIN releases ON copies.id = releases.copy GROUP BY branch"
    )
    facts = dict(rows)
    if facts.keys() != set(BRANCHES):
        raise ValueError("incomplete_snapshot")
    return facts


def _parallel_release(db, handle):
    # Two received requests share one transactional reference writer. Record a multiset of
    # outcomes after both commits. The winner has no externally meaningful ordering.
    received = Barrier(2, timeout=2)
    writer = Lock()

    def release():
        received.wait()
        with writer, db:
            return db.execute("INSERT OR IGNORE INTO releases VALUES (?)", (handle,)).rowcount

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(release) for _ in range(2)]
        return sorted(future.result() for future in pending)


def _observe(role, actions, generation, profile, fixture=SEED):
    with closing(sqlite3.connect(":memory:", check_same_thread=False)) as db:
        _reset(db, generation, fixture)
        rows = db.execute("SELECT branch FROM copies WHERE local = ?", (fixture,))
        if {row[0] for row in rows} != set(BRANCHES):
            raise ValueError("incomplete_fixture")
        if _snapshot(db) != dict.fromkeys(BRANCHES, 0):
            raise ValueError("unclean_reset")
        state, branch, handle = "list", None, None
        history = []
        outcome = "started"
        for selector in actions:
            action = _bind(state, selector, redesigned=generation % 2 == 1)
            barriers = []
            before = state
            state = TRANSITIONS[before][action]
            if action in ("select", "other"):
                branch = "north" if action == "select" else "south"
                matches = db.execute(
                    "SELECT id FROM copies WHERE branch = ? AND local = ?", (branch, fixture)
                ).fetchmany(2)
                if len(matches) != 1:
                    raise ValueError("unresolved_copy")
                handle = matches[0][0]
            outcome = "navigated"
            if action in WRITES:
                if role != "librarian":
                    outcome, state = "denied", before
                elif action == "parallel_return":
                    released = _parallel_release(db, handle)
                    barriers = ["both_received", "both_committed"]
                    outcome = {(0, 0): "both_duplicate", (0, 1): "one_release"}.get(
                        tuple(released), "unexpected_releases"
                    )
                else:
                    # An optional, pinned regression illustrates why Back history matters.
                    copy = handle
                    if profile == "back_fault" and any(
                        step["action"] == "back" for step in history
                    ):
                        copy = db.execute(
                            "SELECT id FROM copies WHERE id != ?", (handle,)
                        ).fetchone()[0]
                    with db:
                        inserted = db.execute("INSERT OR IGNORE INTO releases VALUES (?)", (copy,))
                    outcome = "returned" if inserted.rowcount else "duplicate"
            if action == "cancel":
                outcome = "cancelled"
            history.append(
                {
                    "actor": role,
                    "branch": branch,
                    "from": before,
                    "action": action,
                    "to": state,
                    "effect": _effect(action),
                    "outcome": outcome,
                    "facts": _snapshot(db),
                    "barriers": barriers,
                }
            )
            if outcome == "denied":
                break
        return {"history": history, "facts": _snapshot(db), "outcome": outcome}


def _blocked(reason):
    return {
        "state": "blocked",
        "reason": reason,
        "actions": [],
        "observations": [],
        "writes_used": 0,
    }


def _preflight(role, actions, allowed_actions):
    state = "list"
    for pos, action in enumerate(actions):
        # "choose" describes both branch controls. Neither is safe to guess.
        if type(action) is not str or action not in (*ACTIONS, "choose"):
            return "unknown_effect"
        try:
            # Validate the full path in both presentations before the first write.
            for redesigned in (False, True):
                _bind(state, action, redesigned)
        except ValueError as error:
            reason = str(error)
            if reason in ("ambiguous_action", "unmet_prerequisite", "unapproved_binding"):
                return reason
            return "unknown_effect"
        if action not in allowed_actions:
            return "denied_action"
        state = TRANSITIONS[state][action]
        if role == "member" and action in WRITES and pos != len(actions) - 1:
            return "authentication_boundary"
    return None


def record(
    role,
    actions,
    *,
    write_budget,
    destination="library",
    allowed_actions=ACTIONS,
    profile="reference",
):
    """Check the complete script before starting either reset. Retain catalog tokens only."""
    _budget(write_budget)
    if destination != "library":
        return _blocked("denied_destination")
    if role not in ROLES:
        return _blocked("unknown_identity")
    if profile not in ("reference", "back_fault"):
        return _blocked("unknown_profile")
    if not isinstance(actions, (list, tuple)) or not 1 <= len(actions) <= MAX_STEPS:
        return _blocked("step_budget")
    if not isinstance(allowed_actions, (list, tuple)) or len(allowed_actions) > len(ACTIONS):
        return _blocked("invalid_permissions")
    if any(type(action) is not str or action not in ACTIONS for action in allowed_actions):
        return _blocked("invalid_permissions")
    actions = tuple(actions)
    reason = _preflight(role, actions, allowed_actions)
    if reason:
        return _blocked(reason)
    requested = _writes(role, actions)
    if requested > write_budget:
        return _blocked("write_budget")
    try:
        observations = [_observe(role, actions, i, profile) for i in range(2)]
        if canonical(observations[0]) != canonical(observations[1]):
            return dict(_blocked("unstable_reference"), writes_used=requested)
        if not _complete(observations[0], role, actions):
            return dict(_blocked("incomplete_observation"), writes_used=requested)
    except (ValueError, BrokenBarrierError, sqlite3.Error):
        # An interrupted attempt conservatively consumes its full reservation.
        return dict(_blocked("incomplete_observation"), writes_used=requested)
    return {
        "state": "complete",
        "reason": "stable_reference",
        "role": role,
        "actions": list(actions),
        "profile": profile,
        "seed": SEED,
        "presentations": ["original", "reordered_and_relabeled"],
        "observations": observations,
        "writes_used": requested,
    }


def supports_record(recording, rule):
    """Validate both full histories against the synthetic operation's reviewed expectations."""
    if rule not in ("one_release_per_loan", "one_release_per_request"):
        return False
    if type(recording) is not dict or recording.get("state") != "complete":
        return False
    role, actions = recording.get("role"), recording.get("actions")
    pair = recording.get("observations")
    if (
        role not in ROLES
        or type(actions) is not list
        or not 1 <= len(actions) <= MAX_STEPS
        or type(pair) is not list
        or len(pair) != 2
        or pair[0] != pair[1]
    ):
        return False
    expected = _expected(role, actions, rule)
    if expected is None:
        return False
    # Python treats True and 1 as equal. Canonical comparison also checks JSON scalar types.
    return all(canonical(observation) == canonical(expected) for observation in pair)


def _expected(role, actions, rule="one_release_per_loan"):
    state, branch = "list", None
    expected = dict.fromkeys(BRANCHES, 0)
    history = []
    for index, action in enumerate(actions):
        if type(action) is not str or action not in TRANSITIONS[state]:
            return None
        before, state = state, TRANSITIONS[state][action]
        outcome, barriers = "navigated", []
        if action in ("select", "other"):
            branch = "north" if action == "select" else "south"
        if action == "cancel":
            outcome = "cancelled"
        if action in WRITES:
            if role != "librarian":
                if index != len(actions) - 1:
                    return None
                outcome, state = "denied", before
            else:
                was_returned = expected[branch] > 0
                if action == "parallel_return":
                    outcome = "both_duplicate" if was_returned else "one_release"
                    barriers = ["both_received", "both_committed"]
                else:
                    outcome = "duplicate" if was_returned else "returned"
                if rule == "one_release_per_request":
                    expected[branch] += 2 if action == "parallel_return" else 1
                else:
                    expected[branch] = 1
        history.append(
            {
                "actor": role,
                "branch": branch,
                "from": before,
                "action": action,
                "to": state,
                "effect": _effect(action),
                "outcome": outcome,
                "facts": expected.copy(),
                "barriers": barriers,
            }
        )
    return {"history": history, "facts": expected, "outcome": outcome}


def _complete(observation, role, actions):
    """Keep actual counts, including failures, but never retain arbitrary reader output."""
    history = observation.get("history") if type(observation) is dict else None
    if type(history) is not list or len(history) != len(actions):
        return False
    template = _expected(role, actions)
    for observed, step in zip(history, template["history"]):
        facts = observed.get("facts") if type(observed) is dict else None
        if type(facts) is not dict or facts.keys() != set(BRANCHES):
            return False
        if any(type(count) is not int or not 0 <= count <= MAX_WRITES for count in facts.values()):
            return False
        step["facts"] = facts
        # A previous faulty release can change the next request's observed outcome.
        for allowed in (("returned", "duplicate"), ("one_release", "both_duplicate")):
            if step["outcome"] in allowed and observed.get("outcome") in allowed:
                step["outcome"] = observed["outcome"]
    template["facts"] = template["history"][-1]["facts"]
    template["outcome"] = template["history"][-1]["outcome"]
    return canonical(observation) == canonical(template)


def _challenge(cases, *, per_request):
    supports, challenges, counters = [], [], []
    for case in cases:
        if case["state"] != "complete":
            continue
        matches = supports_record(
            case, "one_release_per_request" if per_request else "one_release_per_loan"
        )
        (supports if matches else counters).append(case["name"])
        if case["kind"] != "demonstrated":
            challenges.append(case["name"])
    state = "unverified"
    if counters:
        state = "rejected"
    elif len(supports) == len(CASES):
        state = "supported"
    return {
        "id": "one_release_per_request" if per_request else "one_release_per_loan",
        "state": state,
        "support": supports,
        "counterexamples": counters,
        "challenges": challenges,
    }


def _edges(history):
    return {
        (step["actor"], step["branch"], step["from"], step["action"], step["to"])
        for step in history
    }


def _reachable_edges():
    """The finite transition graph is wider than the eight approved histories."""
    for role in ROLES:
        for state, controls in TRANSITIONS.items():
            if role == "member" and state == "result":
                continue  # Permission denial is terminal.
            for action, target in controls.items():
                if role == "member" and action in WRITES:
                    target = state
                for branch in BRANCHES:
                    if (action == "select" and branch != "north") or (
                        action == "other" and branch != "south"
                    ):
                        continue
                    yield (role, branch, state, action, target)


def coverage(cases):
    covered = {
        edge
        for case in cases
        if case["state"] == "complete"
        for edge in _edges(case["observations"][0]["history"])
    }
    return {
        "role_actions": [list(pair) for pair in sorted({(e[0], e[3]) for e in covered})],
        "unreplayed": [case["name"] for case in cases if case["state"] != "complete"],
        "transitions": [list(item) for item in sorted(covered)],
        "uncovered_transitions": [list(item) for item in sorted(set(_reachable_edges()) - covered)],
        "exclusions": [
            "cross_process_concurrency",
            "null_or_decimal_fields",
            "external_services",
            "target_behavior",
        ],
    }


def explore(*, write_budget, criticality=None):
    _budget(write_budget)
    criticality = {} if criticality is None else criticality
    if type(criticality) is not dict or any(
        name not in CASES or type(weight) is not int or not 0 <= weight <= 3
        for name, weight in criticality.items()
    ):
        raise ValueError("invalid_criticality")
    cases, covered, pending = [], set(), list(CASES)
    planned = {
        name: _edges(_expected(role, actions)["history"])
        for name, (_, role, actions) in CASES.items()
    }
    remaining = write_budget
    stopped = None
    while pending:

        def priority(name):
            # Baseline unlocks its mutations. Ties follow the public catalog order.
            _, role, actions = CASES[name]
            return (
                name == "baseline",
                criticality.get(name, 0),
                _writes(role, actions) > 0,
                len(planned[name] - covered),
            )

        name = max(pending, key=priority)
        pending.remove(name)
        case = _case(name)
        if stopped:
            result = _blocked(stopped)
        else:
            result = record(case["role"], case["actions"], write_budget=remaining)
        remaining -= result["writes_used"]
        if result["state"] == "complete":
            covered.update(_edges(result["observations"][0]["history"]))
        elif name == "baseline":
            stopped = "baseline_unavailable"
        elif result["reason"] != "write_budget":
            stopped = "exploration_stopped"
        cases.append({**result, **case})
    blocked = [case for case in cases if case["state"] != "complete"]
    gaps = [case["name"] for case in blocked]
    return {
        "state": "blocked" if gaps else "complete",
        "reason": blocked[0]["reason"] if blocked else "replayed",
        "profile_digest": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "cases": cases,
        "writes_used": write_budget - remaining,
        "rules": [_challenge(cases, per_request=False), _challenge(cases, per_request=True)],
        "coverage": coverage(cases),
    }


def challenge(rule, *, seed=None):
    """Replay two verifier-selected sequences on independent stores; return aggregate evidence."""
    if rule != "one_release_per_loan":
        return {"state": "blocked", "count": 0}
    generator = random.Random(secrets.randbits(64) if seed is None else seed)
    # Cover both orderings even if random selection would have repeated one.
    order = generator.sample(["select", "other"], 2)
    for index, (select, other) in enumerate((order, order[::-1])):
        actions = [select, "review"]
        for _ in range(generator.randrange(4)):
            actions.extend(("back", "review"))
        actions.extend(("return", "retry", other, "review", "return"))
        if generator.randrange(2):
            actions.extend((select, "review", "cancel"))
        fixture = generator.randrange(1, 2**31)
        if _preflight("librarian", actions, ACTIONS) or _writes("librarian", actions) > 6:
            return {"state": "blocked", "count": index}
        try:
            first, second = [
                _observe("librarian", actions, i, "reference", fixture) for i in range(2)
            ]
        except (ValueError, sqlite3.Error):
            return {"state": "blocked", "count": index}
        if canonical(first) != canonical(second) or not _complete(first, "librarian", actions):
            return {"state": "blocked", "count": index}
        evidence = {
            "state": "complete",
            "role": "librarian",
            "actions": actions,
            "observations": [first, second],
        }
        if not supports_record(evidence, rule):
            return {"state": "failed", "count": index + 1}
    return {"state": "passed", "count": 2}


def _violation(result):
    if result["state"] != "complete":
        return None
    expected = _expected(result["role"], result["actions"])
    for step, wanted in zip(result["observations"][0]["history"], expected["history"]):
        if step["facts"] != wanted["facts"]:
            return {
                "action": step["action"],
                "branch": step["branch"],
                "expected": wanted["facts"],
                "observed": step["facts"],
            }
    return None


def reduce_history(role, actions, *, write_budget):
    """Remove steps only after two identical complete observations of this seeded regression."""
    original = record(role, actions, write_budget=write_budget, profile="back_fault")
    violation = _violation(original)
    used = original["writes_used"]
    result = {
        "original": original,
        "reduced": original,
        "violation": violation,
        "writes_used": used,
        "state": "blocked",
        "reason": "no_stable_violation",
    }
    if not violation:
        if original["state"] != "complete":
            result["reason"] = original["reason"]
        return result
    reduced = original["actions"]
    width, offset = len(reduced) - 1, 0
    while width > 0:
        if offset + width > len(reduced):
            width, offset = width - 1, 0
            continue
        candidate = reduced[:offset] + reduced[offset + width :]
        replay = record(role, candidate, profile="back_fault", write_budget=write_budget - used)
        used += replay["writes_used"]
        if replay["state"] != "complete" and replay["reason"] != "unmet_prerequisite":
            # Invalid deletions can be skipped. An inconclusive replay cannot establish
            # that the deleted steps were necessary or authorize further attempts.
            return dict(result, writes_used=used, reason=replay["reason"])
        if _violation(replay) == violation:
            reduced, result["reduced"] = candidate, replay
            width, offset = len(reduced) - 1, 0
        else:
            offset += 1
    return dict(result, state="complete", reason="no_removable_subsequence", writes_used=used)
