"""Pilot journeys J01-J10: frozen rules, two-actor execution, comparison, coverage, evidence.

The module compares two independent implementations of one synthetic business operation set.
It never trusts the candidate: rules are frozen and digested before execution, the committed
data reader opens the SQLite file read-only, only approved fields are normalized, and a journal
keeps every earlier difference.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SEED = ROOT / "examples" / "bookmarks" / "seed.json"
DEFAULT_BROWSER = ROOT / "scripts" / "pilot_browser.mjs"
MANIFEST = "bisim-pilot.json"
STATUSES = ("matched", "different", "missing", "unsupported")
PAGE_READS = (
    "path",
    "heading",
    "whoami",
    "error",
    "tags",
    "list",
    "rows",
    "pager",
    "form",
)
SKIP_DIRS = {"node_modules", "__pycache__", ".pytest_cache", ".ruff_cache", ".venv"}
SKIP_SUFFIXES = (".pyc", ".db", ".sqlite", ".sqlite3", ".log")
ENV_ALLOWLIST = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "LANG", "LC_ALL", "PATHEXT", "COMSPEC")


def canonical(value) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf8")


def digest(value) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def sanitize(text, limit=160) -> str:
    """Remove absolute paths and cut long diagnostics before they reach a report."""
    text = re.sub(
        r"(?i)[a-z]:[\\/][^\s'\"]*|/(?:users|home|tmp|var)/[^\s'\"]*", "<path>", str(text)
    )
    return text[:limit]


# ---- Frozen rules ----------------------------------------------------------------------


def _step(step_id, actor, op, rule, **args):
    return {"id": step_id, "actor": actor, "op": op, "rule": rule, **args}


def _login(step_id, actor, rule, reads=("path", "whoami", "error"), password=None):
    return _step(
        step_id,
        actor,
        "login_form",
        rule,
        password=password or f"{actor}-pass",
        reads=list(reads),
    )


def _api(step_id, actor, rule, method, path, **args):
    return _step(step_id, actor, "api", rule, method=method, path=path, **args)


def _api_login(step_id, actor, rule):
    return _step(step_id, actor, "login_api", rule, password=f"{actor}-pass")


def _get(step_id, actor, rule, path, reads=PAGE_READS):
    return _step(step_id, actor, "goto", rule, path=path, reads=list(reads))


def _reader(step_id, rule):
    return _step(step_id, "reader", "reader", rule)


def _edit(title, url, tags=()):
    return {"title": title, "url": url, "tags": list(tags)}


def _journeys():
    tok = "${tok}"
    return [
        {
            "id": "J01",
            "title": "Login and logout",
            "required_rejection": "Session remains valid",
            "fault": "J01",
            "intended_rule": "J01.R4",
            "critical": True,
            "rules": {
                "J01.R1": "A valid login identifies the user in browser and API; bad credentials do not.",
                "J01.R2": "Two actors hold independent sessions.",
                "J01.R3": "Browser logout returns to sign-in and ends that actor's session.",
                "J01.R4": "A session cookie replayed after logout is rejected on API and browser routes.",
                "J01.R5": "Committed data shows no session for the logged-out user and one for the other.",
            },
            "steps": [
                _login("s01", "alice", "J01.R1", password="wrong"),
                _login("s02", "alice", "J01.R1"),
                _api("s03", "alice", "J01.R1", "GET", "/api/me"),
                _step("s04", "alice", "save_cookie", None, var="oldsid"),
                _api_login("s05", "bob", "J01.R2"),
                _api("s06", "bob", "J01.R2", "GET", "/api/me"),
                _api("s07", "alice", "J01.R2", "GET", "/api/me"),
                _step(
                    "s08", "alice", "click", "J01.R3", selector="#logout", reads=["path", "whoami"]
                ),
                _api("s09", "alice", "J01.R3", "GET", "/api/me"),
                _api("s10", "alice", "J01.R4", "GET", "/api/me", cookie_var="oldsid"),
                _api("s11", "alice", "J01.R4", "GET", "/", cookie_var="oldsid"),
                _reader("s12", "J01.R5"),
                _api("s13", "bob", "J01.R5", "GET", "/api/me"),
            ],
        },
        {
            "id": "J02",
            "title": "History and relationships",
            "required_rejection": "Foreign tag with equal counts",
            "fault": "J02",
            "intended_rule": "J02.R2",
            "critical": True,
            "rules": {
                "J02.R1": "Seeded history renders newest key first with Unicode titles and gaps in keys.",
                "J02.R2": "The tag cloud lists only the actor's own tags with the actor's own counts.",
                "J02.R3": "Actors with overlapping display or tag names see only their own data.",
                "J02.R4": "Committed history keeps owner, tag and archive relationships.",
                "J02.R5": "Reading another owner's bookmark is denied with the same status.",
            },
            "steps": [
                _login("s01", "alice", "J02.R1"),
                _get("s02", "alice", "J02.R1", "/", reads=("rows", "pager")),
                _get("s03", "alice", "J02.R2", "/", reads=("tags",)),
                _api_login("s04", "bob", "J02.R3"),
                _api("s05", "bob", "J02.R3", "GET", "/api/tags"),
                _api_login("s06", "dana", "J02.R3"),
                _api("s07", "dana", "J02.R3", "GET", "/api/me"),
                _api("s08", "dana", "J02.R3", "GET", "/api/tags"),
                _api("s09", "dana", "J02.R3", "GET", "/api/bookmarks"),
                _reader("s10", "J02.R4"),
                _api("s11", "bob", "J02.R5", "GET", "/api/bookmarks/2"),
                _api("s12", "alice", "J02.R1", "GET", "/api/bookmarks/19"),
            ],
        },
        {
            "id": "J03",
            "title": "Create and reload",
            "required_rejection": "Visible success without persistence",
            "fault": "J03",
            "intended_rule": "J03.R3",
            "critical": True,
            "rules": {
                "J03.R1": "A created bookmark is accepted and listed first for its owner.",
                "J03.R2": "The bookmark is still listed after a browser reload.",
                "J03.R3": "Committed data holds the new row with owner, tags and sequence.",
                "J03.R4": "A second actor creating through the API gets an independent durable row.",
            },
            "steps": [
                _login("s01", "alice", "J03.R1"),
                _step(
                    "s02",
                    "alice",
                    "form",
                    "J03.R1",
                    path="/new",
                    fills={
                        "#title": "Café ☕ 漢字 bookmark",
                        "#url": "https://example.test/new/1",
                        "#tags-input": "reading, 新しい",
                    },
                    submit="#save",
                    reads=["path", "error", "rows", "pager"],
                ),
                _step("s03", "alice", "reload", "J03.R2", reads=["path", "rows", "pager"]),
                _reader("s04", "J03.R3"),
                _api_login("s05", "bob", "J03.R4"),
                _api(
                    "s06",
                    "bob",
                    "J03.R4",
                    "POST",
                    "/api/bookmarks",
                    json={
                        "title": "Bob créé",
                        "url": "https://example.test/bob/new",
                        "tags": ["tools"],
                    },
                ),
                _api("s07", "bob", "J03.R4", "GET", "/api/bookmarks"),
                _reader("s08", "J03.R4"),
            ],
        },
        {
            "id": "J04",
            "title": "Retry after lost response",
            "required_rejection": "Duplicate record",
            "fault": "J04",
            "intended_rule": "J04.R2",
            "critical": True,
            "rules": {
                "J04.R1": "A keyed create returns 201 with a new bookmark.",
                "J04.R2": "Retrying the same key after a lost response returns the original bookmark.",
                "J04.R3": "Committed data holds exactly one row for the key.",
                "J04.R4": "Resubmitting a form with the same token creates no duplicate.",
                "J04.R5": "Keys are scoped per owner: another actor with the same key creates a new row.",
            },
            "steps": [
                _api_login("s01", "alice", "J04.R1"),
                _api(
                    "s02",
                    "alice",
                    "J04.R1",
                    "POST",
                    "/api/bookmarks",
                    json={
                        "title": "Retry me",
                        "url": "https://example.test/retry",
                        "tags": ["reading"],
                    },
                    headers={"Idempotency-Key": "retry-1"},
                    save={"first_id": "bookmark.id"},
                ),
                _api(
                    "s03",
                    "alice",
                    "J04.R2",
                    "POST",
                    "/api/bookmarks",
                    json={
                        "title": "Retry me",
                        "url": "https://example.test/retry",
                        "tags": ["reading"],
                    },
                    headers={"Idempotency-Key": "retry-1"},
                ),
                _reader("s04", "J04.R3"),
                _step(
                    "s05",
                    "alice",
                    "form",
                    "J04.R4",
                    path="/new",
                    fills={"#title": "Form once", "#url": "https://example.test/form"},
                    submit="#save",
                    save_token="tok",
                    reads=["path", "error"],
                ),
                _api(
                    "s06",
                    "alice",
                    "J04.R4",
                    "POST",
                    "/bookmarks",
                    form={
                        "title": "Form once",
                        "url": "https://example.test/form",
                        "tags": "",
                        "token": tok,
                    },
                ),
                _api("s07", "alice", "J04.R4", "GET", "/api/bookmarks"),
                _reader("s08", "J04.R4"),
                _api_login("s09", "bob", "J04.R5"),
                _api(
                    "s10",
                    "bob",
                    "J04.R5",
                    "POST",
                    "/api/bookmarks",
                    json={"title": "Bob retry", "url": "https://example.test/bob/retry"},
                    headers={"Idempotency-Key": "retry-1"},
                ),
                _reader("s11", "J04.R5"),
            ],
        },
        {
            "id": "J05",
            "title": "Edit and restart",
            "required_rejection": "In-memory update",
            "fault": "J05",
            "intended_rule": "J05.R2",
            "critical": True,
            "rules": {
                "J05.R1": "An owner edit is accepted and shown in the browser list.",
                "J05.R2": "Committed data holds the edit before any restart.",
                "J05.R3": "After a process restart the session survives and the edit is visible.",
                "J05.R4": "Committed data after the restart still holds every edit.",
            },
            "steps": [
                _login("s01", "alice", "J05.R1"),
                _step(
                    "s02",
                    "alice",
                    "form",
                    "J05.R1",
                    path="/bookmarks/13/edit",
                    fills={"#title": "Edited Zażółć 編集", "#tags-input": "reading, edited"},
                    submit="#save",
                    reads=["path", "error", "rows", "pager"],
                ),
                _reader("s03", "J05.R2"),
                _api_login("s04", "bob", "J05.R1"),
                _api(
                    "s05",
                    "bob",
                    "J05.R1",
                    "PUT",
                    "/api/bookmarks/4",
                    json=_edit("Shell one-liners v2", "https://example.test/bob/4", ["tools"]),
                ),
                _reader("s06", "J05.R2"),
                _step("s07", "process", "restart", "J05.R3"),
                _step(
                    "s08", "alice", "reload", "J05.R3", reads=["path", "whoami", "rows", "pager"]
                ),
                _api("s09", "bob", "J05.R3", "GET", "/api/bookmarks/4"),
                _reader("s10", "J05.R4"),
            ],
        },
        {
            "id": "J06",
            "title": "Filter and paginate",
            "required_rejection": "Ignored page or filter",
            "fault": "J06",
            "intended_rule": "J06.R1",
            "critical": True,
            "rules": {
                "J06.R1": "Page two shows the next three bookmarks and the page indicator.",
                "J06.R2": "A tag filter returns only matching bookmarks and echoes the filter.",
                "J06.R3": "Filter and page combine.",
                "J06.R4": "API pagination and filtering agree with the browser.",
                "J06.R5": "Pagination is scoped to the actor despite overlapping tag names.",
                "J06.R6": "Out-of-range and malformed pages clamp to a valid page.",
            },
            "steps": [
                _login("s01", "alice", "J06.R1"),
                _get("s02", "alice", "J06.R1", "/?page=2", reads=("path", "rows", "pager", "list")),
                _get(
                    "s03",
                    "alice",
                    "J06.R2",
                    "/?tag=reading",
                    reads=("path", "rows", "pager", "list"),
                ),
                _get(
                    "s04",
                    "alice",
                    "J06.R3",
                    "/?tag=reading&page=2",
                    reads=("path", "rows", "pager", "list"),
                ),
                _api("s05", "alice", "J06.R4", "GET", "/api/bookmarks?page=3"),
                _api("s06", "alice", "J06.R4", "GET", "/api/bookmarks?tag=travel&page=2"),
                _api_login("s07", "bob", "J06.R5"),
                _api("s08", "bob", "J06.R5", "GET", "/api/bookmarks?tag=reading&page=2"),
                _api("s09", "alice", "J06.R6", "GET", "/api/bookmarks?page=99"),
                _api("s10", "alice", "J06.R6", "GET", "/api/bookmarks?page=abc"),
            ],
        },
        {
            "id": "J07",
            "title": "Archive and restore",
            "required_rejection": "Inverted transition",
            "fault": "J07",
            "intended_rule": "J07.R1",
            "critical": True,
            "rules": {
                "J07.R1": "Archiving in the browser removes the bookmark from the active list and counts.",
                "J07.R2": "The archived list shows the bookmark with a restore action.",
                "J07.R3": "Restoring returns the bookmark to the active list.",
                "J07.R4": "Committed archive flags follow each transition.",
                "J07.R5": "A repeated transition is rejected with a conflict.",
            },
            "steps": [
                _login("s01", "alice", "J07.R1"),
                _step(
                    "s02",
                    "alice",
                    "click",
                    "J07.R1",
                    selector='li[data-id="22"] button.archive',
                    reads=["path", "error", "rows", "pager", "tags"],
                ),
                _get(
                    "s03",
                    "alice",
                    "J07.R2",
                    "/?archived=1",
                    reads=("path", "rows", "pager", "list"),
                ),
                _reader("s04", "J07.R4"),
                _api("s05", "alice", "J07.R5", "POST", "/api/bookmarks/22/archive"),
                _api("s06", "alice", "J07.R3", "POST", "/api/bookmarks/22/restore"),
                _get("s07", "alice", "J07.R3", "/", reads=("path", "rows", "pager", "tags")),
                _reader("s08", "J07.R4"),
                _api("s09", "alice", "J07.R3", "POST", "/api/bookmarks/19/restore"),
                _reader("s10", "J07.R4"),
            ],
        },
        {
            "id": "J08",
            "title": "Denied cross-user update",
            "required_rejection": "Write despite denial",
            "fault": "J08",
            "intended_rule": "J08.R3",
            "critical": True,
            "rules": {
                "J08.R1": "Anonymous and cross-user API updates are denied with 401 and 403.",
                "J08.R2": "A browser edit of another owner's bookmark is denied.",
                "J08.R3": "Committed data keeps the denied owner's bookmark unchanged.",
                "J08.R4": "The owner still reads the original values.",
                "J08.R5": "A permitted update by the owner succeeds and is committed.",
            },
            "steps": [
                _api_login("s01", "alice", "J08.R1"),
                _login("s02", "bob", "J08.R1"),
                _api(
                    "s03",
                    "bob",
                    "J08.R1",
                    "PUT",
                    "/api/bookmarks/2",
                    json=_edit("Anonymous", "https://example.test/x"),
                    anonymous=True,
                ),
                _api(
                    "s04",
                    "bob",
                    "J08.R1",
                    "PUT",
                    "/api/bookmarks/2",
                    json=_edit("Pwned by bob", "https://example.test/pwned", ["owned"]),
                ),
                _reader("s05", "J08.R3"),
                _get("s06", "bob", "J08.R2", "/bookmarks/2/edit", reads=("path", "error", "form")),
                _api(
                    "s07",
                    "bob",
                    "J08.R2",
                    "POST",
                    "/bookmarks/2",
                    form={
                        "title": "Pwned again",
                        "url": "https://example.test/pwned2",
                        "tags": "x",
                    },
                ),
                _reader("s08", "J08.R3"),
                _api("s09", "alice", "J08.R4", "GET", "/api/bookmarks/2"),
                _api(
                    "s10",
                    "bob",
                    "J08.R5",
                    "PUT",
                    "/api/bookmarks/4",
                    json=_edit("Shell one-liners (bob)", "https://example.test/bob/4", ["tools"]),
                ),
                _reader("s11", "J08.R5"),
            ],
        },
        {
            "id": "J09",
            "title": "Delete and check remaining relationships",
            "required_rejection": "Identical 204 with wrong-owner deletion",
            "fault": "J09",
            "intended_rule": "J09.R2",
            "critical": True,
            "rules": {
                "J09.R1": "Deleting another owner's bookmark returns the same 204 as any delete.",
                "J09.R2": "Committed data keeps the other owner's bookmark and tag links.",
                "J09.R3": "The owner still lists the bookmark and its tag counts.",
                "J09.R4": "Deleting an own bookmark returns 204 and removes its row and tag links.",
                "J09.R5": "Overlapping tags of other owners keep their counts.",
                "J09.R6": "Deleting a missing key is an idempotent 204.",
            },
            "steps": [
                _login("s01", "alice", "J09.R1"),
                _api_login("s02", "bob", "J09.R1"),
                _api("s03", "bob", "J09.R1", "DELETE", "/api/bookmarks/6"),
                _reader("s04", "J09.R2"),
                _api("s05", "alice", "J09.R3", "GET", "/api/bookmarks"),
                _api("s06", "alice", "J09.R3", "GET", "/api/tags"),
                _step(
                    "s07",
                    "alice",
                    "click",
                    "J09.R4",
                    selector='li[data-id="22"] button.delete',
                    reads=["path", "error", "rows", "pager"],
                ),
                _reader("s08", "J09.R4"),
                _api("s09", "bob", "J09.R5", "GET", "/api/tags"),
                _api_login("s10", "dana", "J09.R6"),
                _api("s11", "dana", "J09.R6", "DELETE", "/api/bookmarks/9999"),
                _reader("s12", "J09.R6"),
            ],
        },
        {
            "id": "J10",
            "title": "First insertion over nonempty history",
            "required_rejection": "Reused or conflicting key",
            "fault": "J10",
            "intended_rule": "J10.R2",
            "critical": True,
            "rules": {
                "J10.R1": "Committed history keeps deleted keys in the sequence before the insertion.",
                "J10.R2": "The first created bookmark gets a key above every historic key.",
                "J10.R3": "Committed data holds the new row, unchanged history and the advanced sequence.",
                "J10.R4": "Later insertions by other actors and channels continue without conflict.",
            },
            "steps": [
                _api_login("s01", "alice", "J10.R1"),
                _reader("s02", "J10.R1"),
                _api(
                    "s03",
                    "alice",
                    "J10.R2",
                    "POST",
                    "/api/bookmarks",
                    json={"title": "First over history", "url": "https://example.test/first"},
                ),
                _reader("s04", "J10.R3"),
                _api_login("s05", "bob", "J10.R4"),
                _api(
                    "s06",
                    "bob",
                    "J10.R4",
                    "POST",
                    "/api/bookmarks",
                    json={"title": "Second", "url": "https://example.test/second"},
                ),
                _login("s07", "dana", "J10.R4"),
                _step(
                    "s08",
                    "dana",
                    "form",
                    "J10.R4",
                    path="/new",
                    fills={"#title": "Third", "#url": "https://example.test/third"},
                    submit="#save",
                    reads=["path", "error", "rows"],
                ),
                _reader("s09", "J10.R4"),
            ],
        },
    ]


def build_rules() -> dict:
    return {
        "version": 1,
        "page_size": 3,
        "normalizers": [
            {"kind": "timestamp", "where": "fields", "key": "created_at"},
            {"kind": "session_cookie", "where": "headers", "key": "cookie_value"},
        ],
        "difference_kinds": ["missing", "null", "shape", "precision", "value"],
        "journeys": _journeys(),
    }


class FrozenRules:
    """Rules document with a digest computed once, before any execution."""

    def __init__(self, doc=None):
        self._text = canonical(build_rules() if doc is None else doc)
        self.digest = hashlib.sha256(self._text).hexdigest()

    @property
    def doc(self) -> dict:
        return json.loads(self._text)

    def verify(self):
        if hashlib.sha256(self._text).hexdigest() != self.digest:
            raise RuntimeError("rules_changed")

    @property
    def journeys(self) -> dict:
        return {journey["id"]: journey for journey in self.doc["journeys"]}

    def obligations(self) -> list[str]:
        return [rule for journey in self.doc["journeys"] for rule in journey["rules"]]


# ---- Normalization and differences ------------------------------------------------------

_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")


def _normalize_fields(value, key):
    if isinstance(value, dict):
        return {
            k: (
                "<timestamp>"
                if k == key and isinstance(v, str) and _TIMESTAMP.match(v)
                else _normalize_fields(v, key)
            )
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_normalize_fields(item, key) for item in value]
    return value


def normalize(observation: dict, rules_doc: dict) -> dict:
    """Replace only approved fields: session cookie values and created timestamps."""
    out = copy.deepcopy(observation)
    for rule in rules_doc["normalizers"]:
        if rule["kind"] == "timestamp" and out.get(rule["where"]) is not None:
            out[rule["where"]] = _normalize_fields(out[rule["where"]], rule["key"])
        if rule["kind"] == "session_cookie":
            headers = out.get(rule["where"])
            value = headers.get(rule["key"]) if isinstance(headers, dict) else None
            if isinstance(value, str) and value:
                headers[rule["key"]] = "<session>"
    return out


def _kind(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    return type(value).__name__


def first_difference(a, b, path=""):
    """Return (path, kind) for the first difference, or None.

    Kinds: missing (key absent on one side), null, shape (type or length), precision (numbers
    that differ only in representation or rounding) and value.
    """
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b)):
            where = f"{path}.{key}" if path else key
            if key not in a or key not in b:
                return where, "missing"
            found = first_difference(a[key], b[key], where)
            if found:
                return found
        return None
    if a is None or b is None:
        return None if a is b else (path, "null")
    if _kind(a) != _kind(b):
        return path, "shape"
    if isinstance(a, list):
        if len(a) != len(b):
            return path, "shape"
        for index, (x, y) in enumerate(zip(a, b)):
            found = first_difference(x, y, f"{path}[{index}]")
            if found:
                return found
        return None
    if isinstance(a, (int, float)) and not isinstance(a, bool):
        if a == b and type(a) is type(b):
            return None
        if math.isclose(a, b, rel_tol=1e-3, abs_tol=0.0) or a == b:
            return path, "precision"
        return path, "value"
    return None if a == b else (path, "value")


STEP_PARTS = ("status", "headers", "fields", "rendered", "reader", "error")


def compare_journey(journey: dict, rules_doc: dict, reference: dict, candidate: dict) -> dict:
    """Compare two runs of one journey. Returns status, first violated rule and per-rule state."""
    rule_state = {rule: "unexercised" for rule in journey["rules"]}
    base = {"journey": journey["id"], "rule": None, "detail": None, "rules": rule_state}
    runs = (reference, candidate)
    if any(run.get("status") == "unsupported" for run in runs):
        return {**base, "status": "unsupported"}
    if any(run.get("status") != "ok" for run in runs):
        return {**base, "status": "missing", "detail": {"reason": "execution_error"}}
    if any(run.get("reader_missing") for run in runs):
        return {**base, "status": "missing", "detail": {"reason": "reader_missing"}}
    first = None
    left, right = reference["observations"], candidate["observations"]
    for index in range(max(len(left), len(right))):
        a = left[index] if index < len(left) else None
        b = right[index] if index < len(right) else None
        probe = a or b
        rule = probe["rule"]
        found = None
        if a is None or b is None or a["step"] != b["step"]:
            found = ("step", "missing")
        else:
            na, nb = normalize(a, rules_doc), normalize(b, rules_doc)
            for part in STEP_PARTS:
                if part not in na and part not in nb:
                    continue
                found = first_difference(
                    {part: na[part]} if part in na else {},
                    {part: nb[part]} if part in nb else {},
                )
                if found:
                    break
        if rule in rule_state:
            if found:
                rule_state[rule] = "different"
            elif rule_state[rule] == "unexercised":
                rule_state[rule] = "matched"
        if found and first is None:
            first = {"step": probe["step"], "index": index, "rule": rule, "path": found[0]}
            first["kind"] = found[1]
    if first:
        return {**base, "status": "different", "rule": first["rule"], "detail": first}
    return {**base, "status": "matched"}


def excerpt(run, detail, limit=600):
    """What one side showed where the first difference was found, as bounded JSON text."""
    try:
        return pluck(run["observations"][detail["index"]], detail["path"], limit)
    except (KeyError, IndexError, TypeError):
        return None


def pluck(value, path, limit=600):
    """The value at a path reported by `first_difference`, as bounded JSON text."""
    try:
        for key, index in re.findall(r"([^.\[\]]+)|\[(\d+)\]", path):
            value = value[key] if key else value[int(index)]
    except (KeyError, IndexError, TypeError):
        return None
    return json.dumps(value, ensure_ascii=False)[:limit]


# ---- Stimuli ---------------------------------------------------------------------------


def _source(step: dict):
    """Describe the input of one step in the shape that repo_profile._stimulus hashes."""
    op = step["op"]
    headers = {"x-pilot-actor": step["actor"], **step.get("headers", {})}
    if op in ("reader", "save_cookie"):
        return None
    if op in ("api", "login_api", "logout_api"):
        if op == "login_api":
            method, path, body = "POST", "/api/login", {"password": step["password"]}
        elif op == "logout_api":
            method, path, body = "POST", "/api/logout", None
        else:
            method, path = step["method"], step["path"]
            body = step.get("json", step.get("form"))
        return SimpleNamespace(channel="http", method=method, path=path, headers=headers, body=body)
    actions = []
    path = step.get("path", "")
    if op == "login_form":
        path = "/login"
        actions = [
            {"action": "fill", "selector": "#password", "value": step["password"]},
            {"action": "click", "selector": "#login-submit"},
        ]
    elif op == "form":
        actions = [{"action": "fill", "selector": s, "value": v} for s, v in step["fills"].items()]
        actions.append({"action": "click", "selector": step["submit"]})
    elif op == "click":
        actions = [{"action": "click", "selector": step["selector"]}]
    elif op == "reload":
        path = "@reload"
    elif op == "restart":
        path = "@restart"
    actions += [{"action": "read", "selector": r} for r in step.get("reads", [])]
    return SimpleNamespace(
        channel="browser", method="GET", path=path, headers=headers, body=actions
    )


def stimulus_ids(steps: list[dict]) -> list[str]:
    """Identity of each input step. Reads and labels never change a stimulus."""
    from .repo_profile import _stimulus

    ids = []
    for step in steps:
        source = _source(step)
        if source is not None:
            ids.append(_stimulus(SimpleNamespace(steps=[SimpleNamespace(source=source)])))
    return ids


def count_stimuli(steps: list[dict]) -> dict:
    ids = stimulus_ids(steps)
    return {"inputs": len(ids), "distinct": len(set(ids))}


# ---- Committed data reader ---------------------------------------------------------------


class ReaderError(RuntimeError):
    pass


def read_committed(db_path) -> dict:
    """Independent read-only projection of the SQLite file, never through the application."""
    path = Path(db_path)
    if not path.is_file():
        raise ReaderError("database_missing")
    try:
        db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    except sqlite3.Error as error:
        raise ReaderError("database_unreadable") from error
    try:
        names = dict(db.execute("SELECT id, username FROM users"))
        owner = {}
        bookmarks = {name: [] for name in names.values()}
        tags_by_bookmark = {}
        for bookmark_id, tag in db.execute(
            "SELECT bt.bookmark_id, t.name FROM bookmark_tags bt JOIN tags t ON t.id = bt.tag_id"
        ):
            tags_by_bookmark.setdefault(bookmark_id, []).append(tag)
        for row in db.execute(
            "SELECT id, owner_id, title, url, archived FROM bookmarks ORDER BY id"
        ):
            owner[row[0]] = row[1]
            bookmarks[names.get(row[1], f"unknown-{row[1]}")].append(
                {
                    "id": row[0],
                    "title": row[2],
                    "url": row[3],
                    "archived": row[4],
                    "tags": sorted(tags_by_bookmark.get(row[0], [])),
                }
            )
        counts = {name: {} for name in names.values()}
        for name, tag, count in db.execute(
            "SELECT u.username, t.name, COUNT(*) FROM tags t JOIN users u ON u.id = t.owner_id"
            " JOIN bookmark_tags bt ON bt.tag_id = t.id JOIN bookmarks b ON b.id = bt.bookmark_id"
            " WHERE b.archived = 0 GROUP BY t.id ORDER BY u.username, t.name"
        ):
            counts[name][tag] = count
        sessions = {name: 0 for name in names.values()}
        for (user_id,) in db.execute("SELECT user_id FROM sessions"):
            sessions[names.get(user_id, f"unknown-{user_id}")] += 1
        sequence = db.execute("SELECT seq FROM sqlite_sequence WHERE name = 'bookmarks'").fetchone()
        orphans = db.execute(
            "SELECT COUNT(*) FROM bookmark_tags bt LEFT JOIN bookmarks b ON b.id = bt.bookmark_id"
            " WHERE b.id IS NULL"
        ).fetchone()[0]
        crossed = db.execute(
            "SELECT COUNT(*) FROM bookmark_tags bt JOIN bookmarks b ON b.id = bt.bookmark_id"
            " JOIN tags t ON t.id = bt.tag_id WHERE t.owner_id != b.owner_id"
        ).fetchone()[0]
        return {
            "bookmarks": bookmarks,
            "tag_counts": counts,
            "sessions": sessions,
            "sequence": sequence[0] if sequence else None,
            "orphan_links": orphans,
            "foreign_links": crossed,
        }
    except sqlite3.Error as error:
        raise ReaderError("projection_failed") from error
    finally:
        db.close()


# ---- Implementations and processes -------------------------------------------------------


class RunError(RuntimeError):
    pass


# Storage errors in server logs: SQLite driver messages from Python and Node.
STORAGE_ERROR = re.compile(r"(?:sqlite3\.\w*Error|SqliteError|SQLITE_\w+)\W{1,3}[^\r\n]{1,160}")


@dataclass(frozen=True)
class Implementation:
    name: str
    directory: Path
    kind: str
    entry: str
    journeys: tuple
    fault: str = ""
    data_fault: str = ""
    start: dict | None = None

    def command(self, port, db, seed):
        runner = sys.executable if self.kind == "python" else "node"
        return [runner, self.entry, "--port", str(port), "--db", str(db), "--seed", str(seed)]


def load_implementation(directory, fault="", data_fault="") -> Implementation:
    root = Path(directory).resolve()
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf8"))
    if manifest.get("kind") not in ("node", "python", "container"):
        raise RunError("unsupported_kind")
    entry = manifest.get("entry", "")
    target = (root / entry).resolve()
    if not entry or root not in target.parents or not target.is_file():
        raise RunError("invalid_entry")
    if fault and not re.fullmatch(r"J\d\d", fault):
        raise RunError("invalid_fault")
    if data_fault and not re.fullmatch(r"[a-z][a-z_]{0,39}", data_fault):
        raise RunError("invalid_fault")
    return Implementation(
        str(manifest.get("name", root.name)),
        root,
        manifest["kind"],
        entry,
        tuple(manifest.get("journeys", ())),
        fault,
        data_fault,
        manifest.get("start"),
    )


def tree_digest(directory, extra="") -> str:
    root = Path(directory).resolve()
    h = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if not path.is_file() or SKIP_DIRS & set(rel.parts) or path.name.endswith(SKIP_SUFFIXES):
            continue
        h.update(rel.as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    h.update(extra.encode())
    return h.hexdigest()


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class AppServer:
    def __init__(self, impl: Implementation, db, seed, workdir):
        self.impl, self.db, self.seed = impl, Path(db), Path(seed)
        self.port = _free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.log = Path(workdir) / f"server-{self.port}.log"
        self.process = None

    def _env(self):
        env = {key: os.environ[key] for key in ENV_ALLOWLIST if key in os.environ}
        env["PYTHONIOENCODING"] = "utf-8"
        # Running a candidate never writes into its tree (attested digests stay exact).
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        if self.impl.fault:
            env["BISIM_PILOT_FAULT"] = self.impl.fault
        if self.impl.data_fault:
            env["BISIM_DATA_FAULT"] = self.impl.data_fault
        return env

    def start(self, timeout=20):
        with self.log.open("ab") as log:
            self.process = subprocess.Popen(
                self.impl.command(self.port, self.db, self.seed),
                cwd=self.impl.directory,
                env=self._env(),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
            )
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RunError("startup_failed")
            try:
                urllib.request.urlopen(self.base + "/api/me", timeout=2).close()
                return
            except urllib.error.HTTPError:
                return
            except OSError:
                time.sleep(0.05)
        self.stop()
        raise RunError("startup_timeout")

    def alive(self):
        return self.process is not None and self.process.poll() is None

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.kill()
        if self.process:
            self.process.wait(timeout=10)

    def restart(self):
        self.stop()
        for attempt in range(5):
            try:
                self.start()
                return
            except RunError:
                if attempt == 4:
                    raise
                time.sleep(0.2)


# ---- Browser driver ----------------------------------------------------------------------


class BrowserError(RuntimeError):
    pass


class BrowserClient:
    """Line-oriented client for scripts/pilot_browser.mjs. Safe for concurrent callers."""

    def __init__(self, script=DEFAULT_BROWSER):
        self.script = Path(script)
        if not self.script.is_file():
            raise BrowserError("browser_driver_missing")
        self.process = subprocess.Popen(
            ["node", str(self.script)],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf8",
        )
        self._write = threading.Lock()
        self._lock = threading.Lock()
        self._next = 0
        self._waiting = {}
        threading.Thread(target=self._pump, daemon=True).start()
        self.version = self.call("ping")["version"]

    def _pump(self):
        for line in self.process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            with self._lock:
                slot = self._waiting.pop(message.get("id"), None)
            if slot:
                slot["reply"] = message
                slot["event"].set()
        with self._lock:
            pending, self._waiting = list(self._waiting.values()), {}
        for slot in pending:
            slot["reply"] = {"ok": False, "error": "browser_exited"}
            slot["event"].set()

    def call(self, cmd, timeout=40, **args):
        slot = {"event": threading.Event(), "reply": None}
        with self._lock:
            self._next += 1
            call_id = self._next
            self._waiting[call_id] = slot
        with self._write:
            try:
                self.process.stdin.write(
                    json.dumps({"id": call_id, "cmd": cmd, "args": args}) + "\n"
                )
                self.process.stdin.flush()
            except OSError as error:
                raise BrowserError("browser_exited") from error
        if not slot["event"].wait(timeout):
            raise BrowserError("browser_timeout")
        reply = slot["reply"]
        if not reply["ok"]:
            raise BrowserError(sanitize(reply["error"]))
        return reply["result"]

    def close(self):
        try:
            self.process.stdin.write(json.dumps({"id": 0, "cmd": "quit"}) + "\n")
            self.process.stdin.flush()
            self.process.wait(timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            self.process.kill()


# ---- Journey execution -------------------------------------------------------------------


def _cookie_parts(header):
    if not header:
        return {"cookie_name": None, "cookie_value": None, "cookie_cleared": None}
    first = header.split("\n")[0]
    name, _, rest = first.split(";")[0].partition("=")
    return {
        "cookie_name": name.strip(),
        "cookie_value": rest.strip(),
        "cookie_cleared": "max-age=0" in first.lower(),
    }


def _substitute(value, variables):
    if isinstance(value, str):
        whole = re.fullmatch(r"\$\{(\w+)\}", value)
        if whole:
            return variables[whole.group(1)]
        return re.sub(r"\$\{(\w+)\}", lambda m: str(variables[m.group(1)]), value)
    if isinstance(value, dict):
        return {k: _substitute(v, variables) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute(v, variables) for v in value]
    return value


def _dotted(value, path):
    for part in path.split("."):
        value = value[part]
    return value


class Scenario:
    """One journey on one implementation: fresh data, one browser context per actor."""

    def __init__(
        self,
        impl,
        browser,
        seed,
        workdir,
        label,
        reader,
        *,
        server_factory=AppServer,
        observe=None,
        prepare=None,
    ):
        self.impl, self.browser, self.reader = impl, browser, reader
        self.label = label
        self.workdir = Path(workdir)
        self.db = self.workdir / "data.sqlite"
        self.server = server_factory(impl, self.db, seed, self.workdir)
        self.contexts = set()
        self.vars = {}
        self.reader_missing = False
        # Optional data hooks: observe(db) after start and every step, prepare(db) before start.
        self.observe, self.prepare = observe, prepare
        self.states = []

    def _sync(self):
        # Remote servers copy their database file out before an independent read.
        sync = getattr(self.server, "sync", None)
        if sync:
            sync()

    def _record(self, after):
        if self.observe is not None:
            self._sync()
            self.states.append({"after": after, "state": self.observe(self.db)})

    def _log_errors(self):
        log = getattr(self.server, "log", None)
        try:
            text = Path(log).read_text(encoding="utf8", errors="replace") if log else ""
        except OSError:
            return []
        return sorted({sanitize(m.group(0), 120) for m in STORAGE_ERROR.finditer(text)})

    def _context(self, actor):
        name = f"{self.label}:{actor}"
        if name not in self.contexts:
            self.browser.call("open", ctx=name, base=self.server.base)
            self.contexts.add(name)
        return name

    def _page(self, step, name):
        reads = step.get("reads") or PAGE_READS
        page = self.browser.call("read", ctx=name)["page"]
        return {key: page[key] for key in reads}

    def _browser_step(self, step, name):
        op = step["op"]
        if op == "login_form":
            self.browser.call("goto", ctx=name, path="/login")
            self.browser.call("fill", ctx=name, selector="#username", value=step["actor"])
            self.browser.call("fill", ctx=name, selector="#password", value=step["password"])
            nav = self.browser.call("click", ctx=name, selector="#login-submit")
        elif op == "goto":
            nav = self.browser.call("goto", ctx=name, path=step["path"])
        elif op == "reload":
            nav = self.browser.call("reload", ctx=name)
        elif op == "click":
            nav = self.browser.call("click", ctx=name, selector=step["selector"])
        else:
            self.browser.call("goto", ctx=name, path=step["path"])
            for selector, value in step["fills"].items():
                self.browser.call("fill", ctx=name, selector=selector, value=value)
            if step.get("save_token"):
                token = self.browser.call("value", ctx=name, selector='input[name="token"]')
                self.vars[step["save_token"]] = token["value"]
            nav = self.browser.call("click", ctx=name, selector=step["submit"])
        return {"channel": "browser", "status": nav["status"], "rendered": self._page(step, name)}

    def _api_step(self, step, name):
        op = step["op"]
        if op == "login_api":
            body = {"method": "POST", "path": "/api/login"}
            body["json"] = {"username": step["actor"], "password": step["password"]}
        elif op == "logout_api":
            body = {"method": "POST", "path": "/api/logout"}
        else:
            body = {"method": step["method"], "path": step["path"]}
            for key in ("json", "form", "headers"):
                if key in step:
                    body[key] = _substitute(step[key], self.vars)
        if step.get("anonymous"):
            body["cookie"] = ""
        if step.get("cookie_var"):
            body["cookie"] = self.vars[step["cookie_var"]]
        result = self.browser.call("request", ctx=name, base=self.server.base, **body)
        for var, path in step.get("save", {}).items():
            self.vars[var] = _dotted(result["json"], path)
        headers = {
            "location": result["location"],
            # Redirect and empty bodies carry no public contract.
            "content_type": result["contentType"]
            if result["status"] not in range(300, 400) and result["status"] != 204
            else None,
            **_cookie_parts(result["setCookie"]),
        }
        return {
            "channel": "api",
            "status": result["status"],
            "headers": headers,
            "fields": result["json"],
            # Coverage evidence for proposed journeys. It is never compared.
            **({"request": [body["method"], body["path"]]} if self.impl.start else {}),
        }

    def execute(self, step) -> dict | None:
        op = step["op"]
        base = {"step": step["id"], "rule": step["rule"], "actor": step["actor"]}
        try:
            if op == "reader":
                try:
                    if self.reader is None:
                        raise ReaderError("reader_missing")
                    self._sync()
                    return {**base, "channel": "reader", "reader": self.reader(self.db)}
                except ReaderError:
                    self.reader_missing = True
                    return {**base, "channel": "reader", "reader": None}
            if op == "restart":
                self.server.restart()
                return {**base, "channel": "process", "fields": {"restarted": True}}
            name = self._context(step["actor"])
            if op == "save_cookie":
                self.vars[step["var"]] = self.browser.call("cookie", ctx=name)["value"]
                return None
            if op in ("api", "login_api", "logout_api"):
                return {**base, **self._api_step(step, name)}
            return {**base, **self._browser_step(step, name)}
        except (BrowserError, KeyError, TypeError) as error:
            if not self.server.alive():
                raise RunError("server_exited") from error
            return {**base, "channel": "error", "error": sanitize(error, 80)}

    def run(self, steps) -> dict:
        observations = []
        failed = None
        try:
            if self.prepare is not None:
                try:
                    self.prepare(self.db)
                except (OSError, ValueError, RunError) as error:
                    raise RunError("prepare_failed") from error
            self.server.start()
            self._record("start")
            for step in steps:
                observation = self.execute(step)
                if observation is not None:
                    observations.append(observation)
                if step["op"] not in ("reader", "save_cookie"):
                    self._record(step["id"])
        except (RunError, BrowserError) as error:
            failed = {"status": "error", "error": sanitize(error, 80), "observations": []}
            return failed
        finally:
            for name in self.contexts:
                try:
                    self.browser.call("close", ctx=name)
                except BrowserError:
                    pass
            self.server.stop()
            if self.observe is not None and failed is not None:
                failed.update(states=self.states, log_errors=self._log_errors())
        result = {
            "status": "ok",
            "error": None,
            "reader_missing": self.reader_missing,
            "observations": observations,
        }
        if self.observe is not None:
            result.update(states=self.states, log_errors=self._log_errors())
        return result


class Runner:
    """Runs journey plans for implementations. One server and one scratch directory each."""

    def __init__(
        self,
        browser,
        seed=DEFAULT_SEED,
        reader=read_committed,
        workdir=None,
        *,
        server_factory=AppServer,
        observe=None,
    ):
        self.browser, self.seed, self.reader = browser, Path(seed), reader
        self.server_factory, self.observe = server_factory, observe
        self._own = workdir is None
        self.workdir = Path(workdir or tempfile.mkdtemp(prefix="bisim-pilot-"))
        self._count = 0
        self._lock = threading.Lock()

    def run(self, impl: Implementation, journey: dict, steps=None, prepare=None) -> dict:
        if journey["id"] not in impl.journeys:
            return {"status": "unsupported", "error": None, "observations": []}
        with self._lock:
            self._count += 1
            fault = impl.fault or impl.data_fault or "clean"
            label = f"{impl.name}-{fault}-{journey['id']}-{self._count}"
        scratch = self.workdir / label
        scratch.mkdir(parents=True)
        try:
            scenario = Scenario(
                impl,
                self.browser,
                self.seed,
                scratch,
                label,
                self.reader,
                server_factory=self.server_factory,
                observe=self.observe,
                prepare=prepare,
            )
            return scenario.run(journey["steps"] if steps is None else steps)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    def close(self):
        if self._own:
            shutil.rmtree(self.workdir, ignore_errors=True)


# ---- Mutants, coverage and verdict -------------------------------------------------------


def classify_mutant(journey: dict, comparisons: dict | None) -> dict:
    """Classify one seeded fault: killed only when its intended rule is the first violated rule.

    A fault seen only by another rule survives. A crash, startup failure or missing reader is
    uncertain and never counts as a kill.
    """
    intended = comparisons.get(journey["id"]) if comparisons else None
    seen = sorted(
        j
        for j, c in (comparisons or {}).items()
        if c["status"] == "different" and j != journey["id"]
    )
    out = {"fault": journey["fault"], "intended_rule": journey["intended_rule"], "other": seen}
    if intended is None:
        return {**out, "outcome": "surviving", "reason": "journey_not_exercised"}
    if intended["status"] == "different":
        if intended["rule"] == journey["intended_rule"]:
            return {**out, "outcome": "killed", "reason": "intended_rule"}
        return {
            **out,
            "outcome": "surviving",
            "reason": "wrong_rule",
            "seen_rule": intended["rule"],
        }
    if intended["status"] == "matched":
        return {**out, "outcome": "surviving", "reason": "not_detected"}
    return {**out, "outcome": "uncertain", "reason": intended["status"]}


def evaluate(rules: FrozenRules, selected, reference: dict, candidate: dict, mutants=None) -> dict:
    """Pure verdict from stored observations. Used live and again when evidence is reloaded."""
    rules.verify()
    doc = rules.doc
    journeys = {j["id"]: j for j in doc["journeys"]}
    selected = [j for j in journeys if j in set(selected)]
    results = {}
    for jid in selected:
        results[jid] = compare_journey(
            journeys[jid],
            doc,
            reference.get(jid, {"status": "error"}),
            candidate.get(jid, {"status": "error"}),
        )
    approved = bool(selected) and all(results[j]["status"] == "matched" for j in selected)
    mutant_report = None
    if mutants is not None:
        mutant_report = {}
        for jid, journey in journeys.items():
            runs = mutants.get(journey["fault"])
            comparisons = None
            if runs is not None and jid in selected:
                comparisons = {
                    j: compare_journey(
                        journeys[j], doc, reference.get(j, {"status": "error"}), runs[j]
                    )
                    for j in selected
                    if j in runs
                }
            mutant_report[journey["fault"]] = classify_mutant(journey, comparisons)
    exercised = matched = 0
    unmatched, unexercised = [], []
    for jid, journey in journeys.items():
        for rule in journey["rules"]:
            state = results[jid]["rules"][rule] if jid in results else "unexercised"
            if state == "unexercised":
                unexercised.append(rule)
                continue
            exercised += 1
            if state == "matched" and results[jid]["status"] != "missing":
                matched += 1
            else:
                unmatched.append(rule)
    steps = [step for j in selected for step in journeys[j]["steps"]]
    missing_readers = sorted(
        j
        for j in selected
        if results[j]["detail"] and results[j]["detail"].get("reason") == "reader_missing"
    )
    blockers = [f"obligation_unexercised:{r}" for r in unexercised]
    blockers += [f"obligation_unmatched:{r}" for r in unmatched]
    blockers += [f"reader_missing:{j}" for j in missing_readers]
    if mutant_report is None:
        blockers.append("mutants_not_run")
    else:
        for fault, item in sorted(mutant_report.items()):
            if item["outcome"] != "killed":
                blockers.append(f"mutant_{item['outcome']}:{fault}")
    coverage = {
        "obligations": len(unexercised) + exercised,
        "exercised": exercised,
        "matched": matched,
        "stimuli": count_stimuli(steps),
        "blockers": blockers,
        "full": approved and not blockers,
    }
    return {
        "rules_digest": rules.digest,
        "selected": selected,
        "journeys": {
            j: {k: results[j][k] for k in ("status", "rule", "detail", "rules")} for j in selected
        },
        "approved": approved,
        "coverage": coverage,
        "mutants": mutant_report,
    }


def minimize_reproducer(steps, first_index, rule, reproduces, budget=8) -> dict:
    """Shortest prefix, then fewest actors, then fewest steps that still violate `rule` first.

    `reproduces(steps)` re-executes a candidate plan and returns its first violated rule.
    The caller keeps the original witness; this returns only the reduced plan.
    """
    attempts = 0

    def holds(plan):
        nonlocal attempts
        attempts += 1
        return reproduces(plan) == rule

    current = list(steps[: first_index + 1])
    verified = holds(current)
    if not verified:
        return {"steps": list(steps), "attempts": attempts, "verified": False, "exhausted": False}
    last = current[-1]
    actors = sorted({s["actor"] for s in current} - {last["actor"]})
    for actor in actors:
        if attempts >= budget:
            break
        trial = [s for s in current if s["actor"] != actor]
        if holds(trial):
            current = trial
    for index in range(len(current) - 2, -1, -1):
        if attempts >= budget:
            break
        trial = current[:index] + current[index + 1 :]
        if holds(trial):
            current = trial
    return {
        "steps": current,
        "attempts": attempts,
        "verified": True,
        "exhausted": attempts >= budget,
    }


def reproducer_record(journey, comparison, reproduces, budget=8) -> dict:
    detail = comparison["detail"]
    index = next(i for i, s in enumerate(journey["steps"]) if s["id"] == detail["step"])
    minimized = minimize_reproducer(journey["steps"], index, comparison["rule"], reproduces, budget)
    plan = minimized["steps"]
    return {
        "journey": journey["id"],
        "rule": comparison["rule"],
        "original": {
            "steps": [s["id"] for s in journey["steps"]],
            "actors": sorted({s["actor"] for s in journey["steps"]}),
            "digest": digest(journey["steps"]),
        },
        "minimized": {
            "steps": [s["id"] for s in plan],
            "actors": sorted({s["actor"] for s in plan}),
            "digest": digest(plan),
            "plan": plan,
        },
        "attempts": minimized["attempts"],
        "verified": minimized["verified"],
    }


# ---- Evidence journal --------------------------------------------------------------------


class Journal:
    """Append-only, hash-chained evidence store. Earlier differences are never replaced."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = self.directory / "journal.json"
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / "observations").mkdir(exist_ok=True)
        (self.directory / "rules").mkdir(exist_ok=True)
        self._lock = threading.Lock()

    def _load(self) -> list:
        if not self.path.exists():
            return []
        return json.loads(self.path.read_text(encoding="utf8"))["entries"]

    def _store(self, name, value) -> str:
        key = digest(value)
        target = self.directory / name / f"{key}.json"
        if not target.exists():
            temp = target.with_suffix(".tmp")
            temp.write_bytes(canonical(value))
            os.replace(temp, target)
        return key

    def _load_blob(self, name, key):
        target = self.directory / name / f"{key}.json"
        data = target.read_bytes()
        if hashlib.sha256(data).hexdigest() != key:
            raise ValueError("evidence_tampered")
        return json.loads(data)

    def record(
        self, rules: FrozenRules, candidate_digest, reference_digest, environment, payload, verdict
    ):
        """Persist one run and return the effective verdict for that candidate digest."""
        with self._lock:
            entries = self._load()
            rules_key = self._store("rules", rules.doc)
            obs_key = self._store("observations", payload)
            entry = {
                "seq": len(entries) + 1,
                "prev": entries[-1]["entry_digest"] if entries else "",
                "candidate_digest": candidate_digest,
                "reference_digest": reference_digest,
                "rules_digest": rules_key,
                "environment": environment,
                "observations_digest": obs_key,
                "verdict": verdict,
            }
            entry["entry_digest"] = digest(entry)
            entries.append(entry)
            temp = self.path.with_suffix(".tmp")
            temp.write_bytes(canonical({"version": 1, "entries": entries}))
            os.replace(temp, self.path)
        return self.effective(candidate_digest)

    def verify_entry(self, entry) -> bool:
        """Recompute the verdict from stored evidence and compare it with the stored one."""
        try:
            body = {k: v for k, v in entry.items() if k != "entry_digest"}
            if digest(body) != entry["entry_digest"]:
                return False
            rules = FrozenRules(self._load_blob("rules", entry["rules_digest"]))
            payload = self._load_blob("observations", entry["observations_digest"])
            if rules.digest != entry["rules_digest"]:
                return False
            again = evaluate(
                rules,
                payload["selected"],
                payload["reference"],
                payload["candidate"],
                payload.get("mutants"),
            )
            return canonical(again) == canonical(entry["verdict"])
        except (OSError, ValueError, KeyError, RuntimeError):
            return False

    def effective(self, candidate_digest) -> dict:
        entries = self._load()
        chain = True
        previous = ""
        for entry in entries:
            if entry["prev"] != previous:
                chain = False
            previous = entry["entry_digest"]
        mine = [e for e in entries if e["candidate_digest"] == candidate_digest]
        verified = [self.verify_entry(e) for e in mine]
        approvals = [bool(e["verdict"]["approved"]) for e in mine]
        full = [bool(e["verdict"]["coverage"]["full"]) for e in mine]
        first_difference = next((e["seq"] for e, ok in zip(mine, approvals) if not ok), None)
        conflict = len(set(approvals)) > 1
        sound = bool(mine) and chain and all(verified)
        return {
            "candidate_digest": candidate_digest,
            "entries": len(mine),
            "verified": sound,
            "conflict": conflict,
            "first_difference": first_difference,
            "approved": sound and all(approvals) and not conflict,
            "released": sound and all(approvals) and all(full) and not conflict,
        }


