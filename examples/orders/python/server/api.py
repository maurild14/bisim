import os
import threading
import time

import psycopg
from flask import Flask, jsonify, request
from psycopg.rows import dict_row

from schema import migrate, orders, queue

app = Flask(__name__)


def relay():
    """An order and its outbox row commit together. Sending twice is safe."""
    with orders() as db, queue() as jobs:
        rows = db.execute(
            "SELECT id, order_id FROM outbox WHERE sent_at IS NULL ORDER BY id LIMIT 50 FOR UPDATE"
        ).fetchall()
        for row, order in rows:
            jobs.execute("INSERT INTO jobs (order_id) VALUES (%s)", (order,))
            db.execute("UPDATE outbox SET sent_at = now() WHERE id = %s", (row,))


def try_relay():
    try:
        relay()
    except psycopg.Error:
        pass  # The loop retries.


def relay_loop():
    while True:
        try_relay()
        time.sleep(1)


@app.get("/api/products")
def products():
    with orders(row_factory=dict_row) as db:
        return jsonify(
            db.execute("SELECT sku, name, stock FROM products ORDER BY sku").fetchall()
        )


@app.get("/api/orders")
def listing():
    with orders(row_factory=dict_row) as db:
        rows = db.execute(
            "SELECT id, sku, quantity, email, status FROM orders ORDER BY id DESC LIMIT 50"
        ).fetchall()
    return jsonify(rows)


@app.post("/api/orders")
def create():
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    texts = [body.get(name) for name in ("requestId", "sku", "email")]
    quantity = body.get("quantity")
    if (
        not all(isinstance(v, str) and 0 < len(v) <= 200 for v in texts)
        or type(quantity) is not int
        or not 1 <= quantity <= 10
    ):
        return jsonify(error="invalid_order"), 400
    key, sku, email = texts
    with orders(row_factory=dict_row) as db:
        if not db.execute("SELECT 1 FROM products WHERE sku = %s", (sku,)).fetchone():
            return jsonify(error="unknown_product"), 404
        created = db.execute(
            "INSERT INTO orders (request_id, sku, quantity, email) VALUES (%s, %s, %s, %s)"
            " ON CONFLICT (request_id) DO NOTHING RETURNING id, status",
            (key, sku, quantity, email),
        ).fetchone()
        if created:
            db.execute("INSERT INTO outbox (order_id) VALUES (%s)", (created["id"],))
        else:
            same = "SELECT id, status FROM orders WHERE request_id = %s"
            return jsonify(db.execute(same, (key,)).fetchone())
    try_relay()
    return jsonify(created), 202


if __name__ == "__main__":
    migrate()
    threading.Thread(target=relay_loop, daemon=True).start()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), threaded=True)
