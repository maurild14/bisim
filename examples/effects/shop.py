"""Tiny synthetic shop. Every outside effect goes through the loopback effect simulator.

BISIM_EFFECTS_FAULT selects a seeded defect: double_decrement, email_early or lost_on_restart.
"""

import hashlib
import hmac
import ipaddress
import json
import os
import sqlite3
import threading
import time
import uuid
from urllib import request
from urllib.parse import urlparse

from flask import Flask, jsonify
from flask import request as flask_request

BASE = os.environ.get("BISIM_EFFECTS_BASE_URL", "")
KEY = os.environ.get("BISIM_EFFECTS_API_KEY", "")
SECRET = os.environ.get("BISIM_EFFECTS_WEBHOOK_SECRET", "")
DB = os.environ.get("BISIM_EFFECTS_DB", "shop.db")
PORT = int(os.environ.get("PORT", "5000"))
FAULT = os.environ.get("BISIM_EFFECTS_FAULT", "")
WORKER_DELAY = float(os.environ.get("BISIM_EFFECTS_WORKER_DELAY", "0.1"))
COMMIT_DELAY = float(os.environ.get("BISIM_EFFECTS_COMMIT_DELAY", "0"))

app = Flask(__name__)
memory_events = []  # used only by the lost_on_restart defect
work = threading.Lock()


def guard(url):
    """Refuse anything but plain http to a loopback address, and any non-fake key."""
    parts = urlparse(url)
    host = parts.hostname or ""
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == "localhost"
    if parts.scheme != "http" or not loopback or "fake" not in KEY:
        raise RuntimeError("effects must stay on loopback with fake keys")
    return url


def call(method, path, body=None, raw=None):
    data = raw if raw is not None else json.dumps(body or {}).encode()
    req = request.Request(
        guard(BASE + path),
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {KEY}", "X-Actor": "shop"},
    )
    with request.urlopen(req, timeout=5) as response:
        return json.loads(response.read())


def ledger(intent, payload):
    call("POST", "/ledger", {"intent": intent, "payload": payload})


def email(order):
    call(
        "POST",
        "/email/send",
        {"order_id": order["id"], "to": order["email"], "kind": "order_confirmation"},
    )


