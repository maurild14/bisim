"""Agent-proposed application contract: how to start it, synthetic data and journeys to check.

An agent reads an unfamiliar application and writes one JSON proposal. The controller
validates its shape here, tries it on the original twice (`app_reference`, `auto_app`) and
freezes only what proved stable. Every problem returns to the agent as public feedback.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from .inventory import _unique
from .repo_intake import safe_path
from .repo_store import Denied

LIMITS = {"journeys": 16, "steps": 12, "rows": 200, "bytes": 131072, "minimum": 3}
OPS = ("goto", "form", "click", "reload", "request", "restart")
READS = ["path", "outline"]
DDL = re.compile(r"\s*CREATE\s+(TABLE|UNIQUE\s+INDEX|INDEX|TRIGGER|VIEW)\b", re.IGNORECASE)
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")

PROPOSAL = """# Propose how to run and check this application

You decide how this application is started, which synthetic data it needs and which user
journeys prove that a rewrite behaves the same. Read all of reference/source first, and
reference/inputs/schema.sql when present (the original table definitions, without rows).

Write work/findings/contract.json:

{
 "start": {"entry": "server.js", "port_env": "PORT", "port": 3000, "db": "data/app.db", "env": {}},
 "seed": {"TableName": [{"column": "value"}]},
 "journeys": [{"title": "Create a record", "steps": [
   {"op": "goto", "path": "/items?page=1"},
   {"op": "form", "path": "/items", "fills": {"input[name=title]": "Example"}, "submit": "form[action='/items'] button"},
   {"op": "click", "selector": "a[href='/items/1']"},
   {"op": "request", "method": "POST", "path": "/items", "form": {"title": "Example"}},
   {"op": "reload"}, {"op": "restart"}]}]
}

- start: entry is the file `node` runs, without watchers. port is where it listens when
  port_env is set to that value (or always, with "port_env": null). db is the SQLite file the
  application opens, relative to its root. env holds extra non-secret variables.
- seed: the only rows in the database. Tables and columns must exist. Give explicit ids.
  Invent every value. Email values must use the example.test domain. Cover boundaries: enough
  rows for a second page, empty matches, null values and any limit a constraint or trigger sets.
- journeys: 3 to 16, each starting from the seed in a new browser with at most 12 steps.
  "goto" opens a page; "form" opens path, fills fields by CSS selector and clicks submit;
  "click" acts on the current page; "request" sends "form" or "json" without following
  redirects; "restart" restarts the server. A step may set "actor" for a separate browser.
- Reach every route at least once. Include writes, invalid input, missing records, an unknown
  page and durability after a restart. Where the original crashes and prints internal details,
  use "request": it checks the status, headers and stored rows, not the page. Avoid pages that show the current time or random values.

