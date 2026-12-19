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
from pathlib import Path
from types import SimpleNamespace

from . import auto_app_views, auto_patch, auto_profiles, auto_roles
from . import repo_intake as intake
from .repo_planning import order_tasks
from .repo_profile import Work
from .repo_store import Denied, digest, require, uid
from .workload_env import clean_env

ROUTE = re.compile(r"""\b(?:app|router)\.(get|post|put|patch|delete)\(\s*["'`]([^"'`]+)["'`]""")
DATA_CODES = {"target_only", "migrated_only", "shared", "shared_schema", "invariant"}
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
    "and ids as the reference schema because an independent reader inspects the database "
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


def plan(rules, selected, table, batches=5):
    """Group journeys into at most `batches` vertical slices, ordered by the planner."""
    size = -(-len(selected) // batches)
    groups = [selected[i : i + size] for i in range(0, len(selected), size)]
    tasks, slices = [], []
    for number, group in enumerate(groups, 1):
        name = f"slice-{number}"
        touched = sorted({r for j in group for r in _touched(rules.journeys[j], table)})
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
    reference = prepare_reference(flow)
    evidence = flow.root / "evidence" / f"{label}-{uid()[:12]}"
    evidence.mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=flow.root) as folder:
        copy = Path(folder) / "candidate"
        shutil.copytree(candidate or flow.project(), copy)
        try:
            report = pilot.run_pilot(
                reference, copy, evidence, journeys=journeys, mutants=False, workers=2
            )
        except pilot.RunError as error:
            return {
                "passed": False,
                "findings": [{"journey": "*", "rule": "startup", "detail": str(error)}],
                "journeys": {},
                "counts": {"matched": 0, "total": len(journeys)},
                "gaps": ["candidate_unbootable"],
            }
    rows = report["journeys"]
    findings = [
        {"journey": j, "rule": r["rule"], "status": r["status"], "detail": r["detail"]}
        for j, r in sorted(rows.items())
        if r["status"] != "matched"
    ]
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


def _view(flow, role, slice_, public=None):
    job = flow.job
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
            contract=CONTRACT,
            inputs={"seed.json": seed_text(), "logins.json": logins_text()},
        )

    return build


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
    rules, selected = obligations(source)
    table = routes(source)
    require(table, "no_routes_found")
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
    job["analysis"] = flow.role("analyst", build=_view(flow, "analyst", whole), collect=findings_of)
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
    auto_profiles.scaffold(project, journeys=job["obligations"])
    job["candidate"] = {"digest": intake.tree_digest(project), "folder": folder}
    job["build"] = auto_profiles.build_check(project)
    require(job["build"]["passed"], "scaffold_not_buildable")
    flow.save("Scaffolded an empty buildable destination")
    foundation = {
        "id": "foundation",
        "routes": [r for r in routes(flow.root / job["source_root"]) if r["path"] == "/api/me"],
        "goals": ["Create the schema, seed loading, sessions, layout and shared helpers"],
    }
    flow.role(
        "scaffold", build=_view(flow, "scaffold", foundation), collect=lambda v: integrate(flow, v)
    )
    job["build"] = auto_profiles.build_check(flow.project())
    flow.save("Integrated the foundation", "app_slice")


def slice_step(flow):
    job = flow.job
    current = job["slices"][job["slice"]]
    flow.role("author", build=_view(flow, "author", current), collect=lambda v: integrate(flow, v))
    job["build"] = auto_profiles.build_check(flow.project())
    result = check(flow, current["journeys"], label=current["id"])
    current["result"] = {k: result[k] for k in ("passed", "counts", "journeys")}
    flow.save("Checked " + current["id"])
    # A fresh reviewer challenges even a green slice. The first review covers scaffolding.
    public = {k: result[k] for k in ("findings", "counts", "journeys")}
    review = flow.role(
        "reviewer", build=_view(flow, "reviewer", current, public), collect=findings_of
    )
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
    review = flow.role(
        "integrator", build=_view(flow, "integrator", whole, public), collect=findings_of
    )
    job["integration_review"] = review
    job["gaps"].extend(review["concerns"])
    _next(flow, "Integrated and reviewed every slice")


def _next(flow, message):
    job = flow.job
    if job["result"]["passed"]:
        flow.save(message, "app_deliver")
        return
    failure = digest(job["findings"])
    if job.get("repairs", 0) >= 2 or job.get("last_failure") == failure:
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
            "findings": [{"journey": j, "rule": c, "status": "different"} for j, c in bad.items()],
            "counts": {
                "matched": len(report["journeys"]) - len(bad),
                "total": len(report["journeys"]),
            },
            "journeys": {j: v["code"] for j, v in report["journeys"].items()},
        }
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
    flow.role(
        "repair", build=_view(flow, "repair", repair, public), collect=lambda v: integrate(flow, v)
    )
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
    review = flow.role(
        "reviewer",
        purpose="repair_review",
        build=_view(flow, "reviewer", repair, public),
        collect=findings_of,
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
        report = app_data.four_way(
            prepare_reference(flow), copy, evidence, journeys=job["obligations"], workers=2
        )
    return report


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
            findings = [
                {
                    "journey": j,
                    "rule": v["code"],
                    "status": "different",
                    "detail": v.get("route", ""),
                }
                for j, v in sorted(report["journeys"].items())
                if v["code"] != "matched"
            ]
            result = dict(job["result"], passed=False, findings=findings)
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
    delivered = _package(flow) if job["intent"]["export"] else None
    if delivered:
        receipt.update(delivered["receipt"])
    job["receipt"] = receipt
    job["app_receipt"] = True
    state = "verified" if delivered else "matched"
    flow.save(
        "Installed and verified the exact package" if delivered else "Matched every journey",
        state=state,
    )


def _package(flow):
    """Sign the exact bundle, install it cold without source and keep only verified bytes."""
    from . import app_package

    out = flow.root / uid()
    out.mkdir()
    # Build from a disposable copy: delivery must never write into the attested candidate.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as copy:
        source = Path(copy) / "project"
        shutil.copytree(flow.project(), source, ignore=shutil.ignore_patterns("__pycache__"))
        bundle, manifest = app_package.build(source, out, seed=app_package.DEFAULT_SEED)
    report = app_package.cold_install(
        bundle,
        manifest,
        flow.root / "evidence" / "cold",
        reference_dir=prepare_reference(flow),
    )
    flow.job["cold_install"] = {k: report[k] for k in ("status", "gaps", "summary")}
    require(report["passed"], "cold_install_failed")
    raw = Path(bundle).read_bytes()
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
