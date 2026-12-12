"""Field Paper Supply checkout for the isolated synthetic store."""

import sqlite3
from contextlib import closing

from flask import Flask, abort, render_template, request

app = Flask(__name__, static_folder=None)
TIERS = ("Wholesale", "Retail")
SKU, QUANTITY, CURRENCY = "SKU-01", 1, "USD"
SUBTOTAL = 10_000 * QUANTITY
INSERT = "INSERT INTO orders (amount, currency, sku, quantity) VALUES (?, ?, ?, ?)"


def quote(tier):
    discount = (SUBTOTAL + 5) // 10 if tier == "Wholesale" else 0
    return {"subtotal": SUBTOTAL, "discount": discount, "total": SUBTOTAL - discount}


@app.template_filter()
def dollars(cents):
    return f"${cents // 100}.{cents % 100:02d}"


@app.get("/")
def checkout():
    return render_template("checkout.html", quotes={tier: quote(tier) for tier in TIERS})


@app.post("/api/orders")
def place_order():
    order = request.get_json(silent=True)
    if not isinstance(order, dict) or order.get("tier") not in TIERS:
        abort(400)
    tier = order["tier"]
    amount = quote(tier)["total"]
    with closing(sqlite3.connect("/data/orders.sqlite")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY,
                amount INTEGER NOT NULL,
                currency TEXT NOT NULL,
                sku TEXT NOT NULL,
                quantity INTEGER NOT NULL
            )
        """)
        db.execute(INSERT, (amount, CURRENCY, SKU, QUANTITY))
    return "", 201


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=3000, debug=False, use_reloader=False)
