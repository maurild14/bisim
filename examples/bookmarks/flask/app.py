"""Synthetic bookmark manager (candidate implementation): Flask, Jinja and sqlite3.

Set BISIM_PILOT_FAULT=J01..J10 to seed one defect for the pilot mutation controls.
Set BISIM_DATA_FAULT to seed one data defect for the four-way data controls: wrong_owner_delete,
seed_bad_value, duplicate_insert, local_timestamp or schema_no_default.
"""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, abort, jsonify, make_response, redirect, render_template, request

PAGE_SIZE = 3
FAULT = os.environ.get("BISIM_PILOT_FAULT", "")
DATA_FAULT = os.environ.get("BISIM_DATA_FAULT", "")

SCHEMA = """
CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE,
  display_name TEXT NOT NULL, password_sha256 TEXT NOT NULL);
CREATE TABLE bookmarks(id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL
  REFERENCES users(id), title TEXT NOT NULL, url TEXT NOT NULL,
  archived INTEGER NOT NULL{archived_default}, created_at TEXT NOT NULL);
CREATE TABLE tags(id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL,
  name TEXT NOT NULL, UNIQUE(owner_id, name));
CREATE TABLE bookmark_tags(bookmark_id INTEGER NOT NULL, tag_id INTEGER NOT NULL,
  PRIMARY KEY(bookmark_id, tag_id));
CREATE TABLE sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL);
CREATE TABLE idempotency(owner_id INTEGER NOT NULL, key TEXT NOT NULL,
  bookmark_id INTEGER NOT NULL, PRIMARY KEY(owner_id, key));
""".replace("{archived_default}", "" if DATA_FAULT == "schema_no_default" else " DEFAULT 0")

MESSAGES = {
    "unauthenticated": "Sign in required",
    "invalid_credentials": "Invalid credentials",
    "forbidden": "Forbidden",
    "not_found": "Not found",
    "invalid": "Invalid input",
    "already_archived": "Already archived",
    "not_archived": "Not archived",
    "bad_request": "Bad request",
}
STATUS = {"unauthenticated": 401, "forbidden": 403, "not_found": 404, "invalid": 422}

lock = threading.RLock()
db = None


def tx(work, commit=True):
    with lock:
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        try:
            result = work()
        except Exception:
            db.execute("ROLLBACK")
            raise
        if commit:
            db.execute("COMMIT")
        return result


def one(sql, *params):
    return db.execute(sql, params).fetchone()


def many(sql, *params):
    return db.execute(sql, params).fetchall()


def set_tags(bookmark_id, owner_id, names):
    db.execute("DELETE FROM bookmark_tags WHERE bookmark_id = ?", (bookmark_id,))
    for name in names:
        db.execute("INSERT OR IGNORE INTO tags(owner_id, name) VALUES (?, ?)", (owner_id, name))
        tag = one("SELECT id FROM tags WHERE owner_id = ? AND name = ?", owner_id, name)
        db.execute(
            "INSERT INTO bookmark_tags(bookmark_id, tag_id) VALUES (?, ?)", (bookmark_id, tag[0])
        )


def open_database(path, seed_path):
    global db
    fresh = not Path(path).exists()
    db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout = 5000")
    if not fresh:
        return
    seed = json.loads(Path(seed_path).read_text(encoding="utf-8"))
    db.executescript(SCHEMA)

    def load():
        owners = {}
        for user in seed["users"]:
            owners[user["username"]] = user["id"]
            db.execute(
                "INSERT INTO users(id, username, display_name, password_sha256) VALUES (?, ?, ?, ?)",
                (user["id"], user["username"], user["display_name"], user["password_sha256"]),
            )
        for row in seed["bookmarks"]:
            db.execute(
                "INSERT INTO bookmarks(id, owner_id, title, url, archived, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    row["id"],
                    owners[row["owner"]],
                    row["title"],
                    row["url"][:24] if DATA_FAULT == "seed_bad_value" else row["url"],
                    1 if row["archived"] else 0,
                    row["created_at"],
                ),
            )
            set_tags(row["id"], owners[row["owner"]], row["tags"])
        for gone in seed["deleted_ids"]:
            db.execute(
                "INSERT INTO bookmarks(id, owner_id, title, url, created_at)"
                " VALUES (?, 3, 'gone', 'https://example.test/gone', '2024-01-01T00:00:00Z')",
                (gone,),
            )
            db.execute("DELETE FROM bookmarks WHERE id = ?", (gone,))

    tx(load)


