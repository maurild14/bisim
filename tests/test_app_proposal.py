"""Agent-proposed applications: proposal rules, feedback and an unfamiliar app end to end."""

import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_repo import Workspace

from bisim import (
    app_contract,
    app_data,
    app_reference,
    auto_agents,
    auto_app,
    auto_profiles,
    repo_intake,
)
from bisim.auto_jobs import Jobs
from bisim.repo_store import Denied, uid

ROOT = Path(__file__).resolve().parents[1]
EXPRESS = ROOT / "examples" / "bookmarks" / "express"
E2E = os.getenv("BISIM_PILOT_E2E") == "1"

# An application Bisim has no recipe for. Its own code creates the tables.
SERVER = """const express = require("express");
const { DatabaseSync } = require("node:sqlite");
const db = new DatabaseSync("notes.db");
db.exec(`CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS log (id INTEGER PRIMARY KEY, total INTEGER);
CREATE TRIGGER IF NOT EXISTS counted AFTER INSERT ON notes BEGIN
  INSERT INTO log(total) SELECT COUNT(*) FROM notes; END;`);
const app = express();
app.use(express.urlencoded({ extended: false }));
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;");
app.get("/", (req, res) => {
  const rows = db.prepare("SELECT * FROM notes ORDER BY id").all();
  res.send(`<title>Notes</title><h1>Notes</h1><ul>${rows.map((r) => `<li>${esc(r.body)}</li>`).join("")}</ul>
  <form action="/add" method="post"><input name="body"><button>Add</button></form>`);
});
app.post("/add", (req, res) => {
  if (!req.body.body) return res.status(400).send("<p>Empty</p>");
  db.prepare("INSERT INTO notes(body) VALUES (?)").run(req.body.body);
  res.redirect("/");
});
app.get("/time", (req, res) => res.send(`<p>${process.hrtime.bigint()}</p>`));
app.listen(process.env.PORT || 3000);
"""

FLASK = '''"""Notes."""
import argparse
import json
import sqlite3

from flask import Flask, redirect, render_template, request

app = Flask(__name__)


def db():
    return sqlite3.connect(app.config["DB"])


@app.get("/")
def index():
    with db() as conn:
        rows = [r[0] for r in conn.execute("SELECT body FROM notes ORDER BY id")]
    return render_template("notes.html", rows=rows)


@app.errorhandler(404)
def missing(_):
    return f"<title>Error</title><pre>Cannot {request.method} {request.path}</pre>", 404


@app.post("/add")
def add():
    body = request.form.get("body")
    if not body:
        return "<p>Empty</p>", 400
    with db() as conn:
        conn.execute("INSERT INTO notes(body) VALUES (?)", [body])  # write
    return redirect("/")


def prepare(seed):
    with db() as conn:
        fresh = not conn.execute("SELECT 1 FROM sqlite_master WHERE name='notes'").fetchone()
        if fresh:
            tables, trigger = open("schema.sql").read().split("CREATE TRIGGER")
            conn.executescript(tables)
            for table, rows in json.load(open(seed)).items():
                for row in rows:
                    marks = ",".join("?" * len(row))
                    conn.execute(
                        f"INSERT INTO {table}({','.join(row)}) VALUES ({marks})", [*row.values()]
                    )
            conn.executescript("CREATE TRIGGER" + trigger)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("--port", "--db", "--seed"):
        parser.add_argument(name, required=True)
    args = parser.parse_args()
    app.config["DB"] = args.db
    prepare(args.seed)
    app.run(host="127.0.0.1", port=int(args.port), threaded=True)
'''
PAGE = """<title>Notes</title><h1>Notes</h1>
<ul>{% for row in rows %}<li>{{ row }}</li>{% endfor %}</ul>
<form action="/add" method="post"><input name="body"><button>Add</button></form>
"""
ADD = {"op": "form", "path": "/", "fills": {"input[name=body]": "Buy milk"}, "submit": "button"}


