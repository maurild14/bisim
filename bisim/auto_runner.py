"""Outbound-only private preview runner. A device grant cannot broaden local policy."""

import argparse
import http.client
import json
import os
import re
import secrets
import time
from urllib.parse import urlsplit

from .auto_agents import AgentError
from .auto_jobs import Jobs, validate_start
from .auto_relay import fingerprint, signature
from .inventory import _json
from .project import state_directory
from .repo_store import Denied, digest, require, uid, valid

# A whole commit, or one folder inside it. Branches and tags move, so they stay refused.
PINNED = re.compile(
    r"https://github\.com/[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+/"
    r"(?:commit/[a-f0-9]{40}|tree/[a-f0-9]{40}(?:/[A-Za-z0-9_.-]+)*)"
)


def rpc(host, data, token=""):
    connection = http.client.HTTPSConnection(host, timeout=12)
    try:
        headers = {"Content-Type": "application/json"}
        if token:
            headers.update(Authorization="Bearer " + token)
        connection.request("POST", "/api/auto", json.dumps(data).encode(), headers)
        response = connection.getresponse()
        body = response.read(64000)
        # The relay deletes a revoked device, so it answers "invalid device" and never recovers.
        require(response.status != 403 or b"invalid device" not in body, "device_revoked")
        require(response.status == 200, "runner_connection_refused")
        return _json(body)
    finally:
        connection.close()


class Device:
    def __init__(self, config):
        self.config = config
        self.device = valid(config["device"])
        self.until = 0
        self.sweep_at = time.monotonic() + 3600
        self.jobs = Jobs(
            namespace="paired-" + self.device,
            authorize=self.authorize,
            connected=lambda: time.monotonic() < self.until,
            policy=self.policy,
        )
        with self.jobs.store.transaction() as tx:
            tx.db.execute(
                "CREATE TABLE IF NOT EXISTS grants_v1(fence TEXT PRIMARY KEY,expires INTEGER)"
            )
            tx.db.execute(
                "CREATE TABLE IF NOT EXISTS authorized_v1(pin TEXT PRIMARY KEY,request TEXT)"
            )

    def authorize(self, tx, job):
        source = job["intent"]["source"]
        require(source in self.config["allowed"] and self.config["inference"], "inference_denied")
        # Reserve together with the validated intent. Redelivery reuses the job.
        token = digest([job["id"], job["request"]])
        tx.db.execute("INSERT OR IGNORE INTO authorized_v1 VALUES(?,?)", (source, token))
        require(
            tx.db.execute("SELECT request FROM authorized_v1 WHERE pin=?", (source,)).fetchone()[0]
            == token,
            "start_allowance_used",
        )

    def policy(self, job):
        # Withdrawing a commit from local policy stops queued and running work.
        intent = job["intent"]
        if intent["mode"] != "inspect":
            require(
                all(
                    not intent.get(k) or intent[k] in self.config["allowed"]
                    for k in ("source", "target")
                ),
                "repository_outside_local_policy",
            )

    def execute(self, packet):
        grant = packet["grant"]
        body = grant["body"]
        require(
            secrets.compare_digest(
                signature(fingerprint(self.config["token"]), grant), packet["signature"]
            )
            and grant["device"] == self.device
            and time.time() < grant["expires"] <= time.time() + 30,
            "invalid_grant",
        )
        valid(grant["id"])
        with self.jobs.store.transaction() as tx:
            tx.db.execute("DELETE FROM grants_v1 WHERE expires<=?", (tx.now,))
            inserted = tx.db.execute(
                "INSERT OR IGNORE INTO grants_v1 VALUES(?,?)",
                (valid(grant["fence"]), grant["expires"]),
            )
            require(inserted.rowcount == 1, "replayed_grant")
        action = body["action"]
        require(
            action
            in (
                "capabilities",
                "recent",
                "start",
                "status",
                "download",
                "stop",
                "resume",
                "repair",
                "cases",
            ),
            "invalid_action",
        )
        if action == "start":
            mode, _, _ = validate_start(body)
            if mode != "inspect":
                require(
                    all(
                        not body.get(k) or body[k] in self.config["allowed"]
                        for k in ("source", "target")
                    ),
                    "repository_outside_local_policy",
                )
        if action == "repair" or (action == "start" and mode == "migrate"):
            require(self.config["inference"], "inference_denied")
        report = self.jobs.request(body)
        if action == "capabilities":
            report.update(
                location="Paired runner" if self.config["kind"] == "paired" else "Assigned runner"
            )
            if not self.config["inference"]:
                for row in report["providers"]:
                    row.update(
                        state="restricted",
                        reason="This runner permits deterministic verification only.",
                    )
        return report

    def poll(self):
        if time.monotonic() >= self.sweep_at:
            self.jobs.store.sweep()
            self.sweep_at = time.monotonic() + 3600

        def call(action, **kw):
            return rpc(
                self.config["host"],
                dict(action=action, device=self.device, **kw),
                self.config["token"],
            )

        packet = call("poll")
        self.until = 0 if packet.get("pending") else time.monotonic() + 30
        if "grant" not in packet:
            return False
        try:
            result = self.execute(packet)
        except (Denied, AgentError) as exc:
            result = {"error": str(exc)}
        except (KeyError, TypeError, ValueError, AttributeError, OSError):
            result = {"error": "Invalid request or unavailable runner."}
        g = packet["grant"]
        call("complete", id=g["id"], fence=g["fence"], reply=result)
        return True


