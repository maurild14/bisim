"""Let the analyst propose how to run and check an unfamiliar application, then prove it.

The agent decides the start command, the synthetic data and the journeys. The controller
tries each proposal twice on the original, returns every problem to the agent while its starts
last, and freezes the best stable proposal before any code is written.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from . import app_contract, app_data, app_reference, auto_agents, auto_app_views
from . import pilot_journeys as pj
from . import repo_intake as intake
from .auto_agents_workspace import DENY
from .repo_store import Denied, require, uid

PROPOSALS = 3


def schemas(flow):
    """Table definitions of databases the snapshot withheld, by path. Rows are never kept."""
    job = flow.job
    if "schemas" not in job:
        found = {}
        source = job["inputs"]["source"]
        for item in source["omitted"]:
            if item["reason"] != "private_file" or not item["path"].lower().endswith(
                (".db", ".sqlite", ".sqlite3")
            ):
                continue
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                file = Path(folder) / "source.sqlite"
                file.write_bytes(intake.omitted_blob(item, source))
                found[item["path"]] = app_contract.extract_schema(file)
        job["schemas"] = found
    return job["schemas"]


def image(flow):
    tag = "bisim-ref:" + flow.job["id"]
    if not app_reference.image_exists(tag):
        app_reference.build_image(flow.root / flow.job["source_root"], tag)
    return tag


def propose(flow, table):
    from .auto_app import view_of

    job = flow.job
    source = flow.root / job["source_root"]
    found = schemas(flow)
    flow.save("Building the original in an isolated container")
    try:
        image(flow)
    except pj.RunError as error:
        flow.block("The original's dependencies could not be installed: " + str(error)[:120])
        return
    extra, truncated = auto_app_views.whole_source(source)
    if truncated:
        job["gaps"].append("source_view_truncated")
    extra["job/proposal.md"] = app_contract.PROPOSAL
    if found:
        extra["reference/inputs/schema.sql"] = "\n".join(
            f"-- {name}\n" + app_contract.schema_text(s) for name, s in found.items()
        )
    whole = {
        "id": "application",
        "routes": [],
        "goals": ["Propose how to run and check this application"]
        + [f"Reach {r['method']} {r['path']}" for r in table],
    }
    job.setdefault("extra", {})["analyst"] = PROPOSALS - 1
    best, public = None, None
    for left in reversed(range(PROPOSALS)):
        proposal = _ask(flow, view_of(flow, "analyst", whole, public, extra))
        if "contract" in proposal:
            outcome = trial(flow, proposal["contract"], proposal["problems"], table)
        else:
            outcome = {"journeys": [], "problems": proposal["problems"], "unchecked": table}
        score = (enough(outcome, table), -len(outcome["unchecked"]), len(outcome["journeys"]))
        if best is None or score > best[0]:
            best = (score, outcome)
        job.setdefault("proposals", []).append(
            {
                "kept": len(outcome["journeys"]),
                "problems": outcome["problems"],
                "unchecked": outcome["unchecked"],
            }
        )
        flow.save(f"Tried the proposal on the original: {len(outcome['journeys'])} stable checks")
        if (score[0] and not outcome["problems"]) or not left:
            break
        public = {
            "problems": outcome["problems"],
            "stable": [j["title"] for j in outcome["journeys"]],
            "unreached_routes": outcome["unchecked"],
            "previous_proposal": proposal.get("raw"),
        }
    score, outcome = best
    if not score[0]:
        flow.block("No proposal produced enough stable checks on the original.")
        return
    freeze(flow, outcome, table)


def _ask(flow, build):
    """One analyst start. A malformed file is a problem to correct, never a dead end."""
    from .auto_app import CORRECTABLE

    found = {}

    def collect(view):
        try:
            raw = app_contract.read(view / "work/findings")
        except Denied as error:
            found.update(problems=[str(error)])
        else:
            contract, problems = app_contract.validate(raw)
            found.update(problems=problems, raw=raw)
            if not any(p.startswith("start") for p in problems):
                found["contract"] = contract
        # Attempts hash their result: digest the proposal, which may hold floats.
        text = json.dumps(found.get("raw"), sort_keys=True).encode()
        return {"problems": found["problems"], "proposal": hashlib.sha256(text).hexdigest()}

    try:
        flow.role("analyst", build=build, collect=collect)
    except auto_agents.AgentError as error:
        if flow.job["attempts"][-1]["outcome"] != "complete" or not str(error).startswith(
            CORRECTABLE
        ):
            raise
        return {"problems": ["refused: " + str(error)]}
    return found


def enough(outcome, table):
    """The floor for freezing: several journeys and, where the app writes, a durable write."""
    mutates = any(r["method"] != "GET" for r in table)
    return len(outcome["journeys"]) >= app_contract.LIMITS["minimum"] and (
        not mutates or bool(outcome.get("repeatable"))
    )


# ---- Trial on the original ---------------------------------------------------------------


def mounts(source):
    """Literal prefixes routers are mounted under."""
    found = {""}
    for path in source.rglob("*"):
        if path.suffix in (".js", ".mjs", ".cjs") and "node_modules" not in path.parts:
            text = path.read_text(encoding="utf8", errors="replace")
            literal = re.findall(r"""\.use\(\s*["'](/[^"'*:]*)["']\s*,""", text)
            found |= {m.rstrip("/") for m in literal}
    return sorted(found)


def reached(run, table, prefixes=("",)):
    """Routes one observed run requested, from real navigations and direct requests."""
    from .auto_app import _pattern

    seen = []
    for observation in run["observations"]:
        outline = (observation.get("rendered") or {}).get("outline") or {}
        seen += [(r["method"], r["path"]) for r in outline.get("requests", [])]
        seen += [observation["request"]] if "request" in observation else []
    hits = set()
    for method, path in seen:
        path = path.split("?")[0].rstrip("/") or "/"
        for route in table:
            tail = route["path"].rstrip("/")
            if method == route["method"] and any(
                _pattern((m + tail) or "/").match(path) for m in prefixes
            ):
                hits.add((route["method"], route["path"]))
    return sorted(hits)


class _Unstarted(Exception):
    def __init__(self, code, log):
        super().__init__(code)
        self.log = log

    def detail(self):
        try:
            text = self.log.read_text(encoding="utf8", errors="replace")
        except OSError:
            text = ""
        lines = [
            x for x in text.splitlines() if re.search(r"error|cannot|not found", x, re.IGNORECASE)
        ]
        return f"{self} " + pj.sanitize(re.sub(DENY, "[redacted]", " ".join(lines[-3:])), 240)


def trial(flow, contract, problems, table):
    """Run every proposed journey twice on the original. Only stable ones survive."""
    job = flow.job
    problems = list(problems)
    refused = {"journeys": [], "problems": problems, "unchecked": table}
    start = {**contract["start"], "image": image(flow)}
    source = flow.root / job["source_root"]
    if not (source / start["entry"]).is_file():
        problems.append(f"start.entry: {start['entry']} does not exist")
        return refused
    journeys = contract["journeys"]
    impl = pj.Implementation(
        "original",
        source,
        "container",
        start["entry"],
        tuple(j["id"] for j in journeys),
        start=start,
    )
    folder = uid()
    home = flow.root / folder
    home.mkdir()
    baseline = home / "baseline.sqlite"
    try:
        schema = job["schemas"].get(start["db"])
        if schema is None:
            schema = _created_schema(impl)
        if not schema:
            problems.append("start.db: the original creates no tables in this file")
            return refused
        broken = app_contract.baseline(schema, contract["seed"], baseline)
        if broken:
            problems.extend(broken[:12])
            return refused
        found = _observe(impl, journeys, baseline, table, mounts(source), problems)
    except _Unstarted as failure:
        problems.append("start: the original did not start: " + failure.detail())
        return refused
    if not found["repeatable"] and any(r["method"] != "GET" for r in table):
        problems.append("Include a journey that inserts a row and works again when repeated.")
    return {
        **found,
        "problems": problems[:24],
        "seed": contract["seed"],
        "start": start,
        "schema": schema,
        "folder": folder,
    }


def _created_schema(impl):
    """Start the original without a database and read the tables its own code creates."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        db = Path(work) / "created.sqlite"
        with app_reference.servers(Path(work) / "missing") as factory:
            _probe(factory(impl, db, None, work))
        return app_contract.extract_schema(db) if db.is_file() else []


def _probe(server):
    try:
        server.start()
    except pj.RunError as error:
        raise _Unstarted(str(error), server.log) from None
    server.stop()


def _observe(impl, journeys, baseline, table, prefixes, problems):
    kept, coverage, writes = [], {}, []
    with (
        app_reference.servers(baseline) as factory,
        closing(pj.BrowserClient()) as browser,
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work,
    ):
        _probe(factory(impl, Path(work) / "probe.sqlite", None, work))
        runner = pj.Runner(
            browser,
            baseline,
            app_data.read_tables,
            Path(work) / "runs",
            server_factory=factory,
            observe=app_data.observe_tables,
        )
        since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        # The second pass starts after the first ended, so time-dependent output differs.
        with ThreadPoolExecutor(3) as pool:
            first = list(pool.map(lambda j: runner.run(impl, j), journeys))
            second = list(pool.map(lambda j: runner.run(impl, j), journeys))
        doc = app_contract.rules(journeys)
        for journey, a, b in zip(journeys, first, second, strict=True):
            jid = journey["id"]
            trouble = _trouble(a) or _trouble(b)
            if not trouble:
                differs = app_data.compare_sides(journey, doc, a, b, since)
                if differs:
                    trouble = f"two runs differ at {differs['step']} {differs['path']}"
            if trouble:
                problems.append(f"{jid} ({journey['title'][:40]}): {trouble}")
                continue
            kept.append(journey)
            coverage[jid] = reached(a, table, prefixes)
            if a["states"][0]["state"] != a["states"][-1]["state"]:
                writes.append(jid)
        repeatable = _repeatable(runner, impl, [j for j in kept if j["id"] in writes])
    hit = {r for routes in coverage.values() for r in routes}
    unchecked = [r for r in table if (r["method"], r["path"]) not in hit]
    problems += [f"unreached route: {r['method']} {r['path']}" for r in unchecked]
    return {
        "journeys": kept,
        "unchecked": unchecked,
        "coverage": coverage,
        "writes": writes,
        "repeatable": repeatable,
    }


def _trouble(run):
    if run["status"] != "ok":
        return f"the run failed: {run['error']}"
    if run["reader_missing"]:
        return "the database could not be read"
    for observation in run["observations"]:
        if "error" in observation:
            return f"{observation['step']} failed on the original: {observation['error']}"
        # A crash page that prints its own file paths is no contract a rewrite can honor.
        if app_reference.ROOT in json.dumps(observation.get("rendered")):
            return (
                f"{observation['step']} shows the original's internal file paths, which a rewrite "
                "must not copy. Replace it with a request step: that checks the status and the "
                "stored rows instead of the page"
            )
    return None


def _repeatable(runner, impl, journeys):
    """A journey whose second pass changes the data again: the durable write probe."""
    for journey in journeys:
        steps = [s for s in journey["steps"] if s["op"] != "reader"]
        again = [dict(s, id="again-" + s["id"]) for s in steps]
        run = runner.run(impl, journey, steps + again)
        if not _trouble(run):
            states = [s["state"] for s in run["states"]]
            if states[0] != states[len(steps)] != states[-1]:
                return journey["id"]
    return ""


# ---- Freezing ----------------------------------------------------------------------------

FROZEN = ("seed.json", "schema.sql", "baseline.sqlite")


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def freeze(flow, outcome, table):
    """Lock the surviving checks, data and start command before any code is written."""
    from .auto_app import plan

    job = flow.job
    home = flow.root / outcome["folder"]
    (home / "seed.json").write_text(json.dumps(outcome["seed"], indent=1), encoding="utf8")
    (home / "schema.sql").write_text(
        app_contract.schema_text(outcome["schema"]), encoding="utf8", newline="\n"
    )
    contract = {k: outcome[k] for k in ("seed", "journeys", "start")}
    contract["files"] = {n: _sha256(home / n) for n in FROZEN}
    raw = json.dumps(contract, indent=1).encode()
    (home / "contract.json").write_bytes(raw)
    selected = [j["id"] for j in outcome["journeys"]]
    # The controller's own copy of the original, with the launch the trial proved.
    reference = uid()
    shutil.copytree(flow.root / job["source_root"], flow.root / reference)
    (flow.root / reference / pj.MANIFEST).write_text(
        json.dumps(
            {
                "name": "original",
                "kind": "container",
                "entry": outcome["start"]["entry"],
                "journeys": selected,
                "start": outcome["start"],
            }
        ),
        encoding="utf8",
    )
    job["reference"] = reference
    job["app"] = {
        "folder": outcome["folder"],
        "digest": hashlib.sha256(raw).hexdigest(),
        "writes": outcome["writes"],
        "repeatable": outcome["repeatable"],
    }
    rules = pj.FrozenRules(app_contract.rules(outcome["journeys"]))
    job.update(obligations=selected, rules_digest=rules.digest, slice=0)
    job["gaps"].append("checks_proposed_by_agent")
    if outcome["unchecked"]:
        job["gaps"].append("routes_unchecked")
        job["unchecked_routes"] = outcome["unchecked"]
    # Fewer, larger slices pay for the analyst's corrections within the same start limit.
    job["slices"] = plan(rules, selected, table, 4, outcome["coverage"])
    flow.save(f"Froze {len(selected)} checks proven on the original", "app_scaffold")


def load(flow):
    """The frozen contract, refused if a single byte changed."""
    app = flow.job["app"]
    home = flow.root / app["folder"]
    raw = (home / "contract.json").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == app["digest"], "contract_changed")
    contract = json.loads(raw)
    for name, expected in contract["files"].items():
        require(_sha256(home / name) == expected, "contract_changed")
    return home, contract
