"""Fenced effects and immutable checkpoint validation for autonomous jobs."""

import hashlib
import json
import secrets
import sqlite3
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path

from . import auto_agents, auto_app, auto_inventory, auto_profiles, auto_roles
from . import repo_intake as intake
from .auto_jobs import LEASE, LIMIT, REPAIRS, authority, enabled, event, receipt_id
from .auto_library import Library
from .repo_profile import engine
from .repo_store import Denied, digest, require, uid


def integrity(root, j):
    require(j["grants"][-1] == digest(j["intent"]), "grant_changed")
    require(j["engine"] == engine(), "controller_changed")
    for side, record in j.get("inputs", {}).items():
        require(intake.tree_digest(root / j["paths"][side]) == record["digest"], "input_changed")
    if "candidate" in j:
        c = j["candidate"]
        require(intake.tree_digest(root / c["folder"]) == c["digest"], "candidate_changed")
    if "ledger" in j:
        ledger = j["ledger"]
        require(
            digest({k: v for k, v in ledger.items() if k != "contract_digest"})
            == ledger["contract_digest"],
            "evidence_changed",
        )
    if "receipt" in j:
        r = j["receipt"]
        require(receipt_id(r) not in j.get("revocations", []), "receipt_revoked")
        if r.get("profile") == "web-app":
            require(
                r["target"] == j["candidate"]["digest"]
                and r["decision"] == digest(j["result"])
                and r["attempts"] == digest(j["attempts"])
                and r["rules"] == j["rules_digest"]
                and not r["revoked"],
                "receipt_changed",
            )
            return
        require(
            r["contract"] == digest(j["ledger"])
            and r["target"] == j["candidate"]["digest"]
            and r["decision"] == digest(j["result"])
            and r["attempts"] == digest(j["attempts"])
            and not r["revoked"],
            "receipt_changed",
        )
        # Legacy installation receipts did not bind their original challenge set.
        require(
            "artifact_digest" not in r or r.get("challenges") == digest(j.get("challenges")),
            "fresh_proof_required",
        )


FALLBACK = {"scaffold": "author", "repair": "author", "integrator": "reviewer"}


def role_setting(settings, role):
    """Older catalogs resolve three roles. New roles inherit their closest equivalent."""
    roles = settings["roles"]
    return roles.get(role) or roles[FALLBACK[role]]


def release(job, attempt):
    """Return a reservation only with proof that it was never dispatched."""
    require(attempt["outcome"] == "reserved", "uncertain_dispatch")
    attempt.update(outcome="released", released=int(time.time()))
    job["starts"] -= 1
    job["author_starts"] -= int(attempt["role"] == "author")
    job["repairs"] = job.get("repairs", 0) - int(attempt.get("repair", False))