def proposal(**changes):
    good = {
        "start": {"entry": "server.js", "port_env": "PORT", "port": 3000, "db": "notes.db"},
        "seed": {"notes": [{"id": 1, "body": "First"}, {"id": 2, "body": "a <b> & c"}]},
        "journeys": [
            {"title": "List", "steps": [{"op": "goto", "path": "/"}]},
            {"title": "Add", "steps": [ADD, {"op": "restart"}, {"op": "goto", "path": "/"}]},
            {
                "title": "Invalid",
                "steps": [
                    {"op": "request", "method": "POST", "path": "/add", "form": {"body": ""}},
                    {"op": "goto", "path": "/missing"},
                ],
            },
        ],
    }
    return {**good, **changes}


class Proposal(unittest.TestCase):
    def test_a_good_proposal_gets_controller_owned_ids_and_readers(self):
        contract, problems = app_contract.validate(proposal())
        self.assertEqual(problems, [])
        self.assertEqual([j["id"] for j in contract["journeys"]], ["J01", "J02", "J03"])
        for journey in contract["journeys"]:
            self.assertEqual(journey["steps"][-1]["op"], "reader")
            self.assertEqual({s["rule"] for s in journey["steps"]}, {journey["id"] + ".R1"})
        # An agent cannot smuggle its own comparison exceptions into the frozen rules.
        self.assertEqual(app_contract.rules(contract["journeys"])["normalizers"], [])

    def test_unsafe_or_malformed_proposals_are_named(self):
        start = proposal()["start"]
        cases = {
            "start.entry": proposal(start={**start, "entry": "../../etc/passwd"}),
            "start.db": proposal(start={**start, "db": "/data/app.db"}),
            "start.port": proposal(start={**start, "port": 22}),
            "start.env": proposal(start={**start, "port_env": "port; rm"}),
            "seed:": proposal(seed={'notes"; DROP': [{"id": 1}]}),
            "journeys:": proposal(journeys=[]),
            "path must start": proposal(
                journeys=[{"title": "x", "steps": [{"op": "goto", "path": "//evil.test/"}]}] * 3
            ),
            "op must be": proposal(journeys=[{"title": "x", "steps": [{"op": "shell"}]}] * 3),
            "reserved": proposal(
                journeys=[{"title": "x", "steps": [{"op": "goto", "path": "/${a}"}]}] * 3
            ),
        }
        for expected, value in cases.items():
            _, problems = app_contract.validate(value)
            self.assertTrue(any(expected in p for p in problems), (expected, problems))

    def test_baseline_loads_rows_without_firing_triggers_and_reports_problems(self):
        schema = [
            "CREATE TABLE a (id INTEGER PRIMARY KEY, n TEXT NOT NULL)",
            "CREATE TABLE b (id INTEGER PRIMARY KEY, a_id INTEGER REFERENCES a(id))",
            "CREATE TRIGGER t AFTER INSERT ON a BEGIN DELETE FROM b; END",
        ]
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "base.sqlite"
            good = {"b": [{"id": 1, "a_id": 1}], "a": [{"id": 1, "n": "x"}]}
            self.assertEqual(app_contract.baseline(schema, good, out), [])
            db = sqlite3.connect(out)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM b").fetchone(), (1,))
            db.close()
            self.assertEqual(app_contract.extract_schema(out), schema)
            bad = {"a": [{"id": 1}, {"nope": 1}], "b": [{"id": 1, "a_id": 9}], "c": [{"id": 1}]}
            problems = " ".join(app_contract.baseline(schema, bad, out))
            for expected in ("NOT NULL", "unknown columns", "missing a row", "no table named c"):
                self.assertIn(expected, problems)

    def test_imports_carry_triggers_but_never_fire_them(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / "a.sqlite", Path(folder) / "b.sqlite"
            schema = [
                "CREATE TABLE a (id INTEGER PRIMARY KEY, n TEXT)",
                "CREATE TRIGGER t AFTER INSERT ON a BEGIN UPDATE a SET n = 'fired'; END",
            ]
            app_contract.baseline(schema, {"a": [{"id": 1, "n": "kept"}]}, source)
            script = Path(folder) / "import_data.py"
            script.write_text(app_data.migrator_source(app_data.infer(source)), encoding="utf8")
            self.assertTrue(app_data.run_migrator(script, source, target)["ok"])
            self.assertEqual(app_data.project(target), app_data.project(source))
            self.assertEqual(app_contract.extract_schema(target)[-1], schema[-1])

    def test_challenge_varies_text_but_not_paths_or_codes(self):
        steps = [dict(ADD, fills={"a": "Buy milk", "b": "12", "c": "Keep"}, path="/?q=Keep")]
        changed = app_contract.challenge(steps, "qtoken")[0]["fills"]
        self.assertEqual(changed, {"a": "Buy milk qtoken", "b": "12", "c": "Keep"})
        self.assertIsNone(app_contract.challenge([{"op": "goto", "path": "/"}], "q"))

    def test_changed_frozen_inputs_are_refused(self):
        from bisim import app_proposal

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "home").mkdir()
            for name in app_proposal.FROZEN:
                (root / "home" / name).write_bytes(b"x")
            files = {n: app_proposal._sha256(root / "home" / n) for n in app_proposal.FROZEN}
            (root / "home/contract.json").write_text(json.dumps({"files": files}))
            digest = app_proposal._sha256(root / "home/contract.json")
            job = {"app": {"folder": "home", "digest": digest}}
            flow = SimpleNamespace(root=root, job=job)
            app_proposal.load(flow)
            (root / "home/seed.json").write_bytes(b"y")
            with self.assertRaisesRegex(Denied, "contract_changed"):
                app_proposal.load(flow)

    def test_server_files_of_one_package_are_one_product(self):
        from bisim.auto_inventory import selected

        def choose(root=".", shape="http"):
            # Graph nodes carry no folder: it belongs to the pinned component.
            node = {"entry": True, "rank": 5, "requires": []}
            nodes = [{**node, "id": "a", "shape": "http"}, {**node, "id": "b", "shape": shape}]
            components = [{"id": "a", "root": "."}, {"id": "b", "root": root}]
            return selected({"components": components}, {"graph": nodes, "truncated": False})["id"]

        self.assertEqual(choose(), "a")
        for rival in ({"root": "admin"}, {"shape": "library"}):
            with self.assertRaisesRegex(Denied, "multiple_products"):
                choose(**rival)

    def test_crash_pages_that_print_paths_are_not_checks(self):
        from bisim import app_proposal, app_reference

        def run(text):
            seen = {"step": "s1", "rendered": {"outline": {"texts": [text]}}}
            return {"status": "ok", "reader_missing": False, "observations": [seen]}

        leak = app_proposal._trouble(run(f"{app_reference.ROOT}/views/a.ejs:4 undefined"))
        self.assertIn("internal file paths", leak)
        self.assertIsNone(app_proposal._trouble(run("Internal Server Error")))

    def test_settings_are_not_routes_and_mounted_paths_count(self):
        from bisim import app_proposal

        with tempfile.TemporaryDirectory() as folder:
            code = 'app.get("env"); app.use("/api", r); router.get("/items/:id", f)'
            (Path(folder) / "a.js").write_text(code)
            table = auto_app.routes(Path(folder))
            self.assertEqual(table, [{"method": "GET", "path": "/items/:id"}])
            run = {"observations": [{"request": ["GET", "/api/items/4?x=1"]}]}
            found = app_proposal.reached(run, table, app_proposal.mounts(Path(folder)))
            self.assertEqual(found, [("GET", "/items/:id")])
            run = {"observations": [{"request": ["GET", "/other/items/4"]}]}
            self.assertEqual(app_proposal.reached(run, table, ["", "/api"]), [])

    def test_scaffold_without_pilot_routes_is_buildable(self):
        with tempfile.TemporaryDirectory() as folder:
            auto_profiles.scaffold(Path(folder), journeys=["J01"], schema="CREATE TABLE a (id);\n")
            self.assertNotIn("/api/me", (Path(folder) / "app.py").read_text())
            self.assertTrue(auto_profiles.build_check(Path(folder))["passed"])


