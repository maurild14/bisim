"""Effect simulation: the correct shop survives faults and each seeded defect is caught."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib import error, request

from bisim.effects_sim import (
    FAKE_API_KEY,
    SHOP_CONTRACT,
    EffectsGuardError,
    EffectSimulator,
    FaultPlan,
    assert_loopback,
    check,
)

SHOP = Path(__file__).resolve().parent.parent / "examples" / "effects" / "shop.py"
WINDOW = 0.6


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = request.Request(url, data=data, method=method, headers=headers or {})
    req.add_header("Content-Type", "application/json")
    try:
        with request.urlopen(req, timeout=5) as response:
            return response.status, json.loads(response.read())
    except error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


class Shop:
    def __init__(self, sim, db, **extra):
        self.port = free_port()
        self.env = {
            **os.environ,
            **sim.env(),
            "BISIM_EFFECTS_DB": db,
            "PORT": str(self.port),
            "BISIM_EFFECTS_WORKER_DELAY": "0.6",
            **extra,
        }
        self.process = None
        self.url = f"http://127.0.0.1:{self.port}"

    def start(self):
        self.process = subprocess.Popen(
            [sys.executable, str(SHOP)],
            env=self.env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        end = time.monotonic() + 20
        while time.monotonic() < end:
            try:
                http("GET", self.url + "/stock/sku-widget")
                return self
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("shop did not start")

    def stop(self):
        if self.process:
            self.process.kill()
            self.process.wait()

    def restart(self):
        self.stop()
        self.start()

    def checkout(self):
        _, body = http(
            "POST",
            self.url + "/checkout",
            {"sku": "sku-widget", "qty": 1, "email": "buyer@example.test"},
        )
        return body


class Scenario(unittest.TestCase):
    def run_shop(
        self, *, fault="", plan=None, auto=False, wait="email.send", extra=None, settle=0.0
    ):
        with (
            tempfile.TemporaryDirectory() as tmp,
            EffectSimulator(auto_plan=plan if auto else None) as sim,
        ):
            shop = Shop(sim, str(Path(tmp) / "shop.db"), BISIM_EFFECTS_FAULT=fault, **(extra or {}))
            self.addCleanup(shop.stop)
            shop.start()
            if plan is not None:
                plan.restart = shop.restart if plan.restart_after else None
            order = shop.checkout()
            if not auto and plan is not None:
                sim.deliver(order["payment_id"], plan)
            if wait:
                sim.wait_for([wait], timeout=20)
            # The job is acknowledged just after the email: watch a little past the window.
            time.sleep(WINDOW + 0.3 + settle)
            report = check(sim.snapshot(), SHOP_CONTRACT, window_s=WINDOW, observed_until=sim.now())
            stock = http("GET", shop.url + "/stock/sku-widget")[1]["qty"]
            shop.stop()
            return report, sim, stock

    def codes(self, report):
        return {(f["code"], f["intent"]) for f in report["findings"]}


class CorrectShop(Scenario):
    def test_duplicate_delayed_reordered_with_restart_yields_one_effect_each(self):
        plan = FaultPlan(duplicates=2, reorder=True, delay_s=0.05, restart_after=3)
        report, sim, stock = self.run_shop(plan=plan)
        self.assertEqual(report, {"status": "passed", "findings": []}, report)
        counts = {}
        for effect in sim.snapshot():
            counts[effect["intent"]] = counts.get(effect["intent"], 0) + 1
        self.assertEqual(counts["order.create"], 1)
        self.assertEqual(counts["stock.decrement"], 1)
        self.assertEqual(counts["email.send"], 1)
        self.assertEqual(stock, 9)
        self.assertEqual(len(sim.deliveries), 6)
        self.assertTrue(all(d["status"] == 200 for d in sim.deliveries))
        self.assertEqual(sim.rejections, [])

    def test_success_before_order_commit_is_queued_not_lost(self):
        plan = FaultPlan()
        report, _, stock = self.run_shop(
            plan=plan, auto=True, extra={"BISIM_EFFECTS_COMMIT_DELAY": "0.5"}
        )
        self.assertEqual(report["status"], "passed", report)
        self.assertEqual(stock, 9)


class SeededDefects(Scenario):
    def test_double_decrement(self):
        report, _, stock = self.run_shop(
            fault="double_decrement", plan=FaultPlan(duplicates=1), settle=0.5
        )
        self.assertEqual(self.codes(report), {("duplicate_effect", "stock.decrement")}, report)
        self.assertEqual(stock, 8)

    def test_email_before_payment_confirmation(self):
        report, _, _ = self.run_shop(fault="email_early", plan=FaultPlan(), wait="job.enqueue")
        self.assertEqual(report["status"], "failed")
        self.assertEqual({c for c, _ in self.codes(report)}, {"causal_violation"}, report)
        self.assertIn(("causal_violation", "email.send"), self.codes(report))

    def test_event_lost_on_restart(self):
        plan = FaultPlan(restart_after=2)
        report, _, stock = self.run_shop(
            fault="lost_on_restart",
            plan=plan,
            wait=None,
            extra={"BISIM_EFFECTS_WORKER_DELAY": "2"},
            settle=2.5,
        )
        self.assertEqual({c for c, _ in self.codes(report)}, {"missing_effect"}, report)
        self.assertIn(("missing_effect", "stock.decrement"), self.codes(report))
        self.assertEqual(stock, 10)


class Checker(unittest.TestCase):
    def effect(self, seq, intent, actor="shop", provider="app", t=0.0, **payload):
        return {
            "seq": seq,
            "t": t,
            "provider": provider,
            "actor": actor,
            "intent": intent,
            "payload": payload,
        }

    def test_disabled_check_is_unchecked_never_passed(self):
        report = check([], SHOP_CONTRACT, enabled=False)
        self.assertEqual(report, {"status": "unchecked", "findings": []})
        self.assertNotEqual(check([], SHOP_CONTRACT)["status"], "passed")

    def test_contract_violation_and_slow_convergence(self):
        effects = [
            self.effect(
                1, "order.create", actor="stranger", order_id="order_id#1", sku="sku-widget", qty=1
            ),
            self.effect(2, "refund.issue", order_id="order_id#1"),
            self.effect(3, "payment.capture", t=99.0, order_id="order_id#1"),
        ]
        found = {f["code"] for f in check(effects, SHOP_CONTRACT, converge_s=5)["findings"]}
        self.assertTrue({"contract_violation", "not_converged", "missing_effect"} <= found)

    def test_noop_duplicates_are_tolerated(self):
        contract = {"interactions": [SHOP_CONTRACT["interactions"][1]]}
        base = self.effect(
            1,
            "payment.intent.create",
            provider="payment",
            order_id="order_id#1",
            amount=1,
            currency="usd",
        )
        dup = dict(base, seq=2, noop=True)
        self.assertEqual(check([base, dup], contract)["status"], "passed")
        self.assertIn(
            "duplicate_effect",
            {f["code"] for f in check([base, dict(dup, noop=False)], contract)["findings"]},
        )

    def test_unobserved_window_is_not_converged(self):
        contract = {"interactions": [SHOP_CONTRACT["interactions"][1]]}
        base = self.effect(
            1,
            "payment.intent.create",
            provider="payment",
            order_id="order_id#1",
            amount=1,
            currency="usd",
            t=1.0,
        )
        report = check([base], contract, window_s=1.0, observed_until=1.2)
        self.assertEqual([f["code"] for f in report["findings"]], ["not_converged"])


class Guard(unittest.TestCase):
    def test_non_loopback_is_refused(self):
        for url in (
            "http://example.com/x",
            "https://127.0.0.1/x",
            "http://10.0.0.5/x",
            "http://192.168.1.2/x",
        ):
            with self.assertRaises(EffectsGuardError):
                assert_loopback(url)
        self.assertEqual(assert_loopback("http://127.0.0.1:1/x"), "http://127.0.0.1:1/x")

    def test_simulator_rejects_remote_webhook_and_real_looking_keys(self):
        with EffectSimulator() as sim:
            self.assertTrue(sim.base_url.startswith("http://127.0.0.1:"))
            self.assertIn("fake", sim.env()["BISIM_EFFECTS_API_KEY"])
            body = {
                "order_id": "o1",
                "amount": 1,
                "currency": "usd",
                "webhook_url": "http://example.com/hook",
            }
            auth = {"Authorization": f"Bearer {FAKE_API_KEY}"}
            self.assertEqual(http("POST", sim.base_url + "/payments/intents", body, auth)[0], 400)
            self.assertEqual(
                http(
                    "POST",
                    sim.base_url + "/payments/intents",
                    body,
                    {"Authorization": "Bearer sk_live_x"},
                )[0],
                401,
            )
            self.assertEqual(sim.snapshot(), [])


if __name__ == "__main__":
    unittest.main()
