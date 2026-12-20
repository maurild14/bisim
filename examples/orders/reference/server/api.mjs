import express from "express";
import { migrate, orders, queue, transaction } from "./schema.mjs";

const app = express();
app.use(express.json());

// An order and its outbox row commit together. Sending twice is safe: the worker is idempotent.
async function relay() {
  await transaction(orders, async (tx) => {
    const { rows } = await tx.query(
      "SELECT id, order_id FROM outbox WHERE sent_at IS NULL ORDER BY id LIMIT 50 FOR UPDATE",
    );
    for (const row of rows) {
      await queue.query("INSERT INTO jobs (order_id) VALUES ($1)", [row.order_id]);
      await tx.query("UPDATE outbox SET sent_at = now() WHERE id = $1", [row.id]);
    }
  });
}

app.get("/api/products", async (_req, res) => {
  res.json((await orders.query("SELECT sku, name, stock FROM products ORDER BY sku")).rows);
});

app.get("/api/orders", async (_req, res) => {
  const { rows } = await orders.query(
    "SELECT id::int, sku, quantity, email, status FROM orders ORDER BY id DESC LIMIT 50",
  );
  res.json(rows);
});

app.post("/api/orders", async (req, res) => {
  const { requestId, sku, quantity, email } = req.body ?? {};
  if (
    ![requestId, sku, email].every((v) => typeof v === "string" && v && v.length <= 200) ||
    !Number.isInteger(quantity) || quantity < 1 || quantity > 10
  ) {
    return res.status(400).json({ error: "invalid_order" });
  }
  if (!(await orders.query("SELECT 1 FROM products WHERE sku = $1", [sku])).rowCount) {
    return res.status(404).json({ error: "unknown_product" });
  }
  const created = await transaction(orders, async (tx) => {
    const { rows } = await tx.query(
      `INSERT INTO orders (request_id, sku, quantity, email) VALUES ($1, $2, $3, $4)
       ON CONFLICT (request_id) DO NOTHING RETURNING id::int, status`,
      [requestId, sku, quantity, email],
    );
    if (rows[0]) await tx.query("INSERT INTO outbox (order_id) VALUES ($1)", [rows[0].id]);
    return rows[0];
  });
  if (created) {
    await relay().catch(() => {}); // The interval retries.
    return res.status(202).json(created);
  }
  const same = "SELECT id::int, status FROM orders WHERE request_id = $1";
  res.json((await orders.query(same, [requestId])).rows[0]);
});

await migrate();
setInterval(() => relay().catch(() => {}), 1000);
app.listen(Number(process.env.PORT ?? 8080), "0.0.0.0");