@unittest.skipUnless(E2E, "needs Docker and Node")
class Unfamiliar(Workspace):
    """Scripted agents, real containers, browser, data checks and cold installation."""

    def setUp(self):
        super().setUp()
        self.jobs = Jobs()
        source = self.root / "notes"
        source.mkdir()
        for name in ("package.json", "package-lock.json"):
            shutil.copyfile(EXPRESS / name, source / name)
        package = json.loads((source / "package.json").read_text())
        package.pop("type", None)
        (source / "package.json").write_text(json.dumps({**package, "main": "server.js"}))
        (source / "server.js").write_text(SERVER, newline="\n")
        original = repo_intake.snapshot

        def pin(value, dest, fetch=False):
            return original(source if fetch else value, dest)

        roles = ("analyst", "author", "reviewer", "scaffold", "integrator", "repair")
        settings = {"roles": {r: {"provider": "codex"} for r in roles}}
        for item in (
            patch.object(repo_intake, "snapshot", pin),
            patch.object(auto_agents, "resolve", return_value=settings),
            patch.dict(os.environ, BISIM_REPO_ISOLATION="runsc", BISIM_AUTONOMOUS="1"),
        ):
            item.start()
            self.addCleanup(item.stop)
        self.roles, self.feedback = [], []
        self.proposals = [proposal()]
        self.code = FLASK

    def launch(self, role, settings, view, **options):
        self.roles.append(role)
        result = view / "evidence/public/result.json"
        self.feedback.append(json.loads(result.read_text()) if result.exists() else None)
        project = view / "work/project"
        if role in ("scaffold", "author", "repair"):
            (project / "app.py").write_text(self.code, newline="\n")
            (project / "templates/notes.html").write_text(PAGE, newline="\n")
            (project / f"notes_{len(self.roles)}.md").write_text("Notes\n")
        else:
            findings = view / "work/findings"
            findings.mkdir(parents=True, exist_ok=True)
            (findings / "probes.json").write_text("[]")
            if role == "analyst":
                # The last scripted proposal repeats when the controller asks again.
                value = self.proposals[0]
                self.proposals = self.proposals[1:] or self.proposals
                (findings / "contract.json").write_text(json.dumps(value))
        return {"role": role}

    def execute(self, export=False):
        request = {
            "action": "start",
            "source": "https://github.com/demo/notes",
            "mode": "migrate",
            "key": uid(),
            "language": "python",
            "profile": "web-app",
            "export": export,
        }
        with patch.object(auto_agents, "launch", side_effect=self.launch):
            record = self.jobs.request(request, background=False)
        return record, self.jobs.store.read(record["id"])

    def test_wrong_proposal_is_corrected_then_the_app_is_delivered(self):
        start = dict(proposal()["start"], entry="missing.js")
        unstable = proposal()["journeys"] + [
            {"title": "Clock", "steps": [{"op": "goto", "path": "/time"}]}
        ]
        self.proposals = [
            proposal(start=start),
            proposal(journeys=unstable),
            proposal(journeys=unstable),
        ]
        record, job = self.execute(export=True)
        self.assertEqual(record["state"], "verified", (record.get("reason"), job.get("findings")))
        self.assertEqual(self.roles[:4], ["analyst"] * 3 + ["scaffold"])
        self.assertIn("missing.js does not exist", self.feedback[1]["problems"][0])
        self.assertIn("two runs differ", " ".join(self.feedback[2]["problems"]))
        # The unstable page never becomes a check, and the receipt says so.
        self.assertEqual(job["obligations"], ["J01", "J02", "J03"])
        self.assertIn("routes_unchecked", job["receipt"]["limitations"])
        self.assertEqual(job["unchecked_routes"], [{"method": "GET", "path": "/time"}])
        self.assertLessEqual(record["starts"], 17)
        self.assertEqual(job["cold_install"]["status"], "passed")
        self.assertFalse(app_reference.image_exists("bisim-ref:" + job["id"]))

    def test_a_crashing_rewrite_tells_the_repair_agent_why(self):
        self.code = FLASK.replace("    prepare(args.seed)", "    prepare(args.missing)")
        self.execute()
        repair = self.feedback[self.roles.index("repair")]
        self.assertIn("no attribute 'missing'", repair["findings"][0]["error"])

    def test_lost_write_is_a_difference(self):
        self.code = FLASK.replace('conn.execute("INSERT INTO notes(body)', 'str("INSERT INTO notes')
        self.code = self.code.replace('VALUES (?)", [body])  # write', 'VALUES")')
        record, job = self.execute()
        self.assertEqual(record["state"], "difference")
        self.assertEqual({f["journey"] for f in job["findings"]}, {"J02"})
        self.assertIn("Buy milk", job["findings"][0]["expected"])
        self.assertNotIn("Buy milk", job["findings"][0]["actual"])

    def test_hard_coded_answer_fails_the_hidden_challenge(self):
        self.code = FLASK.replace(
            '    with db() as conn:\n        conn.execute("INSERT',
            '    body = "Buy milk"\n    with db() as conn:\n        conn.execute("INSERT',
        )
        record, job = self.execute(export=True)
        # The repair agent learns why, then the job stops on the identical failure.
        self.assertEqual(record["state"], "difference", record.get("reason"))
        self.assertIn("hidden_control_failed", job["cold_install"]["summary"])
        repair = self.feedback[self.roles.index("repair")]["findings"][0]
        self.assertEqual(
            (repair["rule"], repair["detail"]["journeys"]), ("hidden_control_failed", ["J02"])
        )
        self.assertNotIn("receipt", job)


