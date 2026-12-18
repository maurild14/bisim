"""Fenced effects and immutable checkpoint validation for autonomous jobs."""

import hashlib
import json
import os
import secrets
import sqlite3
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path

from . import auto_agents, auto_inventory, auto_roles
from . import repo_intake as intake
from .auto_jobs import LEASE, LIMIT, enabled, event
from .auto_library import Library
from .repo_profile import engine
from .repo_store import digest, require, uid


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
        require(
            r["contract"] == digest(j["ledger"])
            and r["target"] == j["candidate"]["digest"]
            and r["decision"] == digest(j["result"])
            and r["attempts"] == digest(j["attempts"])
            and not r["revoked"],
            "receipt_changed",
        )


class Workflow:
    def __init__(self, store, job, *, connected=lambda: True):
        self.connected = connected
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
        return not self.live(self.store.read(self.job["id"]), time.time())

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
            state = "difference" if job.get("findings") else "blocked"
            if tx.now >= job["expires"]:
                state = "expired"
            event(job, reason, state)
            tx.save(job, "interrupted", "worker")

    def observed(self, reading):
        reading.update(candidate=self.job.get("candidate", {}).get("digest"), batch=self.batch)
        with closing(sqlite3.connect(self.store.registry.path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT json_extract(body,'$.lease'),json_extract(body,'$.lease_until') FROM repo_records WHERE id=?",
                (self.job["id"],),
            ).fetchone()
            if not row:
                return
            eligible = row[0] == self.lease and reading["at_ms"] < 1000 * min(
                row[1], self.job["expires"]
            )
            db.execute(
                "INSERT INTO automatic_readings_v1 VALUES(?,?,?,?,?)",
                (
                    self.job["id"],
                    self.job["generation"],
                    reading["at_ms"],
                    eligible,
                    json.dumps(reading),
                ),
            )
        self.job["observations"] += int(eligible)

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
        job.update(inventory=report, source_root=paths["source"], gaps=list(report["gaps"]))
        if "target" in inputs:
            job["candidate"] = {"digest": inputs["target"]["digest"], "folder": paths["target"]}
        if job["mode"] == "inspect":
            self.save("Inspected the repository without running code", state="inspected")
            return
        self.save("Checking runtime and dependency requirements", "prepare")

    def prepare(self):
        job = self.job
        intent = job["intent"]
        require(intent["runner"] == os.getenv("BISIM_REPO_ISOLATION", "runsc"), "isolation_changed")
        if intent["runner"] == "desktop":
            reviewed = os.getenv("BISIM_REVIEWED_PINS", "").split(",")
            require(
                all(info["pin"] in reviewed for info in job["inputs"].values()),
                "desktop_requires_reviewed_pins",
            )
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

    def role(self, role):
        job = self.job
        require(job["mode"] == "migrate" and not job["intent"]["local"], "public_material_only")
        require(
            job["starts"] < LIMIT and not any(a["outcome"] == "reserved" for a in job["attempts"]),
            "reconcile_prior_start",
        )
        plan = self.adapter().contract(job["ledger"]) if "ledger" in job else job["discovery"]
        settings = job["intent"]["settings"]
        with tempfile.TemporaryDirectory(dir=self.root) as folder:
            view = Path(folder)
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
                "provider": settings["roles"][role]["provider"],
                "policy": job["grants"][-1],
            }
            attempt["id"] = digest([job["id"], role, attempt["contract"], material, number])
            job["attempts"].append(attempt)
            job["starts"] = number
            job["author_starts"] += int(role == "author")
            self.save("Starting the " + role)
            require(not self.cancelled(), "cancelled")
            telemetry = auto_agents.launch(
                role,
                settings,
                view,
                timeout=min(300, max(1, int(job["expires"] - time.time()))),
                cancelled=self.cancelled,
            )
            result = (
                self.submit(view / "work/project")
                if role == "author"
                else auto_roles.proposals(view)
            )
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
        if job["mode"] == "compare":
            if job["findings"]:
                self.save("Reproduced a difference on fresh workers", state="difference")
            elif job["result"]["passed"]:
                self.save("The scoped comparison matched", "release")
            else:
                job["reason"] = "Review the unsupported package or missing evidence."
                self.save(job["reason"], state="blocked")
            return
        self.save("Checking for missing behavior independently", "review")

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
            or job["starts"] + 2 > LIMIT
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
        }
        if not job["intent"]["export"] or job["mode"] == "compare":
            job["receipt"] = receipt
            self.save("Matched the checked calls without issuing a delivery", state="matched")
            return
        raw, test = self.adapter().deliver(job["ledger"], self.project())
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
            accepted_by="policy",
        )
        job["receipt"] = receipt
        integrity(self.root, job)
        self.save("Installed and verified the exact private export", state="verified")
