"""Web-app profile workflow: scaffold, plan, write, review and repair vertical slices.

Deterministic code controls execution. Agents only propose files or findings; the
controller derives structured patches, validates them externally and integrates them
with compare-and-swap against their base digest. Verifiers compare the candidate with
the pinned reference through frozen journeys; authors never see hidden evidence.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

from . import auto_agents, auto_app_views, auto_patch, auto_profiles, auto_roles
from . import repo_intake as intake
from .repo_planning import order_tasks
from .repo_profile import Work
from .repo_store import Denied, digest, require, uid
from .workload_env import clean_env

# A path starts with a slash: `app.get("env")` reads a setting.
ROUTE = re.compile(r"""\b(?:app|router)\.(get|post|put|patch|delete)\(\s*["'`](/[^"'`]*)["'`]""")
DATA_CODES = {"target_only", "migrated_only", "shared", "shared_schema", "invariant"}
# Installed-package failures the candidate caused. Anything else is infrastructure.
COLD_CODES = {
    "public_tests_failed",
    "empty_start_not_empty",
    "empty_start_startup_failed",
    "history_start_startup_failed",
    "import_failed",
    "import_mismatch",
    "history_mismatch",
    "journeys_failed",
    "restart_lost_write",
    "hidden_control_failed",
    "restore_mismatch",
    "write_after_restore_failed",
    "unresolved_dependency",
    "build_startup_failed",
}
STEPS = ("app_analyse", "app_scaffold", "app_slice", "app_integrate", "app_repair", "app_deliver")
CONTRACT = (
    "Flask 3.1 application in work/project. Start command: "
    "`python app.py --port PORT --db DB_PATH --seed SEED_JSON`. On first start with an empty "
    "database create the schema and load the seed file; its exact format is in "
    'reference/inputs/seed.json and each password_sha256 is sha256("bisim-pilot:" + '
    "password). Tests sign in only with the synthetic logins in reference/inputs/logins.json: "
    "copy that file to tests/logins.json and read every password from it, including the "
    'rejected one under "wrong". Never assign a password, token or secret literal to a '
    "variable or argument in code. Keep the same SQLite tables, columns "
    "and ids as the reference schema, including the next automatic id of each AUTOINCREMENT "
    "table after loading the seed, because an independent reader inspects the database "
    "file. Match the reference's public HTTP status codes, JSON bodies, redirects, cookies and "
    "rendered HTML text for every route listed in the slice. Use Jinja templates under "
    "templates/ and static files under static/. Keep tests under tests/ runnable with "
    "`python -m unittest discover -s tests -t .` without network access. Only these files "
    "are accepted, and anything else refuses the whole submission: *.py, requirements.txt, "
    "templates/*.html, static/ styles and images, tests/, schema.sql, migrations/*.sql and "
    "Markdown notes. Do not add pyproject.toml, setup files, lockfiles or configuration. "
    "Never hard-code secrets: read the session key from the APP_SECRET environment variable "
    "and fall back to secrets.token_hex(32) when it is unset."
)


def routes(source: Path):
    found = []
    for path in sorted(source.rglob("*")):
        if path.suffix not in (".js", ".mjs", ".cjs") or "node_modules" in path.parts:
            continue
        for method, route in ROUTE.findall(path.read_text(encoding="utf8", errors="replace")):
            found.append({"method": method.upper(), "path": route})
    return list({(r["method"], r["path"]): r for r in found}.values())


def _pattern(route):
    return re.compile("^" + re.sub(r":[A-Za-z_]\w*|\$\{[^}]*\}", "[^/]+", route) + "$")


def _touched(journey, table):
    """Routes a journey reaches, from its public steps only."""
    hits = set()
    for step in journey["steps"]:
        op = step["op"]
        method = step.get("method") or {"goto": "GET", "reload": "GET", "form": "POST"}.get(op)
        if op in ("login_api",):
            method, path = "POST", "/api/login"
        elif op == "login_form":
            method, path = "POST", "/login"
        else:
            path = step.get("path", "")
        path = path.split("?")[0]
        for route in table:
            if (method in (None, route["method"]) or op == "form") and _pattern(
                route["path"]
            ).match(path or "\0"):
                hits.add((route["method"], route["path"]))
    return sorted(hits)


@dataclass(frozen=True)
class Harness:
    """What the controller needs to run and compare one application. Frozen before authorship."""

    rules: object
    seed: Path
    servers: object
    reader: object
    observe: object
    # Only for agent-proposed applications.
    writes: tuple = ()
    repeatable: str = ""
    schema: str = ""
    inputs: dict = field(default_factory=dict)

    @property
    def proposed(self):
        return bool(self.inputs)


def harness(flow) -> Harness:
    from . import app_data
    from . import pilot_journeys as pj

    job = flow.job
    if not job.get("app"):
        return Harness(
            pj.FrozenRules(),
            pj.DEFAULT_SEED,
            lambda: nullcontext(pj.AppServer),
            pj.read_committed,
            app_data.observe,
        )
    from . import app_contract, app_proposal, app_reference

    home, contract = app_proposal.load(flow)
    journeys = contract["journeys"]
    schema = (home / "schema.sql").read_text(encoding="utf8")
    return Harness(
        pj.FrozenRules(app_contract.rules(journeys)),
        home / "seed.json",
        lambda: app_reference.servers(home / "baseline.sqlite"),
        app_data.read_tables,
        app_data.observe_tables,
        tuple(job["app"]["writes"]),
        job["app"]["repeatable"],
        schema,
        {
            "seed.json": json.dumps(contract["seed"], indent=1),
            "journeys.json": json.dumps(journeys, indent=1),
            "schema.sql": schema,
        },
    )


def is_pilot(source: Path):
    try:
        obligations(source)
    except Denied:
        return False
    return True


def obligations(source: Path):
    """The agreed obligation set. The bookmark pilot ships frozen J01-J10 rules."""
    from .pilot_journeys import FrozenRules

    manifest = source / "bisim-pilot.json"
    rules = FrozenRules()
    if manifest.is_file():
        wanted = json.loads(manifest.read_text(encoding="utf8")).get("journeys", [])
        if wanted and set(wanted) <= set(rules.journeys):
            return rules, list(wanted)
    raise Denied("obligations_required")


def plan(rules, selected, table, batches=5, coverage=None):
    """Group journeys into at most `batches` vertical slices, ordered by the planner.

    `coverage` holds the routes each journey was observed to reach on the original."""
    size = -(-len(selected) // batches)
    groups = [selected[i : i + size] for i in range(0, len(selected), size)]
    tasks, slices = [], []
    for number, group in enumerate(groups, 1):
        name = f"slice-{number}"
        touched = sorted(
            {
                tuple(r)
                for j in group
                for r in (coverage[j] if coverage else _touched(rules.journeys[j], table))
            }
        )
        tasks.append(
            Work(
                id=name,
                requires=[f"slice-{number - 1}"] if number > 1 else [],
                files=["app.py"],
                operations=[f"op-{j.lower()}" for j in group],
                context=", ".join(rules.journeys[j]["title"] for j in group),
            )
        )
        slices.append(
            {
                "id": name,
                "journeys": group,
                "routes": [{"method": m, "path": p} for m, p in touched],
                "goals": [rules.journeys[j]["title"] for j in group],
            }
        )
    operations = [SimpleNamespace(id=f"op-{j.lower()}", requires=[]) for j in selected]
    order = [t.id for t in order_tasks(tasks, operations)]
    return sorted(slices, key=lambda s: order.index(s["id"]))


def files(folder: Path):
    out = {}
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if path.is_file() and "__pycache__" not in rel.parts:
            out[rel.as_posix()] = path.read_bytes()
    return out


def prepare_reference(flow):
    """Separate dependency retrieval from execution: install into a controller copy."""
    job = flow.job
    if job.get("app"):
        from .app_proposal import image

        image(flow)  # A resumed job may have lost its image.
    if job.get("reference"):
        return flow.root / job["reference"]
    folder = uid()
    target = flow.root / folder
    shutil.copytree(flow.root / job["source_root"], target)
    if (target / "package.json").is_file() and not (target / "node_modules").exists():
        npm = shutil.which("npm")
        require(npm, "reference_dependencies_unavailable")
        # A disposable cache: nothing retrieved here enters the job record or the package.
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as cache:
            done = subprocess.run(
                [npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"],
                check=False,
                cwd=target,
                env=clean_env({"npm_config_cache": cache}),
                capture_output=True,
                timeout=300,
                stdin=subprocess.DEVNULL,
            )
        require(done.returncode == 0, "reference_dependencies_unavailable")
    job["reference"] = folder
    return target


def check(flow, journeys, *, candidate=None, label="compare"):
    """Run frozen journeys on the reference and a disposable copy of the candidate."""
    from . import pilot_journeys as pilot

    job = flow.job
    app = harness(flow)
    reference = prepare_reference(flow)
    evidence = flow.root / "evidence" / f"{label}-{uid()[:12]}"
    evidence.mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=flow.root) as folder:
        copy = Path(folder) / "candidate"
        shutil.copytree(candidate or flow.project(), copy)
        try:
            with app.servers() as factory:
                report = pilot.run_pilot(
                    reference,
                    copy,
                    evidence,
                    journeys=journeys,
                    mutants=False,
                    workers=2,
                    seed=app.seed,
                    reader=app.reader,
                    rules=app.rules,
                    server_factory=factory,
                )
        except pilot.RunError as error:
            return {
                "passed": False,
                "findings": [{"journey": "*", "rule": "startup", "detail": str(error)}],
                "journeys": {},
                "counts": {"matched": 0, "total": len(journeys)},
                "gaps": ["candidate_unbootable"],
            }
        trouble = None
        if any(
            (r["detail"] or {}).get("reason") == "execution_error"
            for r in report["journeys"].values()
        ):
            trouble = _startup_trouble(copy, app.seed, Path(folder))
    rows = report["journeys"]
    findings = [
        {"journey": j, "rule": r["rule"], "status": r["status"], "detail": r["detail"]}
        for j, r in sorted(rows.items())
        if r["status"] != "matched"
    ]
    if app.proposed:
        # Proposed checks are public: show the author both sides of the first difference.
        from .auto_agents_workspace import DENY

        for finding in findings:
            for side, text in report["excerpts"].get(finding["journey"], {}).items():
                finding[side] = re.sub(DENY, "[redacted]", text or "nothing")
    if trouble:
        # Agents can only fix what they can see: the candidate's own error, sanitized.
        for finding in findings:
            finding["error"] = trouble
    matched = sum(r["status"] == "matched" for r in rows.values())
    job.setdefault("rules_digest", report["rules_digest"])
    require(job["rules_digest"] == report["rules_digest"], "evidence_changed")
    return {
        "passed": not findings and matched == len(journeys),
        "findings": findings,
        "journeys": {j: r["status"] for j, r in rows.items()},
        "counts": {"matched": matched, "total": len(journeys)},
        "gaps": [] if report["coverage"]["full"] or len(journeys) < 10 else ["coverage_partial"],
    }


def _startup_trouble(project, seed, folder):
    """The last lines a candidate printed when it could not start on synthetic data."""
    from . import pilot_journeys as pj
    from .auto_agents_workspace import DENY

    work = folder / "startup"
    work.mkdir()
    server = pj.AppServer(pj.load_implementation(project), work / "db.sqlite", seed, work)
    try:
        server.start()
        return None
    except pj.RunError as error:
        text = server.log.read_text(encoding="utf8", errors="replace")
        lines = [x.strip() for x in text.splitlines() if x.strip()][-4:]
        return pj.sanitize(f"{error}: " + re.sub(DENY, "[redacted]", " | ".join(lines)), 500)
    finally:
        server.stop()


def view_of(flow, role, slice_, public=None, extra=None):
    """The role's view builder. `extra` replaces the frozen inputs before a contract exists."""
    from . import app_contract

    job = flow.job
    app = None if extra else harness(flow)
    contract, inputs = app_contract.CONTRACT, {}
    if app and app.proposed:
        # Small applications travel whole: agents need templates and styles, not only handlers.
        extra = auto_app_views.whole_source(flow.root / job["source_root"])[0]
        slice_ = dict(slice_, routes=[])
        inputs = app.inputs
    elif app:
        contract = CONTRACT
        inputs = {"seed.json": seed_text(), "logins.json": logins_text()}
    project = flow.project() if job.get("candidate") else None
    item = dict(
        slice_,
        base=job.get("candidate", {}).get("digest"),
        base_index=auto_patch.index(project) if project else {},
        accepted=job.get("accepted", []),
        tests=["python -m unittest discover -s tests -t ."],
        limits={"files": auto_patch.LIMITS["files"], "bytes": auto_patch.LIMITS["bytes"]},
        exit=["public journeys for this slice match", "own tests pass", "no other file changed"],
    )

    def build(view):
        auto_app_views.build(
            view,
            role,
            slice=item,
            source_root=flow.root / job["source_root"],
            project_dir=project,
            public_result=public,
            contract=contract,
            inputs=inputs,
            extra=extra,
        )

    return build


# Submission problems an agent can correct. Outages, limits and uncertain starts are not.
CORRECTABLE = ("Remove sensitive", "The agent did not submit", "Deletion requires")


def ask(flow, role, slice_, *, public=None, collect, purpose=None):
    """Run a role. A refused submission returns to the agent once, with the public reason.

    The refused start stays spent. The retry is one more counted start within the job limit."""
    job = flow.job
    purpose = purpose or role
    for retry in (False, True):
        begun = job["starts"]
        try:
            return flow.role(
                role,
                purpose=purpose,
                build=view_of(flow, role, slice_, public),
                collect=collect,
            )
        except (Denied, auto_agents.AgentError) as error:
            last = job["attempts"][-1] if job["attempts"] else {}
            refused = (
                job["starts"] > begun
                and last.get("outcome") == "complete"
                and last.get("rejected")
                and (isinstance(error, Denied) or str(error).startswith(CORRECTABLE))
            )
            if retry or not refused or job["starts"] >= job["intent"].get("limit", 0):
                raise
            spent = job.setdefault("extra", {})
            spent[purpose] = spent.get(purpose, 0) + 1
            detail = job.pop("rejected", {})
            public = dict(public or {})
            public["refused"] = {
                "reason": str(error),
                "paths": detail.get("paths", []),
                "instruction": "Your previous submission was refused as a whole and nothing was "
                "kept. Write it again and avoid this problem.",
            }
            flow.save("Returned the refusal to the " + role)


def integrate(flow, view):
    """Validate the author's files as a structured patch and apply it with CAS."""
    job = flow.job
    project = flow.project()
    base = job["candidate"]["digest"]
    before, after = files(project), files(view / "work/project")
    patch = auto_patch.derive(before, after, base)
    require(patch["edits"], "unchanged_candidate")
    scope = dict(auto_profiles.get("web-app")["scope"], deletions=[])
    try:
        current = auto_patch.integrate(project, [(patch, after)], scope=scope)
    except Denied as error:
        # Public diagnostics: the rejected names inside the candidate, never content.
        job["rejected"] = {
            "code": str(error),
            "paths": sorted(e["path"] for e in patch["edits"] if not _allowed(e, scope))[:20],
        }
        raise
    record = {"base": base, "result": current, "edits": len(patch["edits"]), "patch": digest(patch)}
    job.setdefault("patches", []).append(record)
    job["candidate"]["digest"] = current
    return record


def _allowed(edit, scope):
    import fnmatch

    try:
        found = auto_patch.kind(edit["path"])
    except Denied:
        return False
    return (
        found in scope["kinds"]
        and any(fnmatch.fnmatchcase(edit["path"], g) for g in scope["paths"])
        and edit["op"] == "write"
    )


def seed_text():
    from .pilot_journeys import DEFAULT_SEED

    return DEFAULT_SEED.read_text(encoding="utf8")


def logins_text():
    """Public synthetic sign-ins for the seed users (the pilot's own fixtures).

    Each seed hash is sha256("bisim-pilot:" + password); tests reuse these values instead
    of inventing credential literals."""
    users = json.loads(seed_text())["users"]
    logins = {u["username"]: u["username"] + "-pass" for u in users}
    logins["wrong"] = "wrong"  # the journeys' own rejected sign-in
    return json.dumps(logins, indent=1)


def findings_of(view):
    """Reviews are advisory. An unusable review is a recorded gap, never a verdict."""
    try:
        found = auto_roles.proposals(view)
    except (Denied, ValueError):
        return {"probes": [], "concerns": [], "unusable": True}
    # Keep only probes that are bounded JSON records (no floats, ASCII keys, shallow).
    kept = [p for p in found["probes"] if _canonical(p)]
    if len(kept) != len(found["probes"]):
        found.update(probes=kept, unusable=True)
    return found


def _canonical(value):
    try:
        digest(value)
    except (TypeError, ValueError):
        return False
    return True


# ---- Steps -------------------------------------------------------------------------------


def analyse(flow):
    job = flow.job
    source = flow.root / job["source_root"]
    table = routes(source)
    require(table, "no_routes_found")
    if not is_pilot(source):
        from .app_proposal import propose

        propose(flow, table)
        return
    rules, selected = obligations(source)
    job["obligations"] = selected
    # Unstable or unbootable references block authorship before any spend.
    reference = prepare_reference(flow)
    control = check(flow, selected, candidate=reference, label="reference")
    if not control["passed"]:
        job["result"] = control
        flow.block("The reference is unstable or does not start. Authorship is blocked.")
        return
    job["slices"] = plan(rules, selected, table, auto_profiles.get("web-app")["batches"])
    job["slice"] = 0
    whole = {"id": "application", "routes": table, "goals": ["Map the whole application"]}
    job["analysis"] = ask(flow, "analyst", whole, collect=findings_of)
    job["gaps"].extend(job["analysis"]["concerns"])
    flow.save("Planned the vertical slices", "app_scaffold")


def scaffold(flow):
    job = flow.job
    folder = uid()
    project = flow.root / folder
    if "target" in job["inputs"]:
        # Isolate a provided partial target on a copy. Its files must survive.
        shutil.copytree(flow.root / job["paths"]["target"], project)
    else:
        project.mkdir()
    app = harness(flow)
    auto_profiles.scaffold(
        project, journeys=job["obligations"], schema=app.schema if app.proposed else None
    )
    job["candidate"] = {"digest": intake.tree_digest(project), "folder": folder}
    job["build"] = auto_profiles.build_check(project)
    require(job["build"]["passed"], "scaffold_not_buildable")
    flow.save("Scaffolded an empty buildable destination")
    foundation = {
        "id": "foundation",
        "routes": [r for r in routes(flow.root / job["source_root"]) if r["path"] == "/api/me"],
        "goals": ["Create the schema, seed loading, sessions, layout and shared helpers"],
    }
    if app.proposed:
        foundation["goals"] = ["Create the schema, seed loading, layout and shared helpers"]
    ask(flow, "scaffold", foundation, collect=lambda v: integrate(flow, v))
    job["build"] = auto_profiles.build_check(flow.project())
    flow.save("Integrated the foundation", "app_slice")


def slice_step(flow):
    job = flow.job
    current = job["slices"][job["slice"]]
    ask(flow, "author", current, collect=lambda v: integrate(flow, v))
    job["build"] = auto_profiles.build_check(flow.project())
    result = check(flow, current["journeys"], label=current["id"])
    current["result"] = {k: result[k] for k in ("passed", "counts", "journeys")}
    flow.save("Checked " + current["id"])
    # A fresh reviewer challenges even a green slice. The first review covers scaffolding.
    public = {k: result[k] for k in ("findings", "counts", "journeys")}
    review = ask(flow, "reviewer", current, public=public, collect=findings_of)
    current["review"] = review
    job["gaps"].extend(review["concerns"] + (["review_unusable"] if review.get("unusable") else []))
    if result["passed"]:
        job.setdefault("accepted", []).append(current["id"])
    job["slice"] += 1
    flow.save(
        "Reviewed " + current["id"],
        "app_slice" if job["slice"] < len(job["slices"]) else "app_integrate",
    )


def _record(flow, result):
    job = flow.job
    if job.get("findings"):
        job.setdefault("prior_findings", []).append(job["findings"])
    job.update(result=result, findings=result["findings"], counts=result["counts"])


def integrate_step(flow):
    job = flow.job
    result = check(flow, job["obligations"], label="integration")
    _record(flow, result)
    whole = {"id": "integration", "routes": routes(flow.root / job["source_root"])}
    public = {k: result[k] for k in ("findings", "counts", "journeys")}
    review = ask(flow, "integrator", whole, public=public, collect=findings_of)
    job["integration_review"] = review
    job["gaps"].extend(review["concerns"])
    _next(flow, "Integrated and reviewed every slice")


def _next(flow, message):
    job = flow.job
    if job["result"]["passed"]:
        flow.save(message, "app_deliver")
        return
    failure = digest(job["findings"])
    # A repair needs its review: never start one that the remaining starts cannot finish.
    short = job["starts"] + 2 > job["intent"].get("limit", 17)
    if job.get("repairs", 0) >= 2 or job.get("last_failure") == failure or short:
        job["reason"] = "No further safe repair within the approved scope."
        job["exhausted"] = True
        flow.save(job["reason"], state="difference")
        return
    job["last_failure"] = failure
    flow.save(message, "app_repair")


def repair_step(flow):
    job = flow.job
    failing = sorted({f["journey"] for f in job["findings"] if f["journey"] != "*"})
    failing = failing or job["obligations"]
    # Reproduce proposed defects before repair. A defect that vanishes is unstable.
    if any(f["rule"] in DATA_CODES for f in job["findings"]):
        report = data_check(flow)
        bad = {j: v["code"] for j, v in report["journeys"].items() if v["code"] != "matched"}
        again = {
            "passed": report["ok"],
            "findings": _data_findings(flow, report),
            "counts": {
                "matched": len(report["journeys"]) - len(bad),
                "total": len(report["journeys"]),
            },
            "journeys": {j: v["code"] for j, v in report["journeys"].items()},
        }
    elif any(f["rule"] in COLD_CODES for f in job["findings"]):
        installed = _install(flow)
        again = dict(job["result"], passed=installed["passed"], findings=installed["findings"])
        require(installed["passed"] or again["findings"], "cold_install_failed")
    else:
        again = check(flow, failing, label="reproduce")
    if again["passed"]:
        flow.block("The reported difference did not reproduce. Resolve instability first.")
        return
    repair = {
        "id": f"repair-{job.get('repairs', 0) + 1}",
        "journeys": failing,
        "routes": routes(flow.root / job["source_root"]),
        "goals": ["Correct every public failure without weakening earlier checks"],
    }
    public = {k: again[k] for k in ("findings", "counts", "journeys")}
    ask(flow, "repair", repair, public=public, collect=lambda v: integrate(flow, v))
    result = check(flow, job["obligations"], label="repaired")
    # A repair never weakens prior evidence: every previously matched journey still matches.
    before = job["result"]["journeys"]
    regressed = [
        j for j, s in before.items() if s == "matched" and result["journeys"].get(j) != "matched"
    ]
    if regressed:
        result["findings"] += [
            {
                "journey": j,
                "rule": "regression",
                "status": "different",
                "detail": "previously matched",
            }
            for j in regressed
        ]
        result["passed"] = False
    _record(flow, result)
    public = {k: result[k] for k in ("findings", "counts", "journeys")}
    review = ask(
        flow, "reviewer", repair, public=public, purpose="repair_review", collect=findings_of
    )
    job["gaps"].extend(review["concerns"])
    _next(flow, "Repaired and reviewed")


def data_check(flow):
    """R1, R2, T and M: two references, a seeded target and a migrated target."""
    from . import app_data

    job = flow.job
    evidence = flow.root / "evidence" / f"data-{uid()[:12]}"
    evidence.mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=flow.root) as folder:
        copy = Path(folder) / "candidate"
        shutil.copytree(flow.project(), copy)
        app = harness(flow)
        reference = prepare_reference(flow)
        with app.servers() as factory:
            report = app_data.four_way(
                reference,
                copy,
                evidence,
                journeys=job["obligations"],
                workers=2,
                seed=app.seed,
                rules=app.rules,
                reader=app.reader,
                observer=app.observe,
                server_factory=factory,
            )
    return report


def _data_findings(flow, report):
    """Say where each data difference starts, so a repair never has to guess."""
    from .auto_agents_workspace import DENY

    proposed, findings = harness(flow).proposed, []
    for journey, verdict in sorted(report["journeys"].items()):
        if verdict["code"] == "matched":
            continue
        finding = {
            "journey": journey,
            "rule": verdict["code"],
            "status": "different",
            "detail": verdict.get("route", ""),
        }
        first = verdict.get("T") or verdict.get("M")
        if first:
            finding["where"] = {k: first.get(k) for k in ("via", "step", "path")}
            # Rows at the start come from the public seed. Later ones stay withheld unless the
            # checks themselves are public.
            if first["via"] == "state" and (proposed or first["step"] == "start"):
                for side in ("expected", "actual"):
                    text = first.get(side) or "nothing"
                    finding[side] = re.sub(DENY, "[redacted]", text)
        findings.append(finding)
    return findings


def deliver(flow):
    """Data checks, packaging and cold installation, then a receipt."""
    job = flow.job
    require(job["result"]["passed"] and not job["findings"], "incomplete_comparison")
    if "data" not in job:
        report = data_check(flow)
        job["data"] = {k: report[k] for k in ("codes", "ok", "blocked")}
        if report["blocked"]:
            flow.block("A reference or reader failed. Data verification is incomplete.")
            return
        if not report["ok"]:
            # T-only, M-only and shared failures become public findings for repair.
            result = dict(job["result"], passed=False, findings=_data_findings(flow, report))
            _record(flow, result)
            job.pop("data")
            _next(flow, "Data verification found differences")
            return
        flow.save("Verified seeded and migrated data")
    require(not flow.conflicted(), "conflicting_observation")
    job["gaps"] = list(dict.fromkeys(job["gaps"]))
    receipt = {
        "schema": "release-receipt/v1",
        "profile": "web-app",
        "registry": auto_profiles.VERSION,
        "source": job["inputs"]["source"]["pin"],
        "target": job["candidate"]["digest"],
        "rules": job["rules_digest"],
        "contract": digest([job["rules_digest"], job["obligations"]]),
        "attempts": digest(job["attempts"]),
        "decision": digest(job["result"]),
        "counts": job["counts"],
        "limitations": job["gaps"],
        "audit": job["events"][-1]["chain"],
        "revoked": False,
        "project_verified": False,
        "supersedes": [],
    }
    delivered = None
    if job["intent"]["export"]:
        installed = _install(flow)
        if installed["findings"]:
            job.pop("data")  # A repair changes the candidate: verify its data again.
            _record(flow, dict(job["result"], passed=False, findings=installed["findings"]))
            _next(flow, "The installed package failed its proof")
            return
        require(installed["passed"], "cold_install_failed")
        delivered = _publish(flow, installed)
    if delivered:
        receipt.update(delivered["receipt"])
    job["receipt"] = receipt
    job["app_receipt"] = True
    if job.get("app"):
        from .app_reference import remove_image

        remove_image("bisim-ref:" + job["id"])  # Blocked jobs keep theirs for a resume.
    state = "verified" if delivered else "matched"
    flow.save(
        "Installed and verified the exact package" if delivered else "Matched every journey",
        state=state,
    )


def _notices(flow):
    """The original's own license texts travel with the rewrite."""
    if not flow.job.get("app"):
        return ()
    source = flow.root / flow.job["source_root"]
    names = [n for n in flow.job["inputs"]["source"]["notices"] if "/" not in n]
    return [(n, (source / n).read_bytes()) for n in names]


def _install(flow):
    """Sign the exact bundle and prove it on a machine without the source.

    Failures the candidate caused become public findings for repair, never hidden inputs."""
    from . import app_package

    out = flow.root / uid()
    out.mkdir()
    # Build from a disposable copy: delivery must never write into the attested candidate.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as copy:
        source = Path(copy) / "project"
        shutil.copytree(flow.project(), source, ignore=shutil.ignore_patterns("__pycache__"))
        app = harness(flow)
        try:
            bundle, manifest = app_package.build(
                source, out, seed=app.seed, notices=_notices(flow), proposed=app.proposed
            )
        except app_package.PackageError as error:
            if error.code not in COLD_CODES:
                raise
            return {"passed": False, "findings": [_cold_finding(error.code, error.detail)]}
    report = app_package.cold_install(
        bundle,
        manifest,
        flow.root / "evidence" / "cold",
        reference_dir=prepare_reference(flow),
        seed=app.seed,
        app=app if app.proposed else None,
    )
    flow.job["cold_install"] = {k: report[k] for k in ("status", "gaps", "summary")}
    findings = []
    if report["failure"] in COLD_CODES:
        phase = next(p for p in report["phases"] if p["status"] == "fail")
        failed = [c["control"] for c in phase.get("controls", []) if not c["ok"]]
        failed += [j for j, r in phase.get("journeys", {}).items() if r["status"] != "matched"]
        findings = [_cold_finding(report["failure"], phase.get("detail", ""), failed)]
    return {
        "passed": report["passed"],
        "findings": findings,
        "report": report,
        "bundle": bundle,
        "manifest": manifest,
    }


def _cold_finding(code, detail="", journeys=()):
    from .pilot_journeys import sanitize

    hint = {
        "hidden_control_failed": "The same journeys fail with other input text. Never depend on "
        "the example values.",
        "public_tests_failed": "A package test that starts the application with an empty seed "
        "{} failed.",
    }.get(code, "The installed package failed this check.")
    return {
        "journey": "*",
        "rule": code,
        "status": "different",
        "detail": {"hint": hint, "journeys": list(journeys), "message": sanitize(detail, 200)},
    }


def _publish(flow, installed):
    """Keep only the exact bytes that passed."""
    report, manifest = installed["report"], installed["manifest"]
    raw = Path(installed["bundle"]).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == report["bundle_sha256"], "delivery_changed")
    temp = flow.root / uid()
    temp.write_bytes(raw)
    temp.replace(flow.root / "delivery.zip")
    return {
        "receipt": {
            "artifact_digest": report["bundle_sha256"],
            "install": report["summary"],
            "signing_key": manifest["signing"]["keyid"],
            "accepted_by": "policy",
        }
    }


def steps(flow):
    return {
        "app_analyse": lambda: analyse(flow),
        "app_scaffold": lambda: scaffold(flow),
        "app_slice": lambda: slice_step(flow),
        "app_integrate": lambda: integrate_step(flow),
        "app_repair": lambda: repair_step(flow),
        "app_deliver": lambda: deliver(flow),
    }