class Workflow:
    def __init__(self, store, job, *, connected=lambda: True, policy=None):
        self.connected = connected
        self.policy = policy
        self.batch = uid()
        self.job = job
        self.store = store
        self.root = store.folder(job["id"])
        self.lease = job["lease"]
        self.lock = threading.Lock()
        self.library = None

    def live(self, j, now):
        return (
            j.get("lease") == self.lease
            and self.connected()
            and now < j["lease_until"]
            and now < j["expires"]
            and (j["mode"] == "inspect" or enabled())
        )

    def cancelled(self):
        current = self.store.read(self.job["id"])
        if not self.live(current, time.time()):
            return True
        # Every effect asks this first: stale authority raises before any work.
        require(current["generation"] == self.job["generation"], "generation_changed")
        authority(current, self.policy)
        return False

    def renew(self):
        with self.lock, self.store.transaction() as tx:
            current = tx.get(self.job["id"])
            if not self.live(current, tx.now):
                return False
            current["lease_until"] = tx.now + LEASE
            tx.save(current, "heartbeat", "worker")
            self.job.update(version=current["version"], lease_until=current["lease_until"])
            return True

    def save(self, message, step=None, *, state=None):
        with self.lock, self.store.transaction() as tx:
            job = self.job
            require(self.live(tx.get(job["id"]), tx.now), "lease_lost")
            if step:
                job["step"] = step
            job["lease_until"] = tx.now + LEASE
            if state:
                job["lease"] = None
            event(job, message, state)
            tx.save(job, "transition", "worker")

    def block(self, reason):
        with self.lock, self.store.transaction() as tx:
            job = tx.get(self.job["id"])
            if job.get("lease") != self.lease:
                return
            job.update(lease=None, reason=reason)
            # Drain to a per-worker barrier: later writes from this lease are ineligible.
            tx.db.execute(
                "INSERT INTO automatic_outbox_v1(job,kind,body) VALUES(?,?,?)",
                (job["id"], "barrier", json.dumps([self.lease, job["generation"]])),
            )
            state = "difference" if job.get("findings") else "blocked"
            if tx.now >= job["expires"]:
                state = "expired"
            event(job, reason, state)
            tx.save(job, "interrupted", "worker")

    def observed(self, reading):
        """Journal one completed observation before the worker acknowledges it."""
        job = self.job
        reading.update(candidate=job.get("candidate", {}).get("digest"), batch=self.batch)
        key = (
            job["id"],
            job["grants"][-1],
            reading["case"],
            reading["side"],
            str(reading.get("generation")),
            job["generation"],
        )
        payload = reading["result"]
        with closing(sqlite3.connect(self.store.registry.path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT json_extract(body,'$.lease'),json_extract(body,'$.lease_until') FROM repo_records WHERE id=?",
                (job["id"],),
            ).fetchone()
            if not row:
                return
            prior = db.execute(
                """SELECT digest FROM automatic_observations_v1 WHERE job=? AND revision=?
                   AND case_id=? AND side=? AND repetition=? AND attempt=?""",
                key,
            ).fetchone()
            if prior:
                if prior[0] != payload:
                    # Conflicting payloads for one fact block every later decision.
                    db.execute(
                        "INSERT INTO automatic_outbox_v1(job,kind,body) VALUES(?,?,?)",
                        (job["id"], "conflict", json.dumps(key[2:])),
                    )
                return
            # Late writes from a stale lease are quarantined, never eligible.
            eligible = row[0] == self.lease and reading["at_ms"] < 1000 * min(
                row[1], job["expires"]
            )
            db.execute(
                "INSERT INTO automatic_observations_v1 VALUES(?,?,?,?,?,?,?,?)",
                (*key, payload, eligible),
            )
            db.execute(
                "INSERT INTO automatic_readings_v1 VALUES(?,?,?,?,?)",
                (job["id"], job["generation"], reading["at_ms"], eligible, json.dumps(reading)),
            )
            db.execute(
                "INSERT INTO automatic_outbox_v1(job,kind,body) VALUES(?,?,?)",
                (job["id"], "observation" if eligible else "quarantined", json.dumps(key[2:])),
            )
        job["observations"] += int(eligible)

    def conflicted(self):
        with self.store.transaction() as tx:
            return bool(
                tx.db.execute(
                    "SELECT 1 FROM automatic_outbox_v1 WHERE job=? AND kind='conflict'",
                    (self.job["id"],),
                ).fetchone()
            )

    def execute(self):
        job = self.job
        self.root.mkdir(mode=0o700, exist_ok=True)
        job.setdefault("engine", engine())
        steps = {
            "pin": self.pin,
            "prepare": self.prepare,
            "analyse": self.analyse,
            "capture": self.capture,
            "author": self.author,
            "compare": self.compare,
            "review": self.review,
            "strengthen": self.strengthen,
            "release": self.release,
            "cases": self.cases,
            **auto_app.steps(self),
        }
        while job["state"] == "running":
            require(not self.cancelled(), "cancelled")
            integrity(self.root, job)
            steps[job["step"]]()

    def pin(self):
        job = self.job
        inputs = job.setdefault("inputs", {})
        paths = job.setdefault("paths", {})
        for side in ("source", "target"):
            value = job["intent"].get(side)
            if not value or side in inputs:
                continue
            self.save("Pinning the " + side + " snapshot")
            paths[side] = uid()
            inputs[side] = intake.snapshot(value, self.root / paths[side], fetch=True)
            self.save("Pinned the " + side + " snapshot")
        report = auto_inventory.inventory({k: self.root / v for k, v in paths.items()}, inputs)
        try:
            # Shown before Start so every interface can bind the same profile and budget.
            report["profile"] = auto_profiles.detect(report["graph"][0])
        except (Denied, IndexError, KeyError):
            report["profile"] = None
        job.update(inventory=report, source_root=paths["source"], gaps=list(report["gaps"]))
        if "target" in inputs:
            job["candidate"] = {"digest": inputs["target"]["digest"], "folder": paths["target"]}
        if job["mode"] == "inspect":
            self.save("Inspected the repository without running code", state="inspected")
            return
        self.save("Checking runtime and dependency requirements", "prepare")

    def prepare(self):
        job = self.job
        authority(job, self.policy)
        if not job["language"]:
            target = job["inputs"]["target"]
            job["language"] = (
                "python"
                if any(f["path"] == "rewrite/__init__.py" for f in target["files"])
                else next(
                    (c["language"] for c in target["components"] if c.get("entrypoint")), "unknown"
                )
            )
        nodes = job["inventory"]["graph"]
        if job["mode"] == "compare" and (
            not nodes or nodes[0]["shape"] != "library" or nodes[0]["language"] != "javascript"
        ):
            from .auto_operations import compare

            return compare(self)
        chosen = auto_inventory.selected(job["inputs"]["source"], job["inventory"])
        try:
            found = auto_profiles.detect(nodes[0])
        except Denied:
            found = None
        # Start binds the displayed profile and its budget. A different detection pauses.
        if found != job["intent"].get("profile", "typed-library"):
            # Metadata-only (hosted) inspection cannot see the profile. Pause for review.
            job["detected_profile"] = found
            job["reason"] = "A different profile and budget apply. Review them and resume."
            self.save(job["reason"], state="blocked")
            return
        if found == "web-app":
            require(chosen["root"] == ".", "select_application_subtree")
            require(job["language"] == "python", "unsupported_destination")
            job["profile"] = "web-app"
            job["gaps"].append("inventory_not_independently_reconciled")
            self.save("Identified the web application profile", "app_analyse")
            return
        require(
            chosen["architecture"] == "library" and chosen["language"] == "javascript",
            "automatic_rewrite_requires_supported_library",
        )
        require(chosen["root"] == ".", "select_library_subtree")
        job["profile"] = "typed-library"
        job["discovery"] = self.adapter().discover()
        job["gaps"].extend(["upstream_tests_not_run", "inventory_not_independently_reconciled"])
        if job["inventory"]["components"] > 1:
            job["gaps"].append("other_components_unverified")
        self.save(
            "Identified the public library contract",
            "analyse" if job["mode"] == "migrate" else "capture",
        )

    def adapter(self):
        job = self.job
        if not self.library:
            self.library = Library(
                self.root / job["source_root"],
                job["language"],
                desktop=job["intent"]["runner"] == "desktop",
                cancel=self.cancelled,
                observed=self.observed,
            )
        return self.library

    def role(self, role, *, purpose=None, build=None, collect=None):
        job = self.job
        purpose = purpose or role
        require(job["mode"] == "migrate" and not job["intent"]["local"], "public_material_only")
        require(
            job["starts"] < job["intent"].get("limit", LIMIT)
            and not any(a["outcome"] in ("reserved", "dispatched") for a in job["attempts"]),
            "reconcile_prior_start",
        )
        budget = auto_profiles.PROFILES.get(job.get("profile"), {}).get("budget")
        if budget:
            # Reserve atomically within the role, lineage and repair limits.
            used = sum(
                a.get("purpose", a["role"]) == purpose and a["outcome"] != "released"
                for a in job["attempts"]
            )
            require(used < budget.get(purpose, 0), "role_limit")
        if build:
            plan = {"profile": job.get("profile"), "purpose": purpose}
        else:
            plan = self.adapter().contract(job["ledger"]) if "ledger" in job else job["discovery"]
        settings = job["intent"]["settings"]
        with tempfile.TemporaryDirectory(dir=self.root) as folder:
            view = Path(folder)
            if build:
                build(view)
            else:
                auto_roles.build(view, role, self.root, job, plan)
            # Reject disallowed material before reserving or contacting a client.
            auto_agents.rooms.projection(view)
            material = intake.tree_digest(view)
            number = job["starts"] + 1
            attempt = {
                "role": role,
                "ordinal": number,
                "parent": job["attempts"][-1]["id"] if number > 1 else None,
                "input": material,
                "generation": job["generation"],
                "started": int(time.time()),
                "contract": digest(job.get("ledger", plan)),
                "outcome": "reserved",
                "purpose": purpose,
                "provider": role_setting(settings, role)["provider"],
                "policy": job["grants"][-1],
            }
            attempt["id"] = digest([job["id"], role, attempt["contract"], material, number])
            # A redelivered or duplicated dispatch never starts the same attempt twice.
            require(
                not any(
                    a["id"] == attempt["id"] and a["outcome"] != "released" for a in job["attempts"]
                ),
                "duplicate_dispatch",
            )
            repair = (role == "author" and bool(job.get("candidate")) and not build) or (
                role == "repair"
            )
            require(not repair or job.get("repairs", 0) < REPAIRS, "repair_limit")
            attempt["repair"] = repair
            job["attempts"].append(attempt)
            job["starts"] = number
            job["author_starts"] += int(role == "author")
            job["repairs"] = job.get("repairs", 0) + int(repair)
            self.save("Reserving the " + role)
            require(not self.cancelled(), "cancelled")
            # Refresh the catalog before launch. A change releases this reservation:
            # it was durably recorded as not dispatched, so no provider call exists.
            requested = {
                name: item.get("requested", {}) for name, item in settings["roles"].items()
            }
            try:
                fresh = auto_agents.resolve(
                    {"catalog_revision": settings.get("catalog_revision"), "roles": requested}
                )
            except auto_agents.AgentError:
                fresh = None
            if fresh != settings:
                release(job, attempt)
                job["reason"] = "The model catalog changed before launch. Review and resume."
                self.save(job["reason"], state="blocked")
                raise Denied("catalog_changed")
            attempt.update(outcome="dispatched", dispatched=int(time.time()))
            self.save("Starting the " + role)
            try:
                telemetry = auto_agents.launch(
                    role,
                    settings,
                    view,
                    # Web slices at higher efforts need the build allowance.
                    timeout=min(
                        900 if build or job.get("profile") == "web-app" else 300,
                        max(1, int(job["expires"] - time.time())),
                    ),
                    cancelled=self.cancelled,
                    attempt=attempt["id"],
                )
            except auto_agents.AgentError as error:
                # Durable local evidence decides: a finished client spent the start.
                state = auto_agents.reconcile(attempt)
                if state == "sent":
                    attempt.update(outcome="complete", rejected=str(error)[:200])
                    attempt["ended"] = int(time.time())
                    self.save("Refused the " + role + " output")
                raise
            try:
                if collect:
                    result = collect(view)
                elif role == "author":
                    result = self.submit(view / "work/project")
                else:
                    result = auto_roles.proposals(view)
            except Exception as error:
                # The client finished: the start is spent, never uncertain. Record the refusal.
                code = str(error) if isinstance(error, Denied) else type(error).__name__
                attempt.update(telemetry, outcome="complete", rejected=code, ended=int(time.time()))
                self.save("Refused the " + role + " output")
                raise
            attempt.update(
                telemetry, outcome="complete", result=digest(result), ended=int(time.time())
            )
            return result

    def submit(self, project):
        job = self.job

        def index(folder):
            tree = intake._Tree(None)
            intake._scan(folder, tree)
            require(len(tree.rows) <= 512 and tree.total <= 524288, "candidate_too_large")
            return {k: v["sha256"] for k, v in tree.rows.items()}

        before = index(self.project()) if job.get("candidate") else {}
        after = index(project)
        require(after and all(not intake._exclude(p) for p in after), "invalid_candidate")
        if "target" in job["inputs"]:
            initial = job["inputs"]["target"]
            require(all(f["path"] in after for f in initial["files"]), "deletion_not_authorized")
            require(all(after[p] == before[p] for p in initial["notices"]), "protected_notice")
        changes = [
            {"path": p, "preimage": before.get(p), "result": after.get(p)}
            for p in sorted(before.keys() | after.keys())
            if before.get(p) != after.get(p)
        ]
        job["changes"] = {"files": len(changes), "digest": digest(changes)}
        job.setdefault("diffs", []).append(changes)
        pin = intake.tree_digest(project)
        location = uid()
        project.rename(self.root / location)
        return {"digest": pin, "folder": location}

    def project(self):
        return self.root / self.job["candidate"]["folder"]

    def analyse(self):
        job = self.job
        require(self.adapter().runner_digest, "runner_required")
        job["analysis"] = self.role("analyst")
        job["gaps"].extend(job["analysis"]["concerns"])
        self.save("Capturing two independent reference generations", "capture")

    def capture(self):
        job = self.job
        job["ledger"] = self.adapter().capture(
            secrets.token_hex(32), job.get("analysis", {}).get("probes", [])
        )
        job["counts"] = job["ledger"]["counts"]
        self.save(
            "Sealed the repeated observations", "compare" if job.get("candidate") else "author"
        )

    def author(self):
        job = self.job
        candidate = self.role("author")
        seen = job.setdefault("submissions", [])
        if candidate["digest"] in seen or candidate["digest"] == job.get("candidate", {}).get(
            "digest"
        ):
            job["reason"] = "The author returned unchanged files."
            job["exhausted"] = True
            self.save(job["reason"], state="difference" if job.get("findings") else "blocked")
            return
        seen.append(candidate["digest"])
        job["candidate"] = candidate
        self.save("Testing the submitted package", "compare")

    def record(self, result):
        job = self.job
        require(result["candidate_digest"] == job["candidate"]["digest"], "candidate_changed")
        if job.get("findings"):
            job.setdefault("prior_findings", []).append(job["findings"])
        job.update(result=result, findings=result["findings"], counts=result["counts"])
        job["gaps"] = list(dict.fromkeys(job["scope_gaps"] + result["gaps"]))

    def compare(self):
        job = self.job
        job.setdefault("scope_gaps", job["gaps"])
        self.record(self.adapter().compare(job["ledger"], self.project()))
        if "unstable_candidate" in job["result"]["gaps"]:
            self.save("Repeating unstable checks on the same package")
            result = self.adapter().compare(job["ledger"], self.project())
            if "unstable_candidate" in result["gaps"] or job["findings"] != result["findings"]:
                self.block("Resolve unstable observations before requesting another author.")
                return
            self.record(result)
        # A recheck (added cases, disputed evidence) compares only: no provider spend.
        if job["mode"] == "compare" or job.pop("recheck", False):
            if job["findings"]:
                self.save("Reproduced a difference on fresh workers", state="difference")
            elif job["result"]["passed"]:
                self.save("The scoped comparison matched", "release")
            else:
                job["reason"] = "Review the unsupported package or missing evidence."
                self.save(job["reason"], state="blocked")
            return
        self.save("Checking for missing behavior independently", "review")

    def cases(self):
        job = self.job
        job["ledger"] = self.adapter().extend(job["ledger"], job.pop("custom_cases"))
        job["counts"] = job["ledger"]["counts"]
        job["findings"] = []
        job.pop("result", None)
        job["recheck"] = True
        self.save("Added custom cases to the sealed observations", "compare")

    def review(self):
        job = self.job
        job["review"] = self.role("reviewer")
        self.save("Replaying the reviewer's proposed checks", "strengthen")

    def strengthen(self):
        job = self.job
        updated = self.adapter().extend(job["ledger"], job["review"]["probes"])
        if updated != job["ledger"]:
            previous = job["result"].get("readings", [])
            job["ledger"] = updated
            current = self.adapter().compare(updated, self.project())
            if (
                previous != current.get("readings", [])[: len(previous)]
                or "unstable_candidate" in current["gaps"]
            ):
                job["reason"] = (
                    "Contradictory observations on unchanged files. Run a fresh comparison."
                )
                self.save(job["reason"], state="disputed")
                return
            self.record(current)
        concerns = job["review"]["concerns"]
        job["gaps"].extend(concerns)
        if job["result"]["passed"] and not concerns:
            self.save("Preparing the exact package for an independent installation", "release")
            return
        failure = digest([job["findings"], job["result"]["gaps"], concerns])
        if (
            job.get("last_failure") == failure
            or job["author_starts"] >= 3
            or job.get("repairs", 0) >= REPAIRS
            or job["starts"] + 2 > job["intent"].get("limit", LIMIT)
            or (
                not job["findings"]
                and any(x == "missing_notice" or x.startswith("surviving_") for x in job["gaps"])
            )
        ):
            job["reason"] = "No further safe repair within the approved scope."
            job["exhausted"] = True
            self.save(job["reason"], state="difference" if job.get("findings") else "blocked")
            return
        job["last_failure"] = failure
        job["result"]["gaps"].extend(concerns)
        self.save("Preparing a repair from reproduced evidence", "author")

    def release(self):
        job = self.job
        require(job["result"]["passed"] and not job["findings"], "incomplete_comparison")
        require(not self.conflicted(), "conflicting_observation")
        receipt = {
            "schema": "release-receipt/v1",
            "source": job["inputs"]["source"]["pin"],
            "target": job["candidate"]["digest"],
            "contract": digest(job["ledger"]),
            "runner": job["ledger"]["runner_digest"],
            "attempts": digest(job["attempts"]),
            "decision": digest(job["result"]),
            "counts": job["counts"],
            "limitations": job["gaps"],
            "audit": job["events"][-1]["chain"],
            "revoked": False,
            "project_verified": False,
            "supersedes": [receipt_id(r) for r in job.get("superseded", [])],
        }
        if not job["intent"]["export"] or job["mode"] == "compare":
            job["receipt"] = receipt
            self.save("Matched the checked calls without issuing a delivery", state="matched")
            return
        challenges = job.setdefault("challenges", [])
        if not challenges:
            # Persist the exact fresh set before the installation probe runs.
            challenges.append(self.adapter().challenge(job["ledger"]))
            self.save("Sealed fresh controls before installation")
        witnesses = job.setdefault("witnesses", [])
        require(
            all(w["candidate"] != receipt["target"] for w in witnesses), "witness_blocks_release"
        )
        try:
            raw, test = self.adapter().deliver(job["ledger"], self.project(), challenges)
        except Denied as exc:
            if str(exc) != "delivery_failed":
                raise
            # One disagreement blocks these bytes forever. A fix must replay it.
            failed = self.adapter().last_delivery
            witnesses.append(
                {
                    "candidate": receipt["target"],
                    "challenges": [c["digest"] for c in challenges],
                    "kind": "intermittent" if failed["counts"]["unstable"] else "difference",
                    "findings": failed["findings"],
                }
            )
            job["findings"] = failed["findings"]
            job["exhausted"] = True
            job["reason"] = "A sealed fresh control disagreed. These files cannot be released."
            self.save(job["reason"], state="difference")
            return
        require(
            test["passed"]
            and test["fresh"] > 0
            and test["candidate_digest"] == receipt["target"]
            and test["artifact_digest"] == hashlib.sha256(raw).hexdigest(),
            "delivery_failed",
        )
        require(len(raw) <= 2**21, "delivery_too_large")
        temp = self.root / uid()
        temp.write_bytes(raw)
        temp.replace(self.root / "delivery.zip")
        receipt.update(
            artifact_digest=test["artifact_digest"],
            retest=test,
            install=test["install"],
            challenges=digest(challenges),
            accepted_by="policy",
        )
        job["receipt"] = receipt
        integrity(self.root, job)
        self.save("Installed and verified the exact private export", state="verified")
