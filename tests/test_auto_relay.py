"""The private relay uses one device per account and never grants host access."""

import base64
import json
import os
import secrets
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_repo import Workspace

from bisim import auto_relay as relay
from bisim.auto_runner import Device
from bisim.repo_store import Denied, uid


class Relay(Workspace):
    def setUp(self):
        super().setUp()
        self.invite = secrets.token_hex(32)
        self.password = secrets.token_hex(32)
        self.config = {
            "device": uid(),
            "token": secrets.token_hex(32),
            "kind": "paired",
            "allowed": [],
            "inference": False,
        }
        self.device = Device(self.config)
        self.user = "owner"
        self.owner = relay.fingerprint(self.user)
        keys = {
            "owner": {
                "password_hash": relay.fingerprint(self.password),
                "enrollment_hash": relay.fingerprint(self.invite),
            }
        }
        env = patch.dict(
            os.environ,
            BISIM_RELAY_ACCOUNTS=json.dumps(keys),
            BISIM_RELAY_KEY=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        )
        env.start()
        self.addCleanup(env.stop)

    def packet(self, body):
        grant = {
            "id": uid(),
            "fence": uid(),
            "expires": int(time.time()) + 25,
            "device": self.config["device"],
            "body": body,
        }
        return {
            "grant": grant,
            "signature": relay.signature(relay.fingerprint(self.config["token"]), grant),
        }

    def test_runner_allows_only_immutable_selections(self):
        from bisim.auto_runner import PINNED

        root = "https://github.com/demo/app/"
        for good in ("commit/" + "a" * 40, "tree/" + "a" * 40, "tree/" + "a" * 40 + "/web/api"):
            self.assertTrue(PINNED.fullmatch(root + good), good)
        for bad in ("tree/main", "commit/" + "a" * 39, "tree/" + "a" * 40 + "/a?b", "tree/v1/web"):
            self.assertIsNone(PINNED.fullmatch(root + bad), bad)

    def test_local_envelope(self):
        with patch("time.time", return_value=100):
            expired = self.packet({"action": "recent"})
        with self.assertRaisesRegex(Denied, "invalid_grant"):
            self.device.execute(expired)
        packet = self.packet({"action": "recent"})
        self.assertEqual(self.device.execute(packet), {"jobs": []})
        with self.assertRaisesRegex(Denied, "replayed"):
            self.device.execute(packet)
        packet = self.packet({"action": "recent"})
        packet["grant"]["body"]["action"] = "status"
        with self.assertRaisesRegex(Denied, "invalid_grant"):
            self.device.execute(packet)
        other = Device(dict(self.config, device=uid()))
        with self.assertRaisesRegex(Denied, "invalid_grant"):
            other.execute(self.packet({"action": "recent"}))
        for source in (str(self.source), "https://github.com/demo/unapproved"):
            with self.assertRaises(Denied):
                self.device.execute(
                    self.packet(
                        {"action": "start", "key": uid(), "source": source, "language": "python"}
                    )
                )

    def test_sign_in(self):
        for name, password in (("other", self.password), (self.user, "wrong")):
            with self.assertRaises(Denied):
                relay.authenticate(
                    "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()
                )
        auth = "Basic " + base64.b64encode(f"{self.user}:{self.password}".encode()).decode()
        self.assertEqual(relay.authenticate(auth), self.owner)

    @unittest.skipUnless(os.getenv("BISIM_TRANSFER_E2E") == "1", "requires isolated PostgreSQL 17")
    def test_postgres(self):
        from bisim.transfer_postgres import _bind, server

        class Session:
            # Send only the application SQL and synthetic parameters over the existing psql pipe.
            def execute(self, statement, args=()):
                sql = _bind(statement.replace("%s", "?"), args)
                if sql.startswith("SELECT") or "RETURNING" in sql:
                    sql = "WITH r AS (" + sql + ") SELECT row_to_json(r) FROM r"
                result = pg.admin.call(sql)
                return SimpleNamespace(
                    rowcount=result.rowcount,
                    fetchone=lambda: next(iter(result.rows), None),
                    fetchall=lambda: result.rows,
                )

        with server() as pg:
            pg.admin.call((Path(__file__).resolve().parents[1] / "scripts/relay.sql").read_text())
            db = Session()
            now = int(time.time())
            code = uid()
            secret = self.config["token"]
            identity = self.config["device"]
            data = {
                "account": self.user,
                "invite": self.invite,
                "verifier": relay.fingerprint(secret),
                "challenge": relay.fingerprint(code),
                "device": identity,
                "kind": "paired",
            }
            relay.enroll(db, data, now)
            poll = {"device": identity, "action": "poll"}
            self.assertTrue(relay.runner(db, poll, secret, now)["pending"])
            confirm = {"action": "pair", "code": code}
            with self.assertRaises(Denied):
                relay.browser(db, confirm, "unrelated", now)
            self.assertTrue(relay.browser(db, confirm, self.owner, now)["paired"])
            with self.assertRaises(Denied):
                relay.browser(db, confirm, self.owner, now)
            relay.runner(db, poll, secret, now)
            key = relay.browser(db, {"action": "recent"}, self.owner, now)
            envelope = db.execute("SELECT body FROM bisim_mail_v1 WHERE id=%s", (key,)).fetchone()
            self.assertNotIn("recent", envelope[0])
            work = relay.runner(db, poll, secret, now)
            result = self.device.execute(work)
            done = dict(poll, action="complete", id=key, fence=work["grant"]["fence"], reply=result)
            self.assertTrue(relay.runner(db, done, secret, now)["ack"])
            self.assertFalse(relay.runner(db, done, secret, now)["ack"])
            row = db.execute("SELECT response FROM bisim_mail_v1 WHERE id=%s", (key,)).fetchone()
            self.assertNotIn("jobs", row[0])
            self.assertEqual(
                json.loads(relay.cipher().decrypt(row[0].encode())), [key, {"jobs": []}]
            )
            # V08: revoke one offline device while its replacement is paired and working.
            old_work = relay.runner(db, poll, secret, now)
            self.assertEqual(old_work, {})
            relay.browser(db, {"action": "recent"}, self.owner, now)
            granted = relay.runner(db, poll, secret, now)
            self.assertIn("grant", granted)
            new_secret, new_id, new_code = secrets.token_hex(32), uid(), uid()
            new = {
                "account": self.user,
                "invite": self.invite,
                "verifier": relay.fingerprint(new_secret),
                "challenge": relay.fingerprint(new_code),
                "device": new_id,
                "kind": "paired",
            }
            relay.enroll(db, new, now)
            relay.browser(db, {"action": "pair", "code": new_code}, self.owner, now)
            listed = relay.browser(db, {"action": "devices"}, self.owner, now)["devices"]
            self.assertEqual({d["id"] for d in listed}, {identity, new_id})
            self.assertNotIn("verifier", json.dumps(listed))
            self.assertEqual(
                relay.browser(db, {"action": "devices"}, "unrelated", now), {"devices": []}
            )
            revoke = {"action": "revoke", "device": identity}
            relay.browser(db, revoke, "unrelated", now)
            self.assertEqual(
                len(relay.browser(db, {"action": "devices"}, self.owner, now)["devices"]), 2
            )
            relay.browser(db, revoke, self.owner, now + 1000)
            with self.assertRaises(Denied):
                relay.runner(db, poll, secret, now)
            stale = dict(
                poll,
                action="complete",
                id=granted["grant"]["id"],
                fence=granted["grant"]["fence"],
                reply={"jobs": ["stolen"]},
            )
            with self.assertRaises(Denied):
                relay.runner(db, stale, secret, now)
            self.assertIsNone(
                db.execute(
                    "SELECT response FROM bisim_mail_v1 WHERE id=%s", (granted["grant"]["id"],)
                ).fetchone()
            )
            with self.assertRaises(Denied):
                relay.enroll(db, data, now)
            fresh = dict(poll, device=new_id)
            relay.runner(db, fresh, new_secret, now)
            self.assertEqual(relay.runner(db, fresh, new_secret, now), {})
            key = relay.browser(db, {"action": "recent"}, self.owner, now)
            work = relay.runner(db, fresh, new_secret, now)
            with self.assertRaises(Denied):
                relay.runner(
                    db,
                    dict(poll, action="complete", id=key, fence=work["grant"]["fence"], reply={}),
                    secret,
                    now,
                )
            done = dict(fresh, action="complete", id=key, fence=work["grant"]["fence"], reply={})
            self.assertTrue(relay.runner(db, done, new_secret, now)["ack"])
            relay.browser(db, {"action": "revoke"}, self.owner, now)
            with self.assertRaises(Denied):
                relay.runner(db, fresh, new_secret, now)
            self.assertIsNone(
                db.execute("SELECT response FROM bisim_mail_v1 WHERE id=%s", (key,)).fetchone()
            )
            pin = "a" * 40
            tree = [{"path": "index.js", "mode": "100644", "sha": pin}]
            inspect = {
                "action": "start",
                "mode": "inspect",
                "key": uid(),
                "language": "python",
                "source": "https://github.com/demo/synthetic/commit/" + pin,
            }
            with patch(
                "bisim.repo_intake._metadata", return_value={"tree": tree, "truncated": False}
            ) as fetch:
                report = relay.browser(db, inspect, self.owner, now)
                self.assertEqual(report["inventory"]["languages"], ["javascript"])
                self.assertEqual(report["starts"], 0)
                self.assertEqual(relay.browser(db, inspect, self.owner, now), report)
                fetch.assert_called_once()
            status = {"action": "status", "id": report["id"]}
            self.assertEqual(relay.browser(db, status, self.owner, now), report)
            with self.assertRaises(Denied):
                relay.browser(db, status, "unrelated", now)
