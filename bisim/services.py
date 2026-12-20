"""Qualify a separate frontend, API, queue and background worker (S03).

Journeys are derived from the client's own requests and the live schema. Committed state is
read from the store, outside the application. Crashes are real: a database trigger holds the
worker at one of its own writes and the container is killed there. Anything that cannot be
derived, reached or read is reported and blocks a pass.
"""

import base64
import io
import json
import re
import secrets
import string
import tempfile
import time
import uuid
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from .app_package import PackageError, canonical, check_contents
from .app_package import archive as zip_archive
from .repo_discover import HTTP
from .repo_intake import safe_path
from .repo_profile import GraphFault, Record
from .repo_store import Denied, digest, require
from .services_stack import CODE, docker, flags, read_tree, recipe, run, sha, sources, under

WINDOW = 3.0  # Seconds without change after the expected state, to catch late duplicates.
RECOVERY = 100.0  # Longest wait for a lease to expire and the work to converge again.
MAX_ACKS = 3
ROWS = 500
REQUIRED = (
    "create",
    "repeat",
    "duplicate",
    "crash_before_commit",
    "crash_after_commit",
    "api_restart",
    "worker_down",
    "frontend",
)
FORMAT = "bisim.service-bundle/1"


# --- The business operation ----------------------------------------------------------------

Route = Annotated[str, Field(pattern=r"^/[A-Za-z0-9._~/-]{0,255}$")]
Label = Annotated[str, Field(pattern=r"^[A-Za-z_][\w-]{0,63}$")]


class Value(Record):
    kind: Literal["token", "key", "email", "integer", "boolean", "file", "existing"]
    column: str = Field(default="", pattern=r"^([A-Za-z_]\w{0,62}\.[A-Za-z_]\w{0,62})?$")


class Work(Record):
    """How to create one unit of work. Derived, or proposed by an author and validated here."""

    method: Literal["POST", "PUT"] = "POST"
    path: Route
    encoding: Literal["json", "multipart"] = "json"
    fields: dict[Label, Value] = Field(min_length=1, max_length=32)
    reads: list[Route] = Field(default=[], max_length=16)
    queue: str = Field(default="", pattern=r"^([A-Za-z_]\w{0,62})?$")


def proposal(value):
    """Validate an untrusted proposal. It can describe requests, never commands or SQL."""
    try:
        work = Work.model_validate(value)
    except ValidationError:
        raise Denied("invalid_proposal") from None
    files = [f for f in work.fields.values() if f.kind == "file"]
    require(len(files) <= 1 and (not files or work.encoding == "multipart"), "invalid_proposal")
    require(all(f.column or f.kind != "existing" for f in work.fields.values()), "invalid_proposal")
    return work.export()


def _arguments(text, at):
    """The text between the parenthesis at `at` and its match, or nothing."""
    depth, quote = 0, ""
    for i in range(at, min(len(text), at + 4000)):
        char = text[i]
        if quote:
            quote = "" if char == quote and text[i - 1] != "\\" else quote
        elif char in "\"'`":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if not depth:
                return text[at + 1 : i]
    return ""


def _snake(name):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|-", "_", name).lower()


def _kind(name, source):
    plain = _snake(name)
    if "email" in plain:
        return "email"
    if re.search(r"(request|idempotency|client)_?(id|key)$", plain):
        return "key"
    if re.search(r"\b(?:Number|parseInt|parseFloat)\(", source):
        return "integer"
    return "token"


def derive(made, files):
    """Find the one request in the client that creates work. Ambiguity needs a proposal."""
    parts = {c["role"]: c for c in made["components"]}
    ui, api = (sources(under(files, parts[r]["root"])) for r in ("frontend", "api"))
    found, reads, streams = {}, set(), set()
    for text in ui.values():
        streams |= set(re.findall(r"(?:EventSource|WebSocket)\(\s*[\"'`](/[\w./-]+)", text))
        reads |= set(re.findall(r"[\"'`](/[\w.-]+/[\w./-]+)[\"'`]", text))
        for match in re.finditer(r"\b(fetch|axios\.post)\(", text):
            inner = _arguments(text, match.end() - 1)
            path = re.match(r"\s*([\"'`])(/[\w./-]*)\1", inner)
            posted = match[1] != "fetch" or re.search(r"method:\s*[\"']POST[\"']", inner)
            if not path or not posted:
                continue
            start = re.search(r"JSON\.stringify\(" if match[1] == "fetch" else ",", inner)
            fields, encoding = {}, "json"
            if start:
                body = re.search(r"\{([^{}]*)\}", inner[start.end() :])
                for item in body[1].split(",") if body else []:
                    name, _, value = item.partition(":")
                    if re.fullmatch(r"[A-Za-z_]\w*", name.strip()):
                        fields[name.strip()] = {"kind": _kind(name.strip(), value)}
            else:
                encoding = "multipart"
                picks_file = re.search(r"type=[\"'{]+file", text)
                for name, value in re.findall(r"\.append\(\s*[\"'](\w+)[\"']\s*,([^;\n]*)", text):
                    file = picks_file and "file" in value.lower()
                    fields[name] = {"kind": "file" if file else _kind(name, value)}
            if fields:
                found[path[2]] = {"path": path[2], "encoding": encoding, "fields": fields}
    require(found, "work_not_derivable")
    require(len(found) == 1, "ambiguous_work")
    ((path, work),) = found.items()
    prefix = "/" + path.split("/")[1] + "/"
    work["reads"] = sorted(r for r in reads - streams if r.startswith(prefix))[:16]
    work["queue"] = (made["queue"] or {}).get("table", "")
    routes = {m[2] for text in api.values() for m in HTTP.finditer(text) if m[1].lower() == "post"}
    known = any(r.strip("/") and path.endswith(r) for r in routes)
    return proposal(work), [] if known else ["route_not_corroborated"]


