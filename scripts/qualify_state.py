"""C3 public-service qualification recipe. All identities are disposable and offline."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time
from contextlib import closing
from copy import deepcopy
from pathlib import Path

LOCK = "972e98c565048230bd337df804eb6af98d3028730e9ea0b78936851f8a3d3706"
COMMIT = "33a9c58f57225a81d820ebd47bae653264fcbc59"
TREE = {
    "nt": "ee415093ec5faf5e2e673b15bd8ed4a406b36f7c3a1328039f4e2d2fec6990b6",
    "posix": "099bc717d0584d3af1949775b7da75841f461627e4bd1c5bfb6d3331fad94b6b",
}
URL = "https://example.invalid/shared"
SEED = """
from bookmarks.models import User,ApiToken,Bookmark,Tag
from django.utils.timezone import now
alice, bob = [User.objects.create_user(name,password='synthetic-login') for name in ('alice','bob')]
for owner in (alice,bob):
    ApiToken.objects.create(user=owner,key='fixture-'+owner.username,name='disposable')
protected = Bookmark.objects.create(owner=bob,url='https://example.invalid/shared',title='Protected',date_added=now(),date_modified=now())
protected.tags.add(Tag.objects.create(owner=bob,name='history',date_added=now()))
"""
PROTECTED = [2, 1, URL, "Protected", False]


def write_seed(output):
    """Independent expected projection of the same synthetic pre-operation state."""
    with output.open("xb"):
        pass
    with closing(sqlite3.connect(output)) as db, db:
        db.executescript("""
            CREATE TABLE bookmarks(
                owner_id INTEGER NOT NULL, bookmark_id INTEGER NOT NULL,
                url TEXT NOT NULL, title TEXT NOT NULL, is_archived INTEGER NOT NULL,
                PRIMARY KEY(owner_id,bookmark_id)
            );
            CREATE TABLE edges(
                owner_id INTEGER NOT NULL, bookmark_id INTEGER NOT NULL,
                tag_id INTEGER NOT NULL, tag_name TEXT NOT NULL,
                PRIMARY KEY(owner_id,tag_id),
                FOREIGN KEY(owner_id,bookmark_id) REFERENCES bookmarks(owner_id,bookmark_id)
            );
        """)
        db.execute("INSERT INTO bookmarks VALUES(?,?,?,?,?)", PROTECTED)
        db.execute("INSERT INTO edges VALUES(2,1,1,'history')")


READER = {
    "id": "bookmarks",
    "kind": "sqlite",
    "file": "data/db.sqlite3",
    "table": "bookmarks_bookmark",
    "columns": ["owner_id", "id", "url", "title", "is_archived"],
    "booleans": ["is_archived"],
    "order": ["owner_id", "id"],
    "identity": ["owner_id", "id"],
}


def source(image):
    return {
        "image": image,
        "locks": {"uv.lock": LOCK},
        "env": {
            "DJANGO_SETTINGS_MODULE": "bookmarks.settings.prod",
            "LD_DISABLE_BACKGROUND_TASKS": "True",
            "LD_ENABLE_REFRESH_FAVICONS": "False",
            "LD_DISABLE_URL_VALIDATION": "True",
        },
        "build": [
            [
                "python3",
                "-c",
                "import os,subprocess,sys;os.makedirs('data',exist_ok=True);subprocess.run([sys.executable,'manage.py','migrate','--noinput','--verbosity','0'],check=True)",
            ]
        ],
        "start": [
            "python3",
            "manage.py",
            "runserver",
            "127.0.0.1:{port}",
            "--noreload",
            "--nothreading",
        ],
        "ready": "/health",
        "seed": [["python3", "manage.py", "shell", "-c", SEED]],
        "readers": [
            deepcopy(READER),
            {
                "id": "edges",
                "kind": "sqlite",
                "file": "data/db.sqlite3",
                "table": "bookmarks_bookmark_tags",
                "columns": ["bookmark_id", "tag_id"],
                "order": ["bookmark_id", "tag_id"],
                "identity": ["bookmark_id", "tag_id"],
            },
        ],
    }


def browser_flow(title):
    return {
        "channel": "browser",
        "path": "/login/",
        "body": [
            {"action": "fill", "label": "Username", "value": "alice"},
            {"action": "fill", "label": "Password", "value": "synthetic-login"},
            {"action": "click", "role": "button", "name": "Login"},
            {"action": "read", "role": "link", "name": title},
            {"action": "click", "role": "button", "name": "Archive"},
            {"action": "click", "role": "link", "name": "Archived"},
            {"action": "read", "role": "link", "name": title},
            {"action": "read", "role": "button", "name": "Unarchive"},
        ],
    }


def case(kind, title, browser=False):
    steps = []
    rules = []

    def rule(name, path, expected, at="response"):
        step = steps[-1]["id"]
        rules.append(
            {"id": step + "." + name, "step": step, "at": at, "path": path, "expected": expected}
        )

    def checkpoint(value=None, archived=False):
        rows = ([[1, 2, URL, value, archived]] if value else []) + [PROTECTED]
        rule("persist", "/bookmarks", rows, "commit")
        rule("relations", "/edges", [[1, 1], [2, 2]] if value else [[1, 1]], "commit")

    def step(name, method, path, status, body=None, user="alice"):
        binding = {
            "channel": "http",
            "method": method,
            "path": "/api/bookmarks/" + path,
            "headers": {"Authorization": "Token fixture-" + user},
            "body": body,
        }
        steps.append({"id": name, "source": binding, "target": deepcopy(binding)})
        rule("status", "/status", status)

    def create(name, text):
        step(
            name,
            "POST",
            "?disable_scraping=1&disable_html_snapshot=1",
            201,
            {"url": URL, "title": text, "tag_names": ["work"]},
        )
        rule("id", "/body/id", 2)
        rule("title", "/body/title", text)
        rule("tags", "/body/tag_names", ["work"])
        checkpoint(text)

    def listing(name, archived):
        step(name, "GET", "archived/" if archived else "", 200)
        rule("count", "/body/count", 1)
        rule("identity", "/body/results/0/id", 2)
        rule("title", "/body/results/0/title", title)
        rule("archive", "/body/results/0/is_archived", archived)
        checkpoint(title, archived)

    create("create", "Draft")
    rules.append(
        {
            "id": "initial",
            "step": "create",
            "at": "before",
            "path": "/bookmarks",
            "expected": [PROTECTED],
        }
    )
    rules.append(
        {
            "id": "initial.edges",
            "step": "create",
            "at": "before",
            "path": "/edges",
            "expected": [[1, 1]],
        }
    )
    create("duplicate", title)
    listing("active", False)
    step("denied", "POST", "2/archive/", 404, user="bob")
    checkpoint(title)
    step("archive", "POST", "2/archive/", 204)
    checkpoint(title, True)
    listing("archived", True)
    step("unarchive", "POST", "2/unarchive/", 204)
    checkpoint(title)
    if browser:
        binding = browser_flow(title)
        steps.append({"id": "ui", "source": binding, "target": deepcopy(binding)})
        rule("visible", "/body", [title, title, "Unarchive"])
        checkpoint(title, True)
    step("delete", "DELETE", "2/", 204)
    checkpoint()
    return {
        "id": kind,
        "kind": kind,
        "actor": "alice",
        "entity": "bookmark",
        "steps": steps,
        "rules": rules,
    }


def scope(browser=True):
    cases = [
        case(kind, title, browser)
        for kind, title in [
            ("control", "Workshop"),
            ("counterexample", "Another title"),
            ("challenge", "Café 東京"),
        ]
    ]
    return {
        "schema": "scope/v1",
        "minutes": 120,
        "selected": ["bookmarks"],
        "operations": [{"schema": "operation/v3", "id": "bookmarks", "cases": cases}],
    }


def mutate(root, scenario):
    path = root / "bookmarks/api/routes.py"
    data = path.read_bytes()
    old = b"        bookmarks.archive_bookmark(bookmark)"
    new = {
        "lost": b"        pass",
        "owner": b"        Bookmark.objects.filter(url=bookmark.url).update(is_archived=True)",
    }[scenario]
    if data.count(old) != 1:
        raise ValueError("Unexpected upstream archive implementation")
    path.write_bytes(data.replace(old, new))


def focused(root, candidate, workspace, profile, doc):
    """Run one fresh reference pair and three focused negative controls.

    This exercises real worker observations. It deliberately does not produce
    any approval, reusable receipt or full service qualification.
    """
    from bisim.repo_driver import observe
    from bisim.repo_evaluate import evaluate
    from bisim.repo_intake import tree_digest
    from bisim.repo_profile import validate_profile, validate_scope

    validated = validate_scope(doc, {})
    first = validated["operations"][0]["cases"][0]
    # Stop immediately after the changed write. Later reads could expose
    # downstream symptoms of the same discrepancy.
    end = next(i for i, step in enumerate(first["steps"]) if step["id"] == "archive")
    first["steps"] = first["steps"][: end + 1]
    first["rules"] = [r for r in first["rules"] if r["step"] in {s["id"] for s in first["steps"]}]

    def read(role, path):
        return observe(validate_profile(profile), path, role, first, cancel=lambda: False)

    references = {side: read(side, root) for side in ("R1", "R2")}
    for label in ("lost", "owner", "missing"):
        input_tree = candidate
        if label == "lost":
            input_tree = workspace / "shorter"
            shutil.copytree(root, input_tree, symlinks=True)
            if tree_digest(input_tree) != TREE[os.name]:
                raise ValueError("Unreviewed trial source")
            mutate(input_tree, "lost")
        if label == "missing":
            profile["target"]["readers"] = []
            input_tree = root
        target = read("T", input_tree)
        if (
            label != "missing"
            and target["facts"].get("archive", {}).get("response", {}).get("status") != 204
        ):
            raise RuntimeError("Did not reach the archive response")
        result = evaluate(validated, {first["id"]: {**references, "T": target}}, only=first["id"])
        (workspace / (label + ".json")).write_text(json.dumps(result), encoding="utf-8")
        verdict = result["verdict"]
        verify_outcome(
            result, label, {"pass": 0, "regression": 1, "inconclusive": 2}[verdict], replay=True
        )
        print("Focused check", label, result["verdict"], flush=True)


def acquire(destination):
    from bisim.repo_intake import snapshot

    data = snapshot("https://github.com/sissbruecker/linkding", destination, ref=COMMIT, fetch=True)
    if data["revision"] != COMMIT or data["digest"] != TREE[os.name]:
        raise ValueError("Acquired tree differs from the reviewed input")
    print("Verified", data["revision"], data["digest"])


def verify_outcome(result, scenario, code, *, replay=False):
    """An expected test failure needs the intended observation on both sides."""
    expected = {
        "lost": (1, "regression"),
        "owner": (1, "regression"),
        "missing": (2, "inconclusive"),
        "clean": (0, "pass"),
    }
    if (code, result["verdict"]) != expected[scenario]:
        raise RuntimeError("Unexpected outcome")
    statuses = [row for row in result["checks"] if row["rule"] == "archive.status"]
    required = {"R1": 204, "R2": 204}
    if scenario != "missing":
        required["T"] = 204
    if len(statuses) != (1 if replay else 3) or not all(row["raw"] == required for row in statuses):
        raise RuntimeError("Unexpected archive execution or response")
    if scenario == "missing":
        gaps = result["coverage"]["gaps"]
        if not any(g["reason"] == "missing_initial_read" for g in gaps) or any(
            gap.get("side") in ("R1", "R2") for gap in gaps
        ):
            raise RuntimeError("Missing target reader control failed")
    if scenario in ("lost", "owner"):
        first = result["first_difference"]
        expected_location = "/bookmarks/0/4" if scenario == "lost" else "/bookmarks/1/4"
        if (first["step"], first["at"], first["location"]) != (
            "archive",
            "commit",
            expected_location,
        ):
            raise RuntimeError("Expected an archive discrepancy on the designated owner")


def run(root, workspace, scenario, browser):
    from bisim.repo_intake import tree_digest
    from bisim.repo_service import execute

    root = root.resolve()
    workspace = workspace.resolve()
    if workspace.is_relative_to(root) or root.is_relative_to(workspace):
        raise ValueError("Keep the trial separate from the input")
    if hashlib.sha256((root / "uv.lock").read_bytes()).hexdigest() != LOCK:
        raise ValueError("Unexpected dependency lock")
    original = tree_digest(root)
    if original != TREE[os.name]:
        raise ValueError("Unexpected source tree")
    workspace.mkdir(mode=0o700, parents=True, exist_ok=False)
    candidate = workspace / "candidate"
    shutil.copytree(root, candidate, symlinks=True)
    if tree_digest(candidate) != original:
        raise ValueError("Candidate differs from the pinned source")
    if scenario in ("lost", "owner", "focused"):
        mutate(candidate, "owner" if scenario == "focused" else scenario)
    profile = {
        "schema": "runner-profile/v1",
        "release": os.environ["BISIM_REPO_RELEASE"],
        "source": source(os.environ["BISIM_STATE_IMAGE"]),
        "target": source(os.environ["BISIM_STATE_IMAGE"]),
    }
    if scenario == "missing":
        profile["target"]["readers"] = []
    doc = scope(browser)
    started = time.monotonic()
    if scenario == "focused":
        focused(root, candidate, workspace, profile, doc)
        if tree_digest(root) != original:
            raise RuntimeError("Original changed")
        return 0

    def call(action, **kwargs):
        result, code = execute({"action": action, **kwargs})
        (workspace / (action + ".json")).write_text(json.dumps(result), encoding="utf-8")
        print(
            action,
            round(time.monotonic() - started),
            code,
            result.get("reason"),
            result.get("verdict"),
            flush=True,
        )
        return result, code

    opened, _ = call(
        "open", mode="compare", source=str(root), target=str(candidate), fetch=False, data="retain"
    )
    if opened["pins"] != {"source": original, "target": tree_digest(candidate)}:
        raise RuntimeError("Snapshot materialization changed")
    key = opened["id"]
    call("profile", id=key, document=profile)
    if scenario == "missing":
        from bisim.repo_store import Denied

        try:
            call("plan", id=key, document=doc)
        except Denied as exc:
            if str(exc) == "missing_effect_reader":
                print("Missing reader blocked before invocation")
                return 2
            raise
        raise RuntimeError("Missing reader allowed planning")
    call("plan", id=key, document=doc)
    _, code = call("doctor", id=key)
    if code:
        return code
    baseline, code = call("capture", id=key, confirm=True)
    if code:
        return code
    call("approve", id=key, digest=baseline["digest"], confirm=True)
    run, code = call("run", id=key, confirm=True)
    verify_outcome(run, scenario, code)
    if code == 1:
        first = run["first_difference"]
        again, rc = call("replay", id=run["id"], case=first["case"], confirm=True)
        verify_outcome(again, scenario, rc, replay=True)
        if again["id"] == run["id"] or not set(first["receipts"]).isdisjoint(
            again["first_difference"]["receipts"]
        ):
            raise RuntimeError("Reused a trial generation")
    if tree_digest(root) != original:
        raise RuntimeError("Original changed")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("workspace", type=Path, nargs="?")
    p.add_argument(
        "--scenario", choices=["clean", "lost", "owner", "missing", "focused"], default="clean"
    )
    p.add_argument("--api-only", action="store_true")
    p.add_argument("--fetch", action="store_true", help="Only fetch and verify the public source")
    args = p.parse_args()
    if args.fetch:
        if args.workspace:
            p.error("Specify only a new source directory when fetching")
        acquire(args.source)
        sys.exit(0)
    if not args.workspace:
        p.error("Specify a fresh private workspace")
    sys.exit(run(args.source, args.workspace, args.scenario, not args.api_only))
