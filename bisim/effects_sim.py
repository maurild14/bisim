"""Loopback-only simulation of commercial effects, with contracts, faults and a checker.

Providers (payment, email, object storage, job queue and an app ledger) run in one
in-process HTTP server bound to 127.0.0.1. Every call is recorded with its actor,
intent, normalized logical payload and causal order. A fault plan can delay,
duplicate and reorder webhook deliveries and restart the target between them.
Nothing here can reach a real provider: URLs must be loopback and keys are fake.
"""

import hashlib
import hmac
import ipaddress
import json
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import error, request
from urllib.parse import urlparse

FAKE_API_KEY = "sk_test_bisim_fake_000000"
FAKE_WEBHOOK_SECRET = "whsec_bisim_fake_000000"
SIGNATURE_HEADER = "X-Sim-Signature"


class EffectsGuardError(ValueError):
    """Raised when a URL or credential could reach a real provider."""


def assert_loopback(url):
    """Allow only plain http to a literal loopback address or localhost."""
    parts = urlparse(url)
    host = parts.hostname or ""
    if parts.scheme != "http":
        raise EffectsGuardError("non_loopback_url")
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == "localhost"
    if not loopback:
        raise EffectsGuardError("non_loopback_url")
    return url


def sign(secret, body, timestamp):
    mac = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256)
    return f"t={timestamp},v1={mac.hexdigest()}"


def verify(secret, body, header):
    """Check a signature header produced by `sign`."""
    try:
        fields = dict(part.split("=", 1) for part in header.split(","))
        expected = sign(secret, body, fields["t"])
    except (KeyError, ValueError, AttributeError):
        return False
    return hmac.compare_digest(expected, header)


def normalize(payload):
    """Keep the logical payload; volatile ids are replaced by stable placeholders in `Recorder`."""
    return json.loads(json.dumps(payload, sort_keys=True))


@dataclass
class FaultPlan:
    """How webhook deliveries are disturbed. `restart` runs after delivery number `restart_after`."""

    duplicates: int = 0
    reorder: bool = False
    delay_s: float = 0.0
    restart_after: int | None = None
    restart: object = None
    attempts: int = 40
    backoff_s: float = 0.25


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass  # a target killed mid-request is an expected fault, not a simulator error