@unittest.skipIf(E2E, "uses fakes")
class Feedback(unittest.TestCase):
    """A refused submission returns to the agent once; everything else stops as before."""

    def flow(self, errors, limit=17):
        calls = []
        job = {"starts": 0, "attempts": [], "intent": {"limit": limit}, "rejected": {"paths": []}}

        def role(name, *, purpose, build, collect):
            calls.append(build)
            job["starts"] += 1
            error = errors.pop(0) if errors else None
            done = {"outcome": "complete", **({"rejected": str(error)} if error else {})}
            job["attempts"].append(done)
            if error:
                raise error
            return "ok"

        return SimpleNamespace(job=job, role=role, save=lambda *a, **k: None), calls

    def run_with(self, errors, **options):
        flow, calls = self.flow(list(errors), **options)
        views = []
        with patch.object(auto_app, "view_of", lambda f, r, s, public: views.append(public)):
            try:
                return auto_app.ask(flow, "author", {}, collect=None), calls, views, flow.job
            except (Denied, auto_agents.AgentError) as error:
                return str(error), calls, views, flow.job

    def test_correctable_refusal_is_retried_once_with_the_reason(self):
        result, calls, views, job = self.run_with([Denied("path_out_of_scope")])
        self.assertEqual((result, len(calls)), ("ok", 2))
        self.assertIsNone(views[0])
        self.assertEqual(views[1]["refused"]["reason"], "path_out_of_scope")
        self.assertEqual(job["extra"], {"author": 1})

    def test_controls_never_retry(self):
        twice = [Denied("path_out_of_scope")] * 3
        self.assertEqual(len(self.run_with(twice)[1]), 2)
        outage = [auto_agents.AgentError("Agent session failed.")]
        self.assertEqual(len(self.run_with(outage)[1]), 1)
        self.assertEqual(len(self.run_with([Denied("x")], limit=1)[1]), 1)


if __name__ == "__main__":
    unittest.main()