# ---- Orchestration -----------------------------------------------------------------------


def _node_version():
    try:
        return subprocess.run(
            ["node", "--version"], check=False, capture_output=True, text=True, timeout=20
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _package_version(directory, package):
    lock = Path(directory) / "package-lock.json"
    try:
        return json.loads(lock.read_text(encoding="utf8"))["packages"][f"node_modules/{package}"][
            "version"
        ]
    except (OSError, KeyError, ValueError):
        return None


def describe_environment(browser, seed, reference: Implementation, candidate: Implementation):
    from importlib import metadata

    versions = {}
    for package in ("flask",):
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = None
    versions["express"] = _package_version(reference.directory, "express")
    return {
        "python": sys.version.split()[0],
        "node": _node_version(),
        "browser": getattr(browser, "version", None),
        "platform": sys.platform,
        "packages": versions,
        "seed_digest": hashlib.sha256(Path(seed).read_bytes()).hexdigest(),
        "reference": reference.name,
        "candidate": candidate.name,
        "fault": candidate.fault or None,
    }


def run_pilot(
    reference_dir,
    candidate_dir,
    evidence_dir,
    *,
    fault="",
    journeys=None,
    mutants=True,
    seed=DEFAULT_SEED,
    reader=read_committed,
    browser=None,
    budget=8,
    workers=4,
    server_factory=AppServer,
    rules=None,
) -> dict:
    """Run reference and candidate journeys, evaluate, minimize, journal and return a report."""
    rules = rules or FrozenRules()
    doc_journeys = rules.journeys
    selected = list(journeys) if journeys else list(doc_journeys)
    unknown = [j for j in selected if j not in doc_journeys]
    if unknown:
        raise RunError("unknown_journey")
    reference = load_implementation(reference_dir)
    candidate = load_implementation(candidate_dir, fault)
    owned = browser is None
    browser = browser or BrowserClient()
    runner = Runner(browser, seed, reader, server_factory=server_factory)
    try:
        with ThreadPoolExecutor(workers) as pool:
            ref_jobs = {j: pool.submit(runner.run, reference, doc_journeys[j]) for j in selected}
            cand_jobs = {j: pool.submit(runner.run, candidate, doc_journeys[j]) for j in selected}
            sweep = {}
            if mutants and not fault:
                for jid, journey in doc_journeys.items():
                    if jid not in selected:
                        continue
                    variant = load_implementation(candidate_dir, journey["fault"])
                    sweep[journey["fault"]] = {
                        j: pool.submit(runner.run, variant, doc_journeys[j]) for j in selected
                    }
            ref_runs = {j: f.result() for j, f in ref_jobs.items()}
            cand_runs = {j: f.result() for j, f in cand_jobs.items()}
            mutant_runs = None
            if mutants and not fault:
                mutant_runs = {
                    name: {j: f.result() for j, f in jobs.items()} for name, jobs in sweep.items()
                }
        verdict = evaluate(rules, selected, ref_runs, cand_runs, mutant_runs)
        reproducers = _reproducers(
            runner,
            reference,
            candidate_dir,
            candidate,
            doc_journeys,
            rules.doc,
            verdict,
            ref_runs,
            mutant_runs,
            budget,
            workers,
        )
        env = describe_environment(browser, seed, reference, candidate)
        payload = {
            "selected": verdict["selected"],
            "reference": ref_runs,
            "candidate": cand_runs,
            "mutants": mutant_runs,
            "reproducers": reproducers,
        }
        candidate_key = tree_digest(candidate.directory, fault)
        effective = Journal(evidence_dir).record(
            rules,
            candidate_key,
            tree_digest(reference.directory),
            env,
            payload,
            verdict,
        )
    finally:
        runner.close()
        if owned:
            browser.close()
    released = bool(verdict["coverage"]["full"] and effective["released"])
    return {
        "rules_digest": rules.digest,
        "candidate_digest": candidate_key,
        "environment": env,
        "journeys": {
            j: {"status": r["status"], "rule": r["rule"], "detail": r["detail"]}
            for j, r in verdict["journeys"].items()
        },
        "approved": verdict["approved"],
        "coverage": verdict["coverage"],
        "mutants": verdict["mutants"],
        "reproducers": reproducers,
        "excerpts": {
            j: {
                "expected": excerpt(ref_runs[j], r["detail"]),
                "actual": excerpt(cand_runs[j], r["detail"]),
            }
            for j, r in verdict["journeys"].items()
            if r["status"] == "different"
        },
        "evidence": effective,
        "released": released,
    }


def _reproducers(
    runner,
    reference,
    candidate_dir,
    candidate,
    journeys,
    doc,
    verdict,
    ref_runs,
    mutant_runs,
    budget,
    workers,
):
    """Minimize each difference of the clean candidate and each killed mutant."""
    jobs = []
    for jid, result in verdict["journeys"].items():
        if result["status"] == "different":
            jobs.append(("candidate", candidate, jid, result))
    for fault, item in (verdict["mutants"] or {}).items():
        if item["outcome"] == "killed":
            jid = fault
            comparison = compare_journey(journeys[jid], doc, ref_runs[jid], mutant_runs[fault][jid])
            jobs.append((fault, load_implementation(candidate_dir, fault), jid, comparison))

    def work(job):
        name, impl, jid, comparison = job
        journey = journeys[jid]

        def reproduces(steps):
            with ThreadPoolExecutor(2) as pair:
                left = pair.submit(runner.run, reference, journey, steps)
                right = pair.submit(runner.run, impl, journey, steps)
                found = compare_journey(journey, doc, left.result(), right.result())
            return found["rule"] if found["status"] == "different" else None

        return name, jid, reproducer_record(journey, comparison, reproduces, budget)

    with ThreadPoolExecutor(max(1, workers // 2)) as pool:
        out = {}
        for name, jid, record in pool.map(work, jobs):
            out.setdefault(name, {})[jid] = record
    return out