class EffectSimulator:
    def __init__(self, *, auto_plan=None, secret=FAKE_WEBHOOK_SECRET):
        self.secret = secret
        self.auto_plan = auto_plan
        self.effects = []
        self.deliveries = []
        self.rejections = []
        self.payments = {}
        self.jobs = {}
        self.objects = {}
        self._ids = {}
        self._lock = threading.Lock()
        self._threads = []
        self._t0 = time.monotonic()
        self._server = None

    # lifecycle
    def start(self):
        owner = self

        class Handler(_Handler):
            sim = owner

        self._server = _Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self._t0 = time.monotonic()
        return self

    def stop(self):
        for thread in self._threads:
            thread.join(timeout=30)
        if self._server:
            self._server.shutdown()
            self._server.server_close()

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    @property
    def base_url(self):
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def env(self):
        """Environment that points a target app at this simulator with fake credentials."""
        return {
            "BISIM_EFFECTS_BASE_URL": self.base_url,
            "BISIM_EFFECTS_API_KEY": FAKE_API_KEY,
            "BISIM_EFFECTS_WEBHOOK_SECRET": self.secret,
        }

    # recording
    def now(self):
        return time.monotonic() - self._t0

    def _placeholder(self, key, value):
        table = self._ids.setdefault(key, {})
        return f"{key}#{table.setdefault(value, len(table) + 1)}"

    def record(self, provider, intent, actor, payload, *, noop=False):
        with self._lock:
            logical = {
                k: self._placeholder(k, v) if k.endswith("_id") else v
                for k, v in normalize(payload).items()
            }
            effect = {
                "seq": len(self.effects) + 1,
                "t": round(self.now(), 4),
                "provider": provider,
                "actor": actor,
                "intent": intent,
                "payload": logical,
                "noop": bool(noop),
            }
            self.effects.append(effect)
            return effect

    def snapshot(self):
        with self._lock:
            return [dict(e) for e in self.effects]

    def wait_for(self, intents, timeout=15.0):
        """Block until each intent has been recorded at least once."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            seen = {e["intent"] for e in self.snapshot()}
            if set(intents) <= seen:
                return True
            time.sleep(0.05)
        return False

    # payments and webhooks
    def create_intent(self, actor, body):
        assert_loopback(body.get("webhook_url", ""))
        with self._lock:
            pid = f"pay_{len(self.payments) + 1}"
            self.payments[pid] = {"order_id": body["order_id"], "webhook_url": body["webhook_url"]}
        self.record(
            "payment",
            "payment.intent.create",
            actor,
            {"order_id": body["order_id"], "amount": body["amount"], "currency": body["currency"]},
        )
        if self.auto_plan is not None:
            thread = threading.Thread(target=self.deliver, args=(pid, self.auto_plan), daemon=True)
            self._threads.append(thread)
            thread.start()
        return {"id": pid, "status": "requires_capture"}

    def _events(self, pid, outcome):
        info = self.payments[pid]
        data = {"payment_id": pid, "order_id": info["order_id"]}
        final = "payment.succeeded" if outcome == "succeeded" else "payment.failed"
        return [
            {"id": f"evt_{pid}_{kind.split('.')[1]}", "type": kind, "data": data}
            for kind in ("payment.processing", final)
        ]

    def deliver(self, pid, plan=None, *, outcome="succeeded"):
        """Send signed webhooks for one payment under a fault plan; returns the delivery log."""
        plan = plan or FaultPlan()
        events = self._events(pid, outcome)
        order = events[::-1] if plan.reorder else events
        sequence = [event for _ in range(1 + plan.duplicates) for event in order]
        url = assert_loopback(self.payments[pid]["webhook_url"])
        results = []
        for number, event in enumerate(sequence, 1):
            if plan.delay_s:
                time.sleep(plan.delay_s)
            results.append(self._post_webhook(url, event, plan))
            if plan.restart_after == number and plan.restart:
                plan.restart()
        return results

    def _post_webhook(self, url, event, plan):
        body = json.dumps(event, sort_keys=True).encode()
        status = None
        for attempt in range(1, plan.attempts + 1):
            header = sign(self.secret, body, int(time.time()))
            req = request.Request(
                url,
                data=body,
                method="POST",
                headers={"Content-Type": "application/json", SIGNATURE_HEADER: header},
            )
            try:
                with request.urlopen(req, timeout=5) as response:
                    status = response.status
            except error.HTTPError as exc:
                status = exc.code
            except (error.URLError, OSError):
                status = None
            if status is not None and (200 <= status < 300 or 400 <= status < 500):
                break
            time.sleep(plan.backoff_s)
        entry = {
            "event_id": event["id"],
            "type": event["type"],
            "status": status,
            "attempts": attempt,
        }
        with self._lock:
            self.deliveries.append(entry)
        return entry


class _Handler(BaseHTTPRequestHandler):
    sim = None

    def log_message(self, *args):
        pass

    def _send(self, status, body):
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _authorized(self):
        if self.headers.get("Authorization") == f"Bearer {FAKE_API_KEY}":
            return True
        self.sim.rejections.append({"path": self.path, "reason": "unrecognized_key"})
        # Read the body first: closing with unread data can reset the client's connection.
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self._send(401, {"error": "unrecognized_key"})
        return False

    def _json(self):
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"ok": True})
        if not self._authorized():
            return None
        if self.path.startswith("/objects/") and self.path[9:] in self.sim.objects:
            return self._send(200, {"body": self.sim.objects[self.path[9:]]})
        return self._send(404, {"error": "not_found"})

    def do_PUT(self):
        if not self._authorized():
            return None
        key = self.path[9:]
        length = int(self.headers.get("Content-Length") or 0)
        data = self.rfile.read(length).decode()
        self.sim.objects[key] = data
        actor = self.headers.get("X-Actor", "unknown")
        self.sim.record("objects", "object.put", actor, {"key": key, "size": len(data)})
        return self._send(200, {"key": key})

    def do_POST(self):
        if not self._authorized():
            return None
        actor = self.headers.get("X-Actor", "unknown")
        try:
            body = self._json()
            return self._route(actor, body)
        except EffectsGuardError as exc:
            self.sim.rejections.append({"path": self.path, "reason": str(exc)})
            return self._send(400, {"error": str(exc)})
        except (KeyError, ValueError, TypeError):
            return self._send(400, {"error": "invalid_request"})

    def _route(self, actor, body):
        sim = self.sim
        if self.path == "/payments/intents":
            return self._send(200, sim.create_intent(actor, body))
        if self.path == "/ledger":
            sim.record("app", body["intent"], actor, body["payload"], noop=body.get("noop", False))
            return self._send(200, {"ok": True})
        if self.path == "/email/send":
            sim.record("email", "email.send", actor, body)
            return self._send(200, {"queued": True})
        if self.path == "/jobs/enqueue":
            with sim._lock:
                job = f"job_{len(sim.jobs) + 1}"
                sim.jobs[job] = "queued"
            sim.record("jobs", "job.enqueue", actor, body)
            return self._send(200, {"id": job})
        if self.path == "/jobs/ack":
            sim.jobs[body["job_id"]] = "acked"
            sim.record("jobs", "job.ack", actor, {"job_id": body["job_id"]})
            return self._send(200, {"ok": True})
        return self._send(404, {"error": "not_found"})


# Contract: each interaction declares provider, intent, actor, payload schema, causal predecessors.
SHOP_CONTRACT = {
    "interactions": [
        {
            "provider": "app",
            "intent": "order.create",
            "actor": "shop",
            "schema": {"order_id": "str", "sku": "str", "qty": "int"},
            "after": [],
            "match": {"sku": "sku-widget", "qty": 1},
        },
        {
            "provider": "payment",
            "intent": "payment.intent.create",
            "actor": "shop",
            "schema": {"order_id": "str", "amount": "int", "currency": "str"},
            "after": [],
        },
        {
            "provider": "app",
            "intent": "payment.capture",
            "actor": "shop",
            "schema": {"order_id": "str"},
            "after": ["order.create", "payment.intent.create"],
        },
        {
            "provider": "app",
            "intent": "stock.decrement",
            "actor": "shop",
            "schema": {"order_id": "str", "sku": "str", "qty": "int"},
            "after": ["payment.capture"],
            "match": {"sku": "sku-widget", "qty": 1},
        },
        {
            "provider": "email",
            "intent": "email.send",
            "actor": "shop",
            "schema": {"order_id": "str", "to": "str", "kind": "str"},
            "after": ["payment.capture", "stock.decrement"],
            "match": {"kind": "order_confirmation"},
        },
        {
            "provider": "objects",
            "intent": "object.put",
            "actor": "shop",
            "schema": {"key": "str", "size": "int"},
            "after": ["payment.capture"],
        },
        {
            "provider": "jobs",
            "intent": "job.enqueue",
            "actor": "shop",
            "schema": {"order_id": "str", "queue": "str", "kind": "str"},
            "after": ["payment.capture"],
        },
    ]
}

_TYPES = {"str": str, "int": int}


def _finding(code, intent, detail):
    return {"code": code, "intent": intent, "detail": detail}


def check(effects, contract, *, window_s=0.5, converge_s=15.0, enabled=True, observed_until=None):
    """Check recorded effects against a contract.

    Returns {"status": "passed" | "failed" | "unchecked", "findings": [...]}.
    A disabled check is never reported as passed. Effects marked `noop` are duplicate
    deliveries the target ignored and are tolerated. `observed_until` (seconds on the
    effect clock) must extend `window_s` past the last required effect so late
    duplicates would have been seen; otherwise the run has not converged.
    """
    if not enabled:
        return {"status": "unchecked", "findings": []}
    findings = []
    live = [e for e in effects if not e.get("noop")]
    specs = {i["intent"]: i for i in contract["interactions"]}
    by_intent = {}
    for effect in sorted(live, key=lambda e: e["seq"]):
        by_intent.setdefault(effect["intent"], []).append(effect)
    for intent, items in by_intent.items():
        spec = specs.get(intent)
        if spec is None:
            findings.append(_finding("contract_violation", intent, "intent is not in the contract"))
            continue
        for effect in items:
            findings.extend(_conform(spec, effect))
        allowed = spec.get("count", 1)
        if len(items) > allowed:
            findings.append(
                _finding("duplicate_effect", intent, f"{len(items)} effects, expected {allowed}")
            )
    for intent, spec in specs.items():
        if intent not in by_intent and not spec.get("optional"):
            findings.append(_finding("missing_effect", intent, "never observed"))
        for pred in spec["after"]:
            both = intent in by_intent and pred in by_intent
            if both and by_intent[intent][0]["seq"] < by_intent[pred][0]["seq"]:
                findings.append(_finding("causal_violation", intent, f"occurred before {pred}"))
    firsts = [items[0]["t"] for items in by_intent.values()]
    if live and firsts:
        start = min(e["t"] for e in live)
        if max(firsts) - start > converge_s:
            findings.append(_finding("not_converged", "*", f"took more than {converge_s}s"))
        if observed_until is not None and observed_until - max(e["t"] for e in live) < window_s:
            findings.append(_finding("not_converged", "*", "duplicate window not fully observed"))
    return {"status": "failed" if findings else "passed", "findings": findings}


def _conform(spec, effect):
    out = []
    intent = spec["intent"]
    if effect["actor"] != spec["actor"] or effect["provider"] != spec["provider"]:
        out.append(_finding("contract_violation", intent, "unexpected actor or provider"))
    payload = effect["payload"]
    if set(payload) != set(spec["schema"]):
        out.append(_finding("contract_violation", intent, "payload fields differ from schema"))
    else:
        for key, kind in spec["schema"].items():
            if type(payload[key]) is not _TYPES[kind]:
                out.append(_finding("contract_violation", intent, f"{key} is not {kind}"))
    for key, value in spec.get("match", {}).items():
        if payload.get(key) != value:
            out.append(_finding("contract_violation", intent, f"{key} differs from the contract"))
    return out
