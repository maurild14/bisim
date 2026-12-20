import os

import psycopg

ORDERS = """
SELECT pg_advisory_xact_lock(1);
CREATE TABLE IF NOT EXISTS products (
  sku text PRIMARY KEY, name text NOT NULL, stock integer NOT NULL CHECK (stock >= 0));
CREATE TABLE IF NOT EXISTS orders (
  id bigserial PRIMARY KEY, request_id text NOT NULL UNIQUE,
  sku text NOT NULL REFERENCES products(sku), quantity integer NOT NULL CHECK (quantity > 0),
  email text NOT NULL, status text NOT NULL DEFAULT 'pending',
  created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS notifications (
  id bigserial PRIMARY KEY, order_id bigint NOT NULL REFERENCES orders(id),
  email text NOT NULL, kind text NOT NULL, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS outbox (
  id bigserial PRIMARY KEY, order_id bigint NOT NULL REFERENCES orders(id), sent_at timestamptz);
INSERT INTO products VALUES ('lamp', 'Desk lamp', 500), ('mug', 'Enamel mug', 500)
  ON CONFLICT DO NOTHING
"""

QUEUE = """
SELECT pg_advisory_xact_lock(1);
CREATE TABLE IF NOT EXISTS jobs (
  id bigserial PRIMARY KEY, order_id bigint NOT NULL, attempts integer NOT NULL DEFAULT 0,
  claimed_until timestamptz NOT NULL DEFAULT now())
"""


def orders(**options):
    return psycopg.connect(os.environ["ORDERS_URL"], **options)


def queue(**options):
    return psycopg.connect(os.environ["QUEUE_URL"], autocommit=True, **options)


def migrate():
    with orders() as db:
        db.execute(ORDERS)
    with queue() as db:
        db.execute(QUEUE)