The controller runs each journey twice on the original and keeps only those that behave the
same both times. It compares page text, links, forms, status codes, redirects and every table
row after each step. If evidence/public/result.json exists, it lists what your previous
proposal got wrong and includes that proposal: correct it and write the complete file again.
"""

CONTRACT = (
    "Flask 3.1 application in work/project that replaces the original in reference/source. "
    "Start command: `python app.py --port PORT --db DB_PATH --seed SEED_JSON`. The seed file "
    "(reference/inputs/seed.json) maps each table to its rows; `{}` means no rows. On every "
    "start create any missing table, index and trigger exactly as in "
    "reference/inputs/schema.sql; load the seed only when this start created the tables. Never "
    "add tables or columns, never change journal_mode and never delete existing rows at "
    "startup: an independent reader compares every table, and the next automatic id of each "
    "AUTOINCREMENT table, after each step. An imported database "
    "may already have tables. The frozen public checks are in reference/inputs/journeys.json: "
    "each runs in a real browser on both applications and compares the final path, page title, "
    "every visible text fragment in order, links, forms with their fields and values, status "
    "codes, redirects and stored rows. Keep the original's behavior even where it looks wrong, "
    "including missing values, empty results and error pages; the original runs with "
    "NODE_ENV=production. Use Jinja templates under templates/ and static files under static/. "
    "Keep tests under tests/ runnable with `python -m unittest discover -s tests -t .` without "
    "network access. Only these files are accepted, and anything else refuses the whole "
    "submission: *.py, requirements.txt, templates/*.html, static/ styles and images, tests/, "
    "schema.sql, migrations/*.sql and Markdown notes. Do not add pyproject.toml, setup files, "
    "lockfiles or configuration. Never hard-code secrets: read a session key from the "
    "APP_SECRET environment variable and fall back to secrets.token_hex(32) when it is unset. "
    "Use only example.test addresses in tests."
)


# ---- Schema ------------------------------------------------------------------------------


def extract_schema(path) -> list[str]:
    """Table definitions of an untrusted SQLite file. Never its rows."""
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    try:
        rows = db.execute(
            "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'"
            " ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 WHEN 'view' THEN 2"
            " ELSE 3 END, rowid"
        ).fetchall()
    except sqlite3.Error as error:
        raise Denied("schema_unreadable") from error
    finally:
        db.close()
    statements = [row[0].strip() for row in rows]
    if len(statements) > 256 or not all(DDL.match(s) for s in statements):
        raise Denied("unsupported_schema")
    return statements


def schema_text(statements) -> str:
    return "".join(s.rstrip("; \n") + ";\n\n" for s in statements)


def baseline(statements, seed, out) -> list[str]:
    """Create the shared starting database. Returns public problems with the seed."""
    out = Path(out)
    out.unlink(missing_ok=True)
    db = sqlite3.connect(out, isolation_level=None)
    problems = []
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        late = [s for s in statements if re.match(r"\s*CREATE\s+(TRIGGER|VIEW)", s, re.IGNORECASE)]
        for statement in statements:
            if statement not in late:
                db.execute(statement)
        for table, rows in seed.items():
            # A name matches as SQLite resolves it, but both sides must load the same key.
            known = [r[1] for r in db.execute(f'PRAGMA table_info("{table}")')]
            if not known:
                problems.append(f"seed: no table named {table}")
                continue
            for index, row in enumerate(rows):
                unknown = sorted(set(row) - set(known))
                if unknown:
                    problems.append(f"seed: {table}[{index}] has unknown columns {unknown}")
                    continue
                names = ", ".join(f'"{n}"' for n in row)
                try:
                    db.execute(
                        f'INSERT INTO "{table}" ({names}) VALUES ({", ".join("?" * len(row))})',
                        list(row.values()),
                    )
                except sqlite3.Error as error:
                    problems.append(f"seed: {table}[{index}]: {error}"[:200])
        for row in db.execute("PRAGMA foreign_key_check").fetchall()[:5]:
            problems.append(f"seed: {row[0]} row {row[1]} references a missing {row[2]} row")
        for statement in late:
            db.execute(statement)
    finally:
        db.close()
    return problems


# ---- Proposal ----------------------------------------------------------------------------


def read(folder: Path):
    """The raw proposal an agent wrote, as bounded JSON."""
    file = folder / "contract.json"
    if not file.is_file():
        raise Denied("contract_missing")
    if file.stat().st_size > LIMITS["bytes"]:
        raise Denied("contract_too_large")
    try:
        value = json.loads(file.read_bytes(), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise Denied("contract_not_json") from None
    if type(value) is not dict:
        raise Denied("contract_not_json")
    return value


def _text(value, limit=400, empty=False):
    return type(value) is str and len(value) <= limit and "\0" not in value and (empty or value)


def _route(value):
    return bool(_text(value) and value.startswith("/") and not value.startswith("//"))


def _scalars(value, limit=40):
    return (
        type(value) is dict
        and len(value) <= limit
        and all(
            _text(k, 200)
            and (v is None or type(v) in (int, float, bool) or _text(v, 2000, empty=True))
            for k, v in value.items()
        )
    )


def _start(value, problems):
    if type(value) is not dict:
        problems.append("start: required object")
        return None
    out = {"port_env": value.get("port_env"), "port": value.get("port", 3000)}
    for key in ("entry", "db"):
        try:
            out[key] = safe_path(str(value.get(key, "")).removeprefix("./"))
        except ValueError:
            problems.append(f"start.{key}: give a relative path inside the application")
    env = value.get("env", {})
    names = [out["port_env"]] if out["port_env"] is not None else []
    if (
        type(env) is not dict
        or len(env) > 8
        or not all(_text(v, 200, empty=True) for v in env.values())
        or not all(
            type(n) is str and re.fullmatch(r"[A-Z][A-Z0-9_]{0,40}", n) for n in [*names, *env]
        )
    ):
        problems.append("start.env: up to 8 upper-case names with text values")
    out["env"] = env
    if type(out["port"]) is not int or not 1024 <= out["port"] <= 65535:
        problems.append("start.port: 1024 to 65535")
    return out


def _step(step, where, problems):
    """One proposed step as a harness step without ids, or None."""
    if type(step) is not dict or step.get("op") not in OPS:
        problems.append(f"{where}: op must be one of {', '.join(OPS)}")
        return None
    op = step["op"]
    actor = step.get("actor", "visitor")
    if type(actor) is not str or not re.fullmatch(r"[a-z][a-z0-9]{0,15}", actor):
        problems.append(f"{where}: actor must be a short lower-case name")
        return None
    out = {"op": op, "actor": actor}
    wrong = None
    if op in ("goto", "form", "request"):
        out["path"] = step.get("path")
        wrong = None if _route(out["path"]) else "path must start with /"
    if op in ("goto", "form", "click", "reload"):
        out["reads"] = list(READS)
    if op == "form":
        out.update(fills=step.get("fills", {}), submit=step.get("submit"))
        if not _scalars(out["fills"]) or not all(type(v) is str for v in out["fills"].values()):
            wrong = "fills maps CSS selectors to text"
        elif not _text(out["submit"]):
            wrong = "submit must be a CSS selector"
    elif op == "click":
        out["selector"] = step.get("selector")
        wrong = None if _text(out["selector"]) else "selector must be a CSS selector"
    elif op == "request":
        out.update(op="api", method=step.get("method", "GET"))
        if out["method"] not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
            wrong = "unsupported method"
        for key in ("form", "json"):
            if key in step:
                out[key] = step[key]
                if key == "form" and not _scalars(step[key]):
                    wrong = "form maps field names to values"
        if "form" in out and "json" in out:
            wrong = "send either form or json"
    # ${name} is the harness's own variable syntax and never reaches an application.
    if "${" in json.dumps(step):
        wrong = "the text ${ is reserved"
    if wrong:
        problems.append(f"{where}: {wrong}")
        return None
    return out


def validate(value) -> tuple[dict, list[str]]:
    """Normalized contract and public problems. Journey ids and rules are the controller's."""
    problems: list[str] = []
    start = _start(value.get("start"), problems)
    seed = value.get("seed", {})
    if (
        type(seed) is not dict
        or not all(type(k) is str and IDENTIFIER.fullmatch(k) for k in seed)
        or not all(
            type(rows) is list
            and all(_scalars(r, 100) and r and all(map(IDENTIFIER.fullmatch, r)) for r in rows)
            for rows in seed.values()
        )
    ):
        problems.append("seed: map table names to lists of rows with plain values")
        seed = {}
    elif sum(map(len, seed.values())) > LIMITS["rows"]:
        problems.append(f"seed: at most {LIMITS['rows']} rows")
    journeys = value.get("journeys")
    if type(journeys) is not list or not LIMITS["minimum"] <= len(journeys) <= LIMITS["journeys"]:
        problems.append("journeys: propose 3 to 16")
        journeys = []
    kept = []
    for number, journey in enumerate(journeys, 1):
        jid = f"J{number:02}"
        steps = journey.get("steps") if type(journey) is dict else None
        if type(steps) is not list or not 1 <= len(steps) <= LIMITS["steps"]:
            problems.append(f"{jid}: 1 to {LIMITS['steps']} steps")
            continue
        if not _text(journey.get("title"), 120):
            problems.append(f"{jid}: title required")
            continue
        found = [_step(s, f"{jid} step {i}", problems) for i, s in enumerate(steps, 1)]
        if None in found:
            continue
        rule = f"{jid}.R1"
        steps = [{"id": f"s{i}", "rule": rule, **s} for i, s in enumerate(found, 1)]
        for step in steps:
            if step["op"] == "restart":
                step["actor"] = "process"
        steps.append({"id": "reader", "actor": "reader", "op": "reader", "rule": rule})
        kept.append({"id": jid, "title": journey["title"], "rules": [rule], "steps": steps})
    return {"start": start, "seed": seed, "journeys": kept}, problems[:24]


def rules(journeys) -> dict:
    """The document FrozenRules hashes. Agents never choose normalizers or exceptions."""
    return {
        "version": 1,
        "normalizers": [],
        "difference_kinds": ["missing", "null", "shape", "precision", "value"],
        "journeys": journeys,
    }


def challenge(steps, token):
    """The same actions with fresh text the author never saw, or None when nothing varies."""
    used = " ".join(s.get("path", "") for s in steps)

    def fresh(value):
        if type(value) is str and re.fullmatch(r"[A-Za-z][A-Za-z ,.'-]{2,}", value):
            return value if value in used else f"{value} {token}"
        return value

    out, changed = [], False
    for step in steps:
        step = dict(step)
        for key in ("fills", "form", "json"):
            if type(step.get(key)) is dict:
                new = {k: fresh(v) for k, v in step[key].items()}
                changed |= new != step[key]
                step[key] = new
        out.append(step)
    return out if changed else None
