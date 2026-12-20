import time

import psycopg

from schema import migrate, orders, queue

CLAIM = """
UPDATE jobs SET attempts = attempts + 1, claimed_until = now() + interval '5 seconds'
WHERE id = (SELECT id FROM jobs WHERE claimed_until <= now()
            ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)
RETURNING id, order_id
"""


def confirm(order):
    """Only a pending order has effects, so a redelivered job changes nothing."""
    with orders() as db:
        row = db.execute(
            "UPDATE orders SET status = 'confirmed' WHERE id = %s AND status = 'pending'"
            " RETURNING sku, quantity, email",
            (order,),
        ).fetchone()
        if not row:
            return
        sku, quantity, email = row
        db.execute("UPDATE products SET stock = stock - %s WHERE sku = %s", (quantity, sku))
        db.execute(
            "INSERT INTO notifications (order_id, email, kind) VALUES (%s, %s, 'confirmation')",
            (order, email),
        )


def step():
    with queue() as jobs:
        row = jobs.execute(CLAIM).fetchone()
        if not row:
            return False
        job, order = row
        confirm(order)
        jobs.execute("DELETE FROM jobs WHERE id = %s", (job,))
        return True


if __name__ == "__main__":
    migrate()
    while True:
        try:
            worked = step()
        except psycopg.Error:
            worked = False  # The claim expires and the job is delivered again.
        if not worked:
            time.sleep(0.2)