def main():
    p = argparse.ArgumentParser()
    p.add_argument("operation", choices=("paired", "assigned", "serve"))
    p.add_argument("--origin")
    p.add_argument("--account")
    p.add_argument("--allow", action="append", default=[])
    p.add_argument(
        "--inference",
        action="store_true",
        help="Permit one migration per approved commit, within its profile's start budget.",
    )
    p.add_argument("--profile", default="preview")
    args = p.parse_args()
    path = state_directory("runner-" + args.profile, []) / "device.json"
    if args.operation != "serve":
        url = urlsplit(args.origin)
        require(
            url.scheme == "https"
            and re.fullmatch("[A-Za-z0-9.-]+", url.netloc)
            and not url.path
            and not url.query
            and not url.fragment,
            "https_origin_required",
        )
        require(
            all(PINNED.fullmatch(v) and not {".", ".."} & set(v.split("/")) for v in args.allow),
            "approve_pinned_commits_only",
        )
        config = {
            "device": uid(),
            "host": url.netloc,
            "token": secrets.token_hex(32),
            "kind": args.operation,
            "allowed": args.allow,
            "inference": args.inference,
        }
        code = secrets.token_hex(8)
        require(not path.exists(), "choose_new_profile")
        result = rpc(
            config["host"],
            {
                "action": "enroll",
                "invite": os.environ.pop("BISIM_ENROLLMENT"),
                "account": args.account,
                "device": config["device"],
                "verifier": fingerprint(config["token"]),
                "challenge": fingerprint(code),
                "kind": args.operation,
            },
        )
        require(result.get("registered") is True, "enrollment_failed")
        with path.open("x") as f:
            json.dump(config, f)
        if args.operation == "paired":
            print("Confirm this private device code within five minutes", code, flush=True)
    require(path.is_file() and not path.is_symlink() and path.resolve() == path, "invalid_profile")
    device = Device(json.loads(path.read_bytes()))
    try:
        while True:
            try:
                if not device.poll():
                    time.sleep(0.7)
            except (OSError, http.client.HTTPException):
                time.sleep(3)
    finally:
        device.until = 0
        for key in device.jobs.store.recent():
            job = device.jobs.status(key)
            if job["state"] in ("running", "queued"):
                device.jobs.change({"action": "stop", "id": key, "revision": job["revision"]})


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, KeyboardInterrupt):
        raise SystemExit(
            "Runner stopped. Check local policy, pairing and deployment access."
        ) from None