def refine(work, catalog):
    """Let the live schema settle value types: foreign keys need a row that already exists."""
    fields = {}
    for name, value in work["fields"].items():
        plain = _snake(name)
        for table in catalog.values():
            column = next((c for c in table["columns"] if c["name"] == plain), None)
            if not column or value["kind"] not in ("token", "integer"):
                continue
            if plain in table["refs"]:
                value = {"kind": "existing", "column": ".".join(table["refs"][plain])}
            elif _number(column["type"]):
                value = {"kind": "integer", "column": ""}
            elif column["type"] == "boolean":
                value = {"kind": "boolean", "column": ""}
        fields[name] = value
    return {**work, "fields": fields}


def values(work, rows, token):
    out = {}
    for name, value in work["fields"].items():
        kind = value["kind"]
        if kind == "existing":
            table, column = value["column"].split(".")
            known = sorted((r[column] for r in rows.get(table, []) if column in r), key=str)
            require(known, "no_existing_value")
            out[name] = known[0]
        else:
            out[name] = {
                "token": token,
                "key": str(uuid.uuid4()),
                "email": token + "@example.test",
                "integer": 1,
                "boolean": True,
                "file": f"{token} wrote this synthetic note. It has two short sentences.\n",
            }[kind]
    return out


# --- Independent reader ----------------------------------------------------------------------

CATALOG = """
SELECT coalesce(json_object_agg(c.relname, json_build_object(
  'schema', n.nspname,
  'columns', (SELECT json_agg(json_build_object('name', a.attname,
      'type', format_type(a.atttypid, NULL),
      'generated', a.attidentity <> '' OR coalesce(pg_get_expr(d.adbin, d.adrelid), '')
        ~ 'nextval|gen_random_uuid|uuid_generate') ORDER BY a.attnum)
    FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
    WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped),
  'key', (SELECT coalesce(json_agg(a.attname ORDER BY a.attnum), '[]') FROM pg_index i
    JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey)
    WHERE i.indrelid = c.oid AND i.indisprimary),
  'refs', (SELECT coalesce(json_object_agg(a.attname, json_build_array(f.relname, b.attname)),
      '{}') FROM pg_constraint k JOIN pg_class f ON f.oid = k.confrelid
    JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = k.conkey[1]
    JOIN pg_attribute b ON b.attrelid = k.confrelid AND b.attnum = k.confkey[1]
    WHERE k.conrelid = c.oid AND k.contype = 'f' AND cardinality(k.conkey) = 1)
)), '{}') FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p') AND n.nspname !~ '^(pg_|information_schema$|bisim_gate$)'
"""


def _number(kind):
    return bool(re.match(r"smallint|integer|bigint|numeric|real|double", kind))


def _ident(name):
    return '"' + name.replace('"', '""') + '"'


class Reader:
    """Every user table of every store, read with the store owner's own connection."""

    def __init__(self, stack, queue):
        self.stack, self.queue, self.home, self.catalog = stack, queue, {}, {}
        for store in stack.stores:
            for table, info in self._read(store, CATALOG).items():
                require(table not in self.catalog, "ambiguous_table")
                require(info["key"], "reader_identity_missing")
                self.catalog[table], self.home[table] = info, store
        require(queue and queue in self.catalog, "reader_missing")
        require(len(self.catalog) > 1, "reader_missing")

    def _read(self, store, sql):
        try:
            return json.loads(self.stack.sql(store, sql))
        except (GraphFault, ValueError):
            raise Denied("reader_missing") from None

    def snapshot(self):
        out = {}
        for store in self.stack.stores:
            names = [t for t in self.catalog if self.home[t] == store]
            parts = [
                f"SELECT '{t}' AS t, (SELECT coalesce(json_agg(r), '[]') FROM (SELECT * FROM "
                f"{_ident(self.catalog[t]['schema'])}.{_ident(t)} LIMIT {ROWS + 1}) r) AS r"
                for t in names
            ]
            if parts:
                union = " UNION ALL ".join(parts)
                out |= self._read(store, f"SELECT json_object_agg(t, r) FROM ({union}) x")
        require(all(len(rows) <= ROWS for rows in out.values()), "reader_limit")
        return out

    def business(self, snap):
        return digest({t: sorted(map(_key, rows)) for t, rows in snap.items() if t != self.queue})


def _key(value):
    return json.dumps(value, sort_keys=True)