def bookmark_tags(bookmark_id):
    rows = many(
        "SELECT t.name FROM tags t JOIN bookmark_tags bt ON bt.tag_id = t.id"
        " WHERE bt.bookmark_id = ? ORDER BY t.name",
        bookmark_id,
    )
    return [row["name"] for row in rows]


def bookmark_json(row):
    return {
        "id": row["id"],
        "title": row["title"],
        "url": row["url"],
        "archived": row["archived"] == 1,
        "tags": bookmark_tags(row["id"]),
        "created_at": row["created_at"],
    }


def clean_tags(value):
    names = value if isinstance(value, list) else str(value or "").split(",")
    out = []
    for item in names:
        name = item.strip() if isinstance(item, str) else ""
        if name and name not in out:
            out.append(name)
    return out


def validate(title, url):
    t = title.strip() if isinstance(title, str) else ""
    u = url.strip() if isinstance(url, str) else ""
    if not t or len(t) > 200 or not re.fullmatch(r"https?://\S+", u):
        return None
    return {"title": t, "url": u}


def page_number(value):
    return int(value) if isinstance(value, str) and re.fullmatch(r"\d+", value) else 1


def list_bookmarks(user, args):
    archived = 1 if args.get("archived") == "1" else 0
    tag = args.get("tag") or ""
    where = "b.owner_id = ? AND b.archived = ?"
    params = [user["id"], archived]
    if tag:
        where += (
            " AND EXISTS (SELECT 1 FROM bookmark_tags bt JOIN tags t ON t.id = bt.tag_id"
            " WHERE bt.bookmark_id = b.id AND t.name = ?)"
        )
        params.append(tag)
    total = one(f"SELECT COUNT(*) AS n FROM bookmarks b WHERE {where}", *params)["n"]
    pages = max(1, -(-total // PAGE_SIZE))
    requested = 1 if FAULT == "J06" else page_number(args.get("page"))
    current = min(max(requested, 1), pages)
    rows = many(
        f"SELECT b.* FROM bookmarks b WHERE {where} ORDER BY b.id DESC LIMIT ? OFFSET ?",
        *params,
        PAGE_SIZE,
        (current - 1) * PAGE_SIZE,
    )
    return {
        "items": [bookmark_json(row) for row in rows],
        "page": current,
        "pages": pages,
        "total": total,
        "tag": tag,
        "archived": archived,
    }


def tag_counts(user):
    owner = "" if FAULT == "J02" else "t.owner_id = ? AND "
    params = [] if FAULT == "J02" else [user["id"]]
    rows = many(
        "SELECT t.name AS name, COUNT(*) AS count FROM tags t"
        " JOIN bookmark_tags bt ON bt.tag_id = t.id JOIN bookmarks b ON b.id = bt.bookmark_id"
        f" WHERE {owner}b.archived = 0 GROUP BY t.id ORDER BY t.name, t.id",
        *params,
    )
    return [{"name": row["name"], "count": row["count"]} for row in rows]


def public_user(user):
    return {"id": user["id"], "username": user["username"], "display_name": user["display_name"]}


def current_user():
    token = request.cookies.get("sid", "")
    if not token:
        return None
    return one(
        "SELECT u.id, u.username, u.display_name FROM sessions s JOIN users u ON u.id = s.user_id"
        " WHERE s.token = ?",
        token,
    )


def start_session(response, user):
    token = uuid.uuid4().hex
    tx(
        lambda: db.execute(
            "INSERT INTO sessions(token, user_id) VALUES (?, ?)", (token, user["id"])
        )
    )
    response.headers["Set-Cookie"] = f"sid={token}; Path=/; HttpOnly; SameSite=Lax"


def end_session(response):
    token = request.cookies.get("sid", "")
    if token and FAULT != "J01":
        tx(lambda: db.execute("DELETE FROM sessions WHERE token = ?", (token,)))
    response.headers["Set-Cookie"] = "sid=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"


def check_login(username, password):
    user = one("SELECT * FROM users WHERE username = ?", str(username or ""))
    digest = hashlib.sha256(f"bisim-pilot:{password or ''}".encode()).hexdigest()
    return user if user and user["password_sha256"] == digest else None


def insert_bookmark(user, fields, tags, key):
    if FAULT == "J04":
        key = ""

    def work():
        if key:
            known = one(
                "SELECT bookmark_id FROM idempotency WHERE owner_id = ? AND key = ?",
                user["id"],
                key,
            )
            if known:
                return True, one("SELECT * FROM bookmarks WHERE id = ?", known[0])
        created = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if DATA_FAULT == "local_timestamp":
            created = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S%z")
        if FAULT == "J10":
            new_id = one("SELECT MAX(id) + 1 FROM bookmarks")[0]
            db.execute(
                "INSERT INTO bookmarks(id, owner_id, title, url, created_at) VALUES (?, ?, ?, ?, ?)",
                (new_id, user["id"], fields["title"], fields["url"], created),
            )
        else:
            new_id = db.execute(
                "INSERT INTO bookmarks(owner_id, title, url, created_at) VALUES (?, ?, ?, ?)",
                (user["id"], fields["title"], fields["url"], created),
            ).lastrowid
            if DATA_FAULT == "duplicate_insert":
                copy = db.execute(
                    "INSERT INTO bookmarks(owner_id, title, url, created_at) VALUES (?, ?, ?, ?)",
                    (user["id"], fields["title"], fields["url"], created),
                ).lastrowid
                set_tags(copy, user["id"], tags)
        set_tags(new_id, user["id"], tags)
        if key:
            db.execute(
                "INSERT INTO idempotency(owner_id, key, bookmark_id) VALUES (?, ?, ?)",
                (user["id"], key, new_id),
            )
        return False, one("SELECT * FROM bookmarks WHERE id = ?", new_id)

    # J03 leaves the insert in an open transaction: visible to this process, never committed.
    return tx(work, commit=FAULT != "J03")


def remove_bookmark(bookmark_id):
    db.execute("DELETE FROM bookmark_tags WHERE bookmark_id = ?", (bookmark_id,))
    db.execute("DELETE FROM idempotency WHERE bookmark_id = ?", (bookmark_id,))
    db.execute("DELETE FROM bookmarks WHERE id = ?", (bookmark_id,))


def owned(user, id_param):
    row = one("SELECT * FROM bookmarks WHERE id = ?", int(id_param)) if id_param.isdigit() else None
    if row is None:
        return None, "not_found"
    if row["owner_id"] != user["id"]:
        return row, "forbidden"
    return row, None


def update_bookmark(row, fields, tags):
    def work():
        db.execute(
            "UPDATE bookmarks SET title = ?, url = ? WHERE id = ?",
            (fields["title"], fields["url"], row["id"]),
        )
        set_tags(row["id"], row["owner_id"], tags)
        return one("SELECT * FROM bookmarks WHERE id = ?", row["id"])

    # J05 leaves the edit in an open transaction: visible to this process, lost on restart.
    return tx(work, commit=FAULT != "J05")


def api_fail(status, code):
    return jsonify({"error": code}), status


def html_fail(user, status, code):
    page = render_template("error.html", user=user, code=code, message=MESSAGES[code])
    return make_response(page, status)


app = Flask(__name__)
app.json.ensure_ascii = False
app.json.sort_keys = False


@app.errorhandler(400)
@app.errorhandler(413)
def bad_request(error):
    return api_fail(error.code, "bad_request")


@app.errorhandler(404)
def not_found(error):
    if request.path.startswith("/api/"):
        return api_fail(404, "not_found")
    return html_fail(current_user(), 404, "not_found")


@app.errorhandler(405)
def method_not_allowed(error):
    return api_fail(405, "bad_request")


def body():
    raw = request.get_data()
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        abort(400)
    return data if isinstance(data, dict) else {}


# ---- JSON API -------------------------------------------------------------------------


@app.post("/api/login")
def api_login():
    data = body()
    user = check_login(data.get("username"), data.get("password"))
    if not user:
        return api_fail(401, "invalid_credentials")
    response = jsonify({"user": public_user(user)})
    start_session(response, user)
    return response


@app.post("/api/logout")
def api_logout():
    response = make_response("", 204)
    end_session(response)
    return response


@app.get("/api/me")
def api_me():
    user = current_user()
    if not user:
        return api_fail(401, "unauthenticated")
    return jsonify({"user": public_user(user)})


@app.get("/api/tags")
def api_tags():
    user = current_user()
    if not user:
        return api_fail(401, "unauthenticated")
    return jsonify({"tags": tag_counts(user)})


@app.get("/api/bookmarks")
def api_list():
    user = current_user()
    if not user:
        return api_fail(401, "unauthenticated")
    data = list_bookmarks(user, request.args)
    return jsonify({key: data[key] for key in ("items", "page", "pages", "total")})


@app.post("/api/bookmarks")
def api_create():
    user = current_user()
    if not user:
        return api_fail(401, "unauthenticated")
    data = body()
    fields = validate(data.get("title"), data.get("url"))
    if not fields:
        return api_fail(422, "invalid")
    key = request.headers.get("Idempotency-Key", "")[:128]
    replay, row = insert_bookmark(user, fields, clean_tags(data.get("tags")), key)
    if row is None:
        return api_fail(409, "invalid")
    return jsonify({"bookmark": bookmark_json(row)}), 200 if replay else 201


@app.get("/api/bookmarks/<id_param>")
def api_get(id_param):
    user = current_user()
    if not user:
        return api_fail(401, "unauthenticated")
    row, failure = owned(user, id_param)
    if failure:
        return api_fail(STATUS[failure], failure)
    return jsonify({"bookmark": bookmark_json(row)})


@app.put("/api/bookmarks/<id_param>")
def api_update(id_param):
    user = current_user()
    if not user:
        return api_fail(401, "unauthenticated")
    row, failure = owned(user, id_param)
    data = body()
    if failure == "forbidden" and FAULT == "J08":
        fields = validate(data.get("title"), data.get("url"))
        if fields:
            update_bookmark(row, fields, clean_tags(data.get("tags")))
    if failure:
        return api_fail(STATUS[failure], failure)
    fields = validate(data.get("title"), data.get("url"))
    if not fields:
        return api_fail(422, "invalid")
    updated = update_bookmark(row, fields, clean_tags(data.get("tags")))
    return jsonify({"bookmark": bookmark_json(updated)})


def transition(row, target):
    """Move a bookmark to the archived (1) or active (0) state. Returns a failure code."""
    if FAULT == "J07":
        target = 1 - target
    if row["archived"] == target:
        return "already_archived" if target else "not_archived"
    tx(lambda: db.execute("UPDATE bookmarks SET archived = ? WHERE id = ?", (target, row["id"])))
    return None


def api_transition(id_param, target):
    user = current_user()
    if not user:
        return api_fail(401, "unauthenticated")
    row, failure = owned(user, id_param)
    if failure:
        return api_fail(STATUS[failure], failure)
    failure = transition(row, target)
    if failure:
        return api_fail(409, failure)
    return jsonify(
        {"bookmark": bookmark_json(one("SELECT * FROM bookmarks WHERE id = ?", row["id"]))}
    )


@app.post("/api/bookmarks/<id_param>/archive")
def api_archive(id_param):
    return api_transition(id_param, 1)


@app.post("/api/bookmarks/<id_param>/restore")
def api_restore(id_param):
    return api_transition(id_param, 0)


def delete_for(user, id_param):
    row, failure = owned(user, id_param)
    wrong_owner = FAULT == "J09" or DATA_FAULT == "wrong_owner_delete"
    if row is not None and (failure is None or wrong_owner):
        tx(lambda: remove_bookmark(row["id"]))


@app.delete("/api/bookmarks/<id_param>")
def api_delete(id_param):
    user = current_user()
    if not user:
        return api_fail(401, "unauthenticated")
    delete_for(user, id_param)
    return make_response("", 204)


# ---- HTML -----------------------------------------------------------------------------


def guarded(handler):
    def wrapper(*args, **kwargs):
        user = current_user()
        if not user:
            return redirect("/login", code=303)
        return handler(user, *args, **kwargs)

    wrapper.__name__ = handler.__name__
    return wrapper


@app.get("/login")
def login_page():
    return render_template("login.html", user=None, message="")


@app.post("/login")
def login_submit():
    user = check_login(request.form.get("username"), request.form.get("password"))
    if not user:
        page = render_template("login.html", user=None, message=MESSAGES["invalid_credentials"])
        return make_response(page, 401)
    response = redirect("/", code=303)
    start_session(response, user)
    return response


@app.post("/logout")
def logout_submit():
    response = redirect("/login", code=303)
    end_session(response)
    return response


@app.get("/")
@guarded
def index(user):
    return render_template(
        "list.html", user=user, data=list_bookmarks(user, request.args), cloud=tag_counts(user)
    )


@app.get("/new")
@guarded
def new_page(user):
    values = {"title": "", "url": "", "tags": ""}
    return render_template(
        "form.html", user=user, action="/bookmarks", values=values, token=uuid.uuid4()
    )


@app.post("/bookmarks")
@guarded
def create_submit(user):
    fields = validate(request.form.get("title"), request.form.get("url"))
    if not fields:
        return html_fail(user, 422, "invalid")
    token = request.form.get("token", "")[:128]
    insert_bookmark(
        user, fields, clean_tags(request.form.get("tags")), f"form:{token}" if token else ""
    )
    return redirect("/", code=303)


@app.get("/bookmarks/<id_param>/edit")
@guarded
def edit_page(user, id_param):
    row, failure = owned(user, id_param)
    if failure:
        return html_fail(user, STATUS[failure], failure)
    values = {"title": row["title"], "url": row["url"], "tags": ", ".join(bookmark_tags(row["id"]))}
    return render_template(
        "form.html", user=user, action=f"/bookmarks/{row['id']}", values=values, token=""
    )


@app.post("/bookmarks/<id_param>")
@guarded
def edit_submit(user, id_param):
    row, failure = owned(user, id_param)
    fields = validate(request.form.get("title"), request.form.get("url"))
    if failure == "forbidden" and FAULT == "J08" and fields:
        update_bookmark(row, fields, clean_tags(request.form.get("tags")))
    if failure:
        return html_fail(user, STATUS[failure], failure)
    if not fields:
        return html_fail(user, 422, "invalid")
    update_bookmark(row, fields, clean_tags(request.form.get("tags")))
    return redirect("/", code=303)


def html_transition(user, id_param, target):
    row, failure = owned(user, id_param)
    if failure:
        return html_fail(user, STATUS[failure], failure)
    failure = transition(row, target)
    if failure:
        return html_fail(user, 409, failure)
    return redirect("/", code=303)


@app.post("/bookmarks/<id_param>/archive")
@guarded
def html_archive(user, id_param):
    return html_transition(user, id_param, 1)


@app.post("/bookmarks/<id_param>/restore")
@guarded
def html_restore(user, id_param):
    return html_transition(user, id_param, 0)


@app.post("/bookmarks/<id_param>/delete")
@guarded
def html_delete(user, id_param):
    delete_for(user, id_param)
    return redirect("/", code=303)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--db", required=True)
    parser.add_argument("--seed", required=True)
    args = parser.parse_args()
    open_database(args.db, args.seed)
    print("ready", flush=True)
    app.run(host="127.0.0.1", port=args.port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