def connect():
    conn = sqlite3.connect(DB, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


def init():
    with connect() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS stock (sku TEXT PRIMARY KEY, qty INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS orders (
                id TEXT PRIMARY KEY, sku TEXT, qty INTEGER, email TEXT,
                status TEXT, ready INTEGER DEFAULT 0, notified INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS events (
                row TEXT PRIMARY KEY, id TEXT, type TEXT, order_id TEXT,
                status TEXT, created REAL);
            INSERT OR IGNORE INTO stock VALUES ('sku-widget', 10);
            """
        )


@app.post("/checkout")
def checkout():
    body = flask_request.get_json()
    order_id = "ord_" + uuid.uuid4().hex[:12]
    sku, qty = body["sku"], int(body.get("qty", 1))
    intent = call(
        "POST",
        "/payments/intents",
        {
            "order_id": order_id,
            "amount": 1999 * qty,
            "currency": "usd",
            "webhook_url": f"http://127.0.0.1:{PORT}/webhooks/payment",
        },
    )
    time.sleep(COMMIT_DELAY)
    with connect() as db:
        db.execute(
            "INSERT INTO orders (id, sku, qty, email, status) VALUES (?, ?, ?, ?, 'pending')",
            (order_id, sku, qty, body["email"]),
        )
    ledger("order.create", {"order_id": order_id, "sku": sku, "qty": qty})
    with connect() as db:
        db.execute("UPDATE orders SET ready = 1 WHERE id = ?", (order_id,))
    if FAULT == "email_early":
        email({"id": order_id, "email": body["email"]})
    return jsonify({"order_id": order_id, "payment_id": intent["id"]})


def verified(body, header):
    try:
        stamp = dict(p.split("=", 1) for p in header.split(","))["t"]
        mac = hmac.new(SECRET.encode(), f"{stamp}.".encode() + body, hashlib.sha256)
        return hmac.compare_digest(f"t={stamp},v1={mac.hexdigest()}", header)
    except (KeyError, ValueError):
        return False


@app.post("/webhooks/payment")
def webhook():
    body = flask_request.get_data()
    if not verified(body, flask_request.headers.get("X-Sim-Signature", "")):
        return jsonify({"error": "bad_signature"}), 400
    event = json.loads(body)
    record = {
        "id": event["id"],
        "type": event["type"],
        "order_id": event["data"]["order_id"],
        "created": time.time(),
    }
    if FAULT == "lost_on_restart":
        memory_events.append(record)  # acknowledged but not durable
        return jsonify({"accepted": True})
    # Idempotent by event id. The double_decrement defect keys by delivery instead.
    row = record["id"] + (":" + uuid.uuid4().hex if FAULT == "double_decrement" else "")
    with connect() as db:
        db.execute(
            "INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?, 'pending', ?)",
            (row, record["id"], record["type"], record["order_id"], record["created"]),
        )
    return jsonify({"accepted": True})


def process(event):
    """Return True when the event is finished; False leaves it queued (order not committed yet)."""
    with connect() as db:
        order = db.execute("SELECT * FROM orders WHERE id = ?", (event["order_id"],)).fetchone()
        if event["type"] == "payment.processing":
            return True
        if order is None or not order["ready"]:
            return False
        if event["type"] == "payment.failed":
            db.execute(
                "UPDATE orders SET status = 'failed' WHERE id = ? AND status = 'pending'",
                (order["id"],),
            )
            return True
        db.execute("BEGIN IMMEDIATE")
        first = order["status"] == "pending"
        if first or FAULT == "double_decrement":
            db.execute("UPDATE orders SET status = 'paid' WHERE id = ?", (order["id"],))
            db.execute("UPDATE stock SET qty = qty - ? WHERE sku = ?", (order["qty"], order["sku"]))
        db.execute("COMMIT")
    if not first and FAULT == "double_decrement":
        ledger(
            "stock.decrement", {"order_id": order["id"], "sku": order["sku"], "qty": order["qty"]}
        )
    return True


def finalize():
    """Send each effect of a paid order once; resumes after a restart."""
    with connect() as db:
        paid = db.execute("SELECT * FROM orders WHERE status = 'paid' AND notified = 0").fetchall()
    for order in paid:
        oid = order["id"]
        ledger("payment.capture", {"order_id": oid})
        ledger("stock.decrement", {"order_id": oid, "sku": order["sku"], "qty": order["qty"]})
        call("PUT", f"/objects/receipts/{oid}.txt", raw=f"receipt {oid}".encode())
        call("POST", "/jobs/enqueue", {"order_id": oid, "queue": "fulfillment", "kind": "pack"})
        if FAULT != "email_early":
            email(order)
        with connect() as db:
            db.execute("UPDATE orders SET notified = 1 WHERE id = ?", (oid,))


def worker():
    while True:
        time.sleep(0.05)
        try:
            with work:
                cutoff = time.time() - WORKER_DELAY
                if FAULT == "lost_on_restart":
                    for event in [e for e in memory_events if e["created"] <= cutoff]:
                        if process(event):
                            memory_events.remove(event)
                else:
                    with connect() as db:
                        rows = db.execute(
                            "SELECT * FROM events WHERE status = 'pending' AND created <= ? ORDER BY created",
                            (cutoff,),
                        ).fetchall()
                    for row in rows:
                        if process(dict(row)):
                            with connect() as db:
                                db.execute(
                                    "UPDATE events SET status = 'done' WHERE row = ?", (row["row"],)
                                )
                        finalize()
                finalize()
        except Exception:  # noqa: BLE001 - keep the worker alive; the event stays queued
            time.sleep(0.2)


@app.get("/orders/<order_id>")
def order(order_id):
    with connect() as db:
        row = db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    return (jsonify(dict(row)), 200) if row else (jsonify({"error": "not_found"}), 404)


@app.get("/stock/<sku>")
def stock(sku):
    with connect() as db:
        row = db.execute("SELECT qty FROM stock WHERE sku = ?", (sku,)).fetchone()
    return jsonify({"sku": sku, "qty": row["qty"] if row else None})


if __name__ == "__main__":
    guard(BASE)
    init()
    threading.Thread(target=worker, daemon=True).start()
    app.run(host="127.0.0.1", port=PORT, threaded=True)