def _words(value, tokens):
    """Replace run-specific text inside any JSON value."""
    if type(value) is dict:
        return {k: _words(v, tokens) for k, v in value.items()}
    if type(value) is list:
        return [_words(v, tokens) for v in value]
    if type(value) is str:
        for token in tokens:
            value = value.replace(token, "<token>").replace(token.encode().hex(), "<token>")
        return re.sub(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", "<uuid>", value)
    return value


def _no_numbers(value):
    """Attempts, identities and leases differ after a redelivery. Message meaning must not."""
    if type(value) is dict:
        return {k: _no_numbers(v) for k, v in value.items() if type(v) not in (int, float)}
    return [_no_numbers(v) for v in value] if type(value) is list else value


def delta(before, after, catalog, queue, tokens):
    """What changed, without generated identities or clocks. Relations between rows remain."""
    fresh, old_rows = {}, {}
    for table, info in catalog.items():

        def ident(row, key=info["key"]):
            return _key([row[k] for k in key])

        old_rows[table] = {ident(r): r for r in before.get(table, [])}
        now = {ident(r): r for r in after.get(table, [])}
        added = [now[k] for k in now if k not in old_rows[table]]
        added.sort(key=lambda r, key=info["key"]: [(str(type(r[k])), r[k]) for k in key])
        fresh[table] = (added, now)
    order = {
        t: {_key(r[catalog[t]["key"][0]]): i for i, r in enumerate(rows, 1)}
        for t, (rows, _) in fresh.items()
    }

    def plain(table, column, value):
        info, name, kind = catalog[table], column["name"], column["type"]
        if value is None:
            return None
        if re.match("timestamp|date|time|interval", kind):
            return "<time>"
        if name in info["refs"] or (_number(kind) and name.endswith("_id")):
            other = info["refs"].get(name, [name[:-3] + "s"])[0]
            at = order.get(other, {}).get(_key(value))
            return f"{other}#{at}" if at else value
        if name in info["key"] and column["generated"]:
            return "<id>"
        return _words(value, tokens)

    out = {}
    for table, info in catalog.items():
        added, now = fresh[table]
        columns = info["columns"]
        if table == queue:
            columns = [c for c in columns if not re.match("timestamp|date|time", c["type"])]
            columns = [c for c in columns if not _number(c["type"])]
        rows = [{c["name"]: plain(table, c, r[c["name"]]) for c in columns} for r in added]
        rows = [_no_numbers(r) for r in rows] if table == queue else rows
        changed = []
        for key, row in now.items():
            old = old_rows[table].get(key, row)
            edits = {}
            for column in columns:
                a, b = old[column["name"]], row[column["name"]]
                if a != b:
                    both = _number(column["type"]) and a is not None and b is not None
                    edits[column["name"]] = {"by": b - a} if both else plain(table, column, b)
            if edits:
                changed.append({"row": _words(json.loads(key), tokens), "set": edits})
        gone = len(old_rows[table].keys() - now.keys())
        if rows or changed or gone:
            rows.sort(key=_key)
            changed.sort(key=_key)
            out[table] = {"added": rows, "changed": changed, "removed": gone}
    return out


def varying(a, b):
    """Columns that depend on the submitted text. Two healthy runs must otherwise agree."""
    out = {}
    for table in a.keys() | b.keys():
        one, two = (x.get(table, {"added": []})["added"] for x in (a, b))
        require(len(one) == len(two), "unstable_baseline")
        for name in one[0] if one else ():
            if Counter(_key(r.get(name)) for r in one) != Counter(_key(r.get(name)) for r in two):
                out.setdefault(table, []).append(name)
    return out


def mask(change, varies):
    out = {}
    for table, part in change.items():
        names = varies.get(table, ())
        rows = [
            {k: "<varies>" if k in names and v is not None else v for k, v in r.items()}
            for r in part["added"]
        ]
        out[table] = {**part, "added": sorted(rows, key=_key)}
    return out


def scale(change, count):
    """The expected change for `count` independent units of the same work."""
    size = {t: len(part["added"]) for t, part in change.items()}

    def shift(value, i):
        match = re.fullmatch(r"(\w+)#(\d+)", value) if type(value) is str else None
        if match and match[1] in size:
            return f"{match[1]}#{int(match[2]) + i * size[match[1]]}"
        return value

    out = {}
    for table, part in change.items():
        rows = [{k: shift(v, i) for k, v in r.items()} for i in range(count) for r in part["added"]]
        changed = [
            {
                **c,
                "set": {
                    k: {"by": v["by"] * count} if type(v) is dict and set(v) == {"by"} else v
                    for k, v in c["set"].items()
                },
            }
            for c in part["changed"]
        ]
        out[table] = {"added": sorted(rows, key=_key), "changed": changed}
        out[table]["removed"] = part["removed"] * count
    return out


def findings(expected, actual):
    """Name the difference: a repeated effect, a missing effect or another state."""
    out = set()
    empty = {"added": [], "changed": [], "removed": 0}
    for table in sorted(expected.keys() | actual.keys()):
        want, got = expected.get(table, empty), actual.get(table, empty)
        if want == got:
            continue
        codes = set()
        if len(want["added"]) != len(got["added"]):
            more = len(got["added"]) > len(want["added"])
            codes.add("duplicate_effect" if more else "missing_effect")
        moves = [{_key(c["row"]): c["set"] for c in x["changed"]} for x in (want, got)]
        for row in moves[0].keys() | moves[1].keys():
            a, b = (m.get(row, {}) for m in moves)
            for name in a.keys() | b.keys():
                x, y = a.get(name, {"by": 0}), b.get(name, {"by": 0})
                if x != y and type(x) is type(y) is dict and set(x) == set(y) == {"by"}:
                    more = abs(y["by"]) > abs(x["by"])
                    codes.add("duplicate_effect" if more else "missing_effect")
                elif x != y:
                    codes.add(f"state_mismatch:{table}.{name}")
        if not codes:
            pairs = {k for r in want["added"] + got["added"] for k in r}
            rows = [
                [[_key(r.get(k)) for r in x["added"]] for k in sorted(pairs)] for x in (want, got)
            ]
            for name, one, two in zip(sorted(pairs), *rows, strict=True):
                if Counter(one) != Counter(two):
                    codes.add(f"state_mismatch:{table}.{name}")
        for code in codes or {"state_mismatch"}:
            out.add(code if ":" in code else f"{code}:{table}")
    return sorted(out)


def shape(value):
    if type(value) is dict:
        return {k: shape(v) for k, v in sorted(value.items())}
    if type(value) is list:
        return [shape(value[0])] if value else []
    return "number" if type(value) in (int, float) else type(value).__name__


# --- Fault injection from the store ------------------------------------------------------------

GATE = """
CREATE SCHEMA bisim_gate;
GRANT USAGE ON SCHEMA bisim_gate TO PUBLIC;
CREATE SEQUENCE bisim_gate.stop MINVALUE 0 START 0;
CREATE SEQUENCE bisim_gate.permit MINVALUE 0 START 0;
GRANT ALL ON ALL SEQUENCES IN SCHEMA bisim_gate TO PUBLIC;
DO $$ BEGIN PERFORM nextval('bisim_gate.stop'), nextval('bisim_gate.permit'); END $$;
CREATE FUNCTION bisim_gate.hold() RETURNS trigger LANGUAGE plpgsql AS $f$
DECLARE n bigint; p bigint; row_ jsonb;
BEGIN
  IF host(inet_client_addr()) = '%s' THEN
    IF TG_OP = 'INSERT' THEN row_ := to_jsonb(NEW); ELSE row_ := to_jsonb(OLD); END IF;
    n := nextval('bisim_gate.stop');
    PERFORM set_config('application_name', concat_ws(':', 'bisim', n, TG_OP,
      left(md5(row_ ->> TG_ARGV[0]), 8), TG_TABLE_NAME), true);
    LOOP
      SELECT last_value INTO p FROM bisim_gate.permit;
      EXIT WHEN p >= n;
      PERFORM pg_sleep(0.02);
    END LOOP;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $f$;
"""
WAITING = """
SELECT coalesce(json_agg(application_name), '[]') FROM pg_stat_activity
WHERE datname = current_database() AND application_name LIKE 'bisim:%'
  AND split_part(application_name, ':', 2)::bigint > (SELECT last_value FROM bisim_gate.permit)
"""
RELEASE = """
SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity
WHERE datname = current_database() AND application_name LIKE 'bisim:%';
DROP SCHEMA IF EXISTS bisim_gate CASCADE;
"""


class Gate:
    """Hold each row the worker writes until it is permitted. Other clients are unaffected."""

    def __init__(self, stack, reader):
        self.stack, self.reader = stack, reader
        address = stack.address(stack.part("worker")["name"])
        for store in stack.stores:
            sql = GATE % address
            for table, info in reader.catalog.items():
                if reader.home[table] == store:
                    at = f"{_ident(info['schema'])}.{_ident(table)}"
                    key = info["key"][0].replace("'", "''")
                    sql += (
                        f"CREATE TRIGGER bisim_gate BEFORE INSERT OR UPDATE OR DELETE ON {at}"
                        f" FOR EACH ROW EXECUTE FUNCTION bisim_gate.hold('{key}');\n"
                    )
            stack.sql(store, sql)

    def next(self, timeout):
        """The oldest held write, or None when the worker stays quiet."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            held = []
            for store in self.stack.stores:
                for name in json.loads(self.stack.sql(store, WAITING)):
                    _, n, op, row, table = name.split(":", 4)
                    held.append({"n": int(n), "store": store, "op": op, "row": row, "table": table})
            if held:
                return min(held, key=lambda s: s["n"])
        return None

    def permit(self, stop):
        self.stack.sql(stop["store"], f"SELECT setval('bisim_gate.permit', {stop['n']})")

    def open(self):
        for store in self.stack.stores:
            self.stack.sql(store, RELEASE)


# --- Journeys ------------------------------------------------------------------------------------

BROWSER = r"""
import json, sys
from playwright.sync_api import sync_playwright
q = json.loads(sys.stdin.readline())
out = {"errors": 0, "filled": [], "missing": [], "status": 0, "visible": False}
with sync_playwright() as p:
    b = p.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
    page = b.new_page()
    page.on("pageerror", lambda e: out.__setitem__("errors", out["errors"] + 1))
    page.goto(q["url"], wait_until="load", timeout=20000)
    page.wait_for_function("document.body.innerText.trim().length > 0", timeout=10000)
    def wanted(r):
        return r.request.method == q["method"] and r.url.split("?")[0].endswith(q["path"])
    def fill():
        for name, kind, value in q["fields"]:
            if kind == "key":
                continue
            spot = page.locator(f'[name="{name}"], #{name}')
            if kind == "file":
                spot = page.locator("input[type=file]")
            if not spot.count():
                spot = page.get_by_label(name)
            if not spot.count():
                out["missing"].append(name)
                continue
            spot = spot.first
            tag = spot.evaluate("e => e.tagName + ':' + (e.type || '')").lower()
            if kind == "file":
                spot.set_input_files({"name": q["token"] + ".txt", "mimeType": "text/plain",
                                      "buffer": value.encode()})
            elif tag.startswith("select"):
                spot.locator("option").first.wait_for(state="attached", timeout=10000)
                spot.select_option(str(value))
            elif tag.endswith("checkbox"):
                spot.set_checked(bool(value))
            else:
                spot.fill(str(value))
            out["filled"].append(name)
    try:
        with page.expect_response(wanted, timeout=15000) as got:
            fill()
            button = page.locator("button[type=submit], input[type=submit]")
            if button.count():
                button.first.click()
        out["status"] = got.value.status
        page.get_by_text(q["token"]).first.wait_for(timeout=15000)
        out["visible"] = True
    except Exception as e:
        out["fault"] = type(e).__name__
    b.close()
print(json.dumps(out))
"""


class Exercise:
    def __init__(self, stack, work, *, browser=None, window=WINDOW, recovery=RECOVERY):
        self.stack, self.browser, self.window, self.recovery = stack, browser, window, recovery
        self.reader = Reader(stack, work["queue"])
        self.work = refine(work, self.reader.catalog)
        self.worker, self.api = (stack.part(r)["name"] for r in ("worker", "api"))
        self.varies, self.expected, self.trace = {}, None, None

    # Requests

    def ask(self, method, path, body=None, headers=None):
        url = f"http://{self.api}:{self.stack.part('api')['port']}{path}"
        raw = base64.b64encode(body).decode() if body else None
        return self.stack.ask({"method": method, "url": url, "body": raw, "headers": headers or {}})

    def unit(self):
        """New values for one unit of work, chosen after the project was written."""
        token = "bisim" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(8))
        return token, values(self.work, self.reader.snapshot(), token)

    def submit(self, token, fields):
        if self.work["encoding"] == "json":
            body, kind = json.dumps(fields).encode(), "application/json"
        else:
            mark, parts = "bisim" + secrets.token_hex(8), []
            for name, value in fields.items():
                head = f'--{mark}\r\nContent-Disposition: form-data; name="{name}"'
                if self.work["fields"][name]["kind"] == "file":
                    head += f'; filename="{token}.txt"\r\nContent-Type: text/plain'
                parts.append(f"{head}\r\n\r\n{value}\r\n")
            body = ("".join(parts) + f"--{mark}--\r\n").encode()
            kind = "multipart/form-data; boundary=" + mark
        reply = self.ask(self.work["method"], self.work["path"], body, {"Content-Type": kind})
        return reply.get("status", 0)

    def reads(self):
        out = {}
        for path in self.work["reads"]:
            reply = self.ask("GET", path)
            try:
                body = shape(json.loads(base64.b64decode(reply.get("body", ""))))
            except ValueError:
                body = "not_json"
            out[path] = {"status": reply.get("status", 0), "shape": body}
        return out

    # Observation

    def change(self, before, tokens, after=None):
        after = after or self.reader.snapshot()
        found = delta(before, after, self.reader.catalog, self.reader.queue, tokens)
        return mask(found, self.varies)

    def quiet(self, before, tokens):
        """First run only: no expectation exists yet, so wait until nothing moves."""
        end, last, since = time.monotonic() + 45, None, 0
        while time.monotonic() < end:
            now = self.change(before, tokens)
            if now != last:
                last, since = now, time.monotonic()
            elif now and time.monotonic() - since >= self.window:
                return now
            time.sleep(0.2)
        raise Denied("baseline_not_settled")

    def settle(self, before, tokens, count=1):
        """Wait for exactly the expected state, then keep looking for a late duplicate."""
        expected, end, held = scale(self.expected, count), time.monotonic() + self.recovery, None
        while True:
            now = self.change(before, tokens)
            if now == expected:
                held = held or time.monotonic()
                if time.monotonic() - held >= self.window:
                    return []
            elif held:
                return sorted({"late_effect", *findings(expected, now)})
            elif time.monotonic() > end:
                return sorted({"not_converged", *findings(expected, now)})
            time.sleep(0.2)

    # Journeys. Each returns (findings, evidence).

    def create(self):
        changes, codes = [], []
        for _ in range(2):
            start = self.reader.snapshot()
            token, fields = self.unit()
            codes.append(self.submit(token, fields))
            if not 200 <= codes[-1] < 300:
                return ["request_refused"], {"responses": codes}
            changes.append(self.quiet(start, [token]))
        self.varies = varying(*changes)
        # Each client formats its own request key, so only its presence is comparable.
        for name in (_snake(n) for n, v in self.work["fields"].items() if v["kind"] == "key"):
            for table, info in self.reader.catalog.items():
                if any(c["name"] == name for c in info["columns"]):
                    self.varies[table] = sorted({*self.varies.get(table, []), name})
        first, second = (mask(c, self.varies) for c in changes)
        require(first == second, "unstable_baseline")
        require(set(first) - {self.reader.queue}, "no_business_effect")
        self.expected = first
        return [], {"responses": codes}

    def repeat(self):
        before = self.reader.snapshot()
        units = [self.unit() for _ in range(2)]
        codes = [self.submit(*u) for u in units]
        return self._judge(codes, before, [t for t, _ in units], 2)

    def _judge(self, codes, before, tokens, count=1, **evidence):
        found = [] if all(200 <= c < 300 for c in codes) else ["request_refused"]
        return found + self.settle(before, tokens, count), {"responses": codes, **evidence}

    def duplicate(self):
        before = self.reader.snapshot()
        token, fields = self.unit()
        codes = [self.submit(token, fields), self.submit(token, fields)]
        found, evidence = self._judge(codes, before, [token])
        codes.append(self.submit(token, fields))
        late, _ = self._judge(codes, before, [token])
        return sorted({*found, *late}), evidence

    def api_restart(self):
        before = self.reader.snapshot()
        token, fields = self.unit()
        codes = [self.submit(token, fields)]
        code = self.stack.kill(self.api)
        self.stack.up(self.api)
        found, evidence = self._judge(codes, before, [token], exit=code)
        if any(not 200 <= r["status"] < 300 for r in self.reads().values()):
            found.append("read_failed_after_restart")
        return found, evidence

    def worker_down(self):
        before = self.reader.snapshot()
        code = self.stack.kill(self.worker)
        units = [self.unit() for _ in range(2)]
        codes = [self.submit(*u) for u in units]
        tokens = [t for t, _ in units]
        time.sleep(self.window)
        waiting = findings(scale(self.expected, 2), self.change(before, tokens))
        self.stack.up(self.worker)
        found, evidence = self._judge(codes, before, tokens, 2, exit=code, waiting=waiting)
        return found + ([] if waiting else ["worker_not_exercised"]), evidence

    def walk(self, target=None):
        """Step the worker through its own writes. Kill it at the target and report the proof.

        A write to the queue after a committed business change is an acknowledgement. When
        messages are first claimed by a write, the first write to a message is that claim."""
        before = self.reader.snapshot()
        token, fields = self.unit()
        gate, stops, seen, pending, acks = Gate(self.stack, self.reader), [], set(), None, 0
        try:
            code = self.submit(token, fields)
            while stop := gate.next(self.window if stops else 20):
                snap = self.reader.snapshot()
                now = self.reader.business(snap)
                queued = stop["table"] == self.reader.queue and stop["op"] != "INSERT"
                stop["first"] = queued and stop["row"] not in seen
                stop["committed"] = queued and pending not in (None, now)
                stop["business"] = stop["table"] != self.reader.queue
                if stop["business"] and pending is None:
                    pending = now
                claim = stop["first"] and (target is None or self.trace["claims"])
                ack = stop["committed"] and not claim
                if queued:
                    seen.add(stop["row"])
                if ack:
                    pending, acks = None, acks + 1
                stops.append(stop)
                if target == "write" and stop["business"] or target == acks and ack:
                    dead = self.stack.kill(self.worker)
                    gate.open()
                    kept = self.reader.snapshot()
                    same = kept[self.reader.queue] == snap[self.reader.queue]
                    self.stack.up(self.worker)
                    proof = {
                        "exit": dead,
                        "held": f"{stop['op']} {stop['table']}",
                        "business_committed": stop["committed"],
                        "acknowledged": not same,
                    }
                    found, evidence = self._judge([code], before, [token], **proof)
                    # After a commit the message must still be there, or nothing is redelivered.
                    return found + ([] if same else ["acknowledgement_not_held"]), evidence
                gate.permit(stop)
        finally:
            gate.open()
        if target is not None:
            raise Denied("crash_point_not_reached")
        self.trace = _trace(stops)
        return self._judge([code], before, [token], writes=self.trace["writes"])

    def crash_before_commit(self):
        found, evidence = self.walk()
        if not found:
            found, crashed = self.walk("write")
            evidence |= crashed
        return found, evidence

    def crash_after_commit(self):
        require(self.trace, "crash_point_not_reached")
        if self.trace["mode"] != "after_commit":
            # One transaction leaves no gap. An early acknowledgement is a defect by itself.
            early = self.trace["mode"] == "acknowledged_before_commit"
            return ["acknowledged_before_commit"] if early else [], {"mode": self.trace["mode"]}
        found, evidence = set(), []
        for number in range(1, self.trace["acks"] + 1):
            bad, proof = self.walk(number)
            found |= {f"{code}@{number}" for code in bad}
            evidence.append({**proof, "acknowledgement": number, "findings": bad})
        return sorted(found), {"mode": "after_commit", "crashes": evidence}

    def frontend(self):
        require(self.browser, "browser_not_configured")
        item = self.stack.part("frontend")
        before = self.reader.snapshot()
        token, fields = self.unit()
        rows = [[n, self.work["fields"][n]["kind"], v] for n, v in fields.items()]
        ask = {"url": f"http://{item.get('served_by') or item['name']}:{item['port']}/"}
        ask |= {"method": self.work["method"], "path": self.work["path"], "fields": rows}
        args = ["run", "-i", "--rm", *flags(640), "--shm-size=64m"]
        args += ["--network", self.stack.network, "--name", self.stack.tag + "-browser"]
        args += [self.browser, "python3", "-Ic", BROWSER]
        data = json.dumps({**ask, "token": token}).encode() + b"\n"
        done = docker(*args, data=data, timeout=120, check=False)
        require(done.returncode == 0, "browser_failed")
        seen = json.loads(done.stdout.splitlines()[-1])
        require(not seen["missing"], "form_not_derivable")
        found, evidence = self._judge([seen["status"]], before, [token], browser=seen)
        found += ["page_error"] * bool(seen["errors"]) + ["result_not_shown"] * (
            not seen["visible"]
        )
        return found, evidence

    def run(self):
        rows = []
        for name in REQUIRED:
            started = time.monotonic()
            try:
                require(name == "create" or self.expected is not None, "no_baseline")
                found, evidence = getattr(self, name)()
                row = {"status": "failed" if found else "passed", "findings": found}
                row["evidence"] = evidence
            except Denied as error:
                row = {"status": "blocked", "findings": [str(error)], "evidence": {}}
            except GraphFault as fault:
                # The detail may carry raw output, so only the fixed code leaves this process.
                row = {"status": "blocked", "findings": [fault.code], "evidence": {}}
            rows.append({"id": name, **row, "seconds": round(time.monotonic() - started, 1)})
        return rows


def _trace(stops):
    """Classify a healthy run. `claims` is true when a message is written more than once."""
    rows = Counter(s["row"] for s in stops if not s["business"] and s["op"] != "INSERT")
    claims = any(n > 1 for n in rows.values())
    acks = [s for s in stops if s["committed"] and not (claims and s["first"])]
    last = stops[-1] if stops else None
    require(any(s["business"] for s in stops), "worker_writes_not_observed")
    mode = "after_commit" if acks else "single_transaction"
    if not acks and (last["business"] or not rows):
        mode = "acknowledged_before_commit"
    writes = [f"{s['op']} {s['table']}" for s in stops]
    return {"claims": claims, "acks": min(len(acks), MAX_ACKS), "mode": mode, "writes": writes}


def _receipt(made, work, gaps, rows, exercise=None, reads=None):
    states = {r["status"] for r in rows}
    complete = [r["id"] for r in rows] == list(REQUIRED)
    status = "failed" if "failed" in states else "passed"
    if "blocked" in states or not complete:
        status = "failed" if "failed" in states else "incomplete"
    covered = {r["id"] for r in rows if r["status"] != "blocked"}
    return {
        "schema": "service-receipt/v1",
        "status": status,
        "recipe": made["digest"],
        "source": made["source"],
        "work": work,
        "journeys": rows,
        "uncovered": [name for name in REQUIRED if name not in covered],
        "expected": exercise.expected if exercise else None,
        "varies": exercise.varies if exercise else {},
        "reads": reads or {},
        "gaps": sorted({*made["gaps"], *gaps}),
    }


def _plan(made, files, work):
    gaps = []
    if work is None:
        work, gaps = derive(made, files)
    else:
        work, gaps = proposal(work), ["work_proposed"]
    if not work["queue"]:
        work["queue"] = (made["queue"] or {}).get("table", "")
    return work, gaps


def _drive(stack, made, work, gaps, browser, options):
    try:
        job = Exercise(stack, work, browser=browser, **options)
    except Denied as error:
        row = {"id": "create", "status": "blocked", "findings": [str(error)], "evidence": {}}
        return _receipt(made, work, gaps, [row])
    rows = job.run()
    try:
        reads = job.reads()
    except GraphFault:
        reads = {}
    return _receipt(made, job.work, gaps, rows, job, reads)


def exercise(root, *, work=None, browser=None, restore=None, **options):
    """Build and run one project, drive every journey and return a receipt.

    `work` is an optional proposal for a client whose request cannot be derived. `browser` is
    a reviewed image with Playwright. Without it the frontend stays uncovered."""
    made = recipe(root)
    work, gaps = _plan(made, read_tree(root)[0], work)
    with run(root, recipe_=made, restore=restore) as stack:
        return _drive(stack, made, work, gaps, browser, options)


def compare(reference, candidate):
    """Compare two receipts. Missing evidence on either side can never become a pass."""
    both = (reference, candidate)
    for side in both:
        if side["status"] == "incomplete" or side["uncovered"] or side["expected"] is None:
            missing = sorted(
                {f for r in side["journeys"] if r["status"] == "blocked" for f in r["findings"]}
            )
            return {"status": "blocked", "findings": missing or ["incomplete_evidence"]}
    if reference["status"] != "passed":
        return {"status": "blocked", "findings": ["reference_failed"]}
    found = [f"{r['id']}:{f}" for r in candidate["journeys"] for f in r["findings"]]
    varies = {
        t: sorted({*reference["varies"].get(t, []), *candidate["varies"].get(t, [])})
        for t in reference["varies"].keys() | candidate["varies"].keys()
    }
    one, two = (mask(side["expected"], varies) for side in both)
    found += findings(one, two)
    for path in sorted(reference["reads"].keys() | candidate["reads"].keys()):
        if reference["reads"].get(path) != candidate["reads"].get(path):
            found.append("response_mismatch:" + path)
    status = "regression" if found or candidate["status"] != "passed" else "equivalent"
    return {"status": status, "findings": found}


# --- Delivery ------------------------------------------------------------------------------------


def package(root, original):
    """Return (zip bytes, manifest) for a rewritten API and worker with the retained client."""
    made = recipe(root, original=original)
    status = {c["role"]: c["status"] for c in made["components"]}
    require(status["frontend"] == "retained", "frontend_not_retained")
    for role in ("api", "worker"):
        require(status[role] == "rewritten", "original_component:" + role)
    files, _ = read_tree(root)
    old = recipe(original)
    for item in made["components"]:
        if item["role"] not in ("api", "worker"):
            continue
        before = next(c for c in old["components"] if c["role"] == item["role"])
        require(item["runtime"] != before["runtime"], "wrapper_runtime")
        own = under(files, item["root"])
        foreign = {".js", ".mjs", ".cjs", ".ts", ".mts"} if item["runtime"] == "python" else {".py"}
        require(not any(PurePosixPath(n).suffix in foreign for n in own), "wrapper_source")
        starts = " ".join(sources(own).values())
        shell = r"\b(?:subprocess|os\.system|os\.exec\w*|os\.spawn\w*|pty|child_process)\b"
        require(not re.search(shell, starts), "wrapper_process")
        with tempfile.TemporaryDirectory() as box:
            # Only the original component's program text is forbidden, not shared schema names.
            for name, raw in under(read_tree(original)[0], before["root"]).items():
                if PurePosixPath(name).suffix in CODE:
                    path = Path(box, name)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(raw)
            try:
                check_contents(own, box)
            except PackageError as error:
                raise Denied(error.code) from None
    manifest = {
        "format": FORMAT,
        "recipe": made,
        "files": {n: {"sha256": sha(raw), "size": len(raw)} for n, raw in sorted(files.items())},
    }
    raw = canonical(manifest)
    return zip_archive(
        {**{"app/" + n: v for n, v in files.items()}, "manifest.json": raw}
    ), manifest


def unpack(bundle, expected, folder):
    """Verify every byte before anything is written. Returns the manifest."""
    require(sha(bundle) == expected, "bundle_digest_mismatch")
    try:
        with zipfile.ZipFile(io.BytesIO(bundle)) as box:
            require(sum(i.file_size for i in box.infolist()) <= 32 * 2**20, "input_limit")
            rows = {i.filename: box.read(i) for i in box.infolist()}
            require(len(rows) == len(box.infolist()), "invalid_bundle")
        manifest = json.loads(rows.pop("manifest.json"))
        listed = {"app/" + n: row for n, row in manifest["files"].items()}
        require(manifest["format"] == FORMAT, "invalid_bundle")
    except Denied:
        raise
    except (zipfile.BadZipFile, KeyError, ValueError, TypeError, AttributeError):
        raise Denied("invalid_bundle") from None
    require(listed.keys() == rows.keys(), "bundle_files_mismatch")
    for name, raw in rows.items():
        require(listed[name] == {"sha256": sha(raw), "size": len(raw)}, "bundle_files_mismatch")
        path = Path(folder, safe_path(name.removeprefix("app/")))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    return manifest


def history(root, count=3, *, work=None):
    """Create synthetic history with the original application and export its stores."""
    made = recipe(root)
    work, _ = _plan(made, read_tree(root)[0], work)
    with run(root, recipe_=made) as stack:
        job = Exercise(stack, work)
        for _ in range(count):
            before = job.reader.snapshot()
            token, fields = job.unit()
            require(200 <= job.submit(token, fields) < 300, "history_refused")
            job.quiet(before, [token])
        dumps = {stack.parts[n]["env"]["POSTGRES_DB"]: stack.dump(n) for n in stack.stores}
        return {"stores": dumps, "rows": job.reader.snapshot()}


def _same_rows(a, b):
    return all(sorted(map(_key, a.get(t, []))) == sorted(map(_key, b.get(t, []))) for t in {*a, *b})


def cold_install(bundle, expected, past, *, browser=None, **options):
    """Install exact bundle bytes in an empty folder, import history and repeat every journey.

    The original project is not an argument: nothing here can read it."""
    with tempfile.TemporaryDirectory(prefix="bisim-cold-") as folder:
        manifest = unpack(bundle, expected, folder)
        made = recipe(folder)
        plain = [{k: v for k, v in c.items() if k != "status"} for c in made["components"]]
        packed = manifest["recipe"]["components"]
        packed = [{k: v for k, v in c.items() if k != "status"} for c in packed]
        require(
            made["source"] == manifest["recipe"]["source"] and plain == packed, "recipe_changed"
        )
        homes = {c["env"]["POSTGRES_DB"]: c["name"] for c in plain if c["role"] == "store"}
        require(homes.keys() == past["stores"].keys(), "history_store_mismatch")
        restore = {homes[name]: raw for name, raw in past["stores"].items()}
        work, gaps = _plan(made, read_tree(folder)[0], None)
        with run(folder, recipe_=made, restore=restore) as stack:
            reader = Reader(stack, work["queue"])
            require(_same_rows(past["rows"], reader.snapshot()), "history_changed")
            names = [n for n in stack.names if stack.parts[n]["role"] != "store"]
            for name in [*reversed(names), *stack.stores]:
                stack.kill(name)
            for name in [*stack.stores, *names]:
                stack.up(name)
            require(_same_rows(past["rows"], reader.snapshot()), "history_lost_on_restart")
            receipt = _drive(stack, made, work, gaps, browser, options)
        rows = sum(map(len, past["rows"].values()))
        install = {"bundle": expected, "imported_rows": rows, "restarted": len(names) + len(homes)}
        return {**receipt, "install": install}
