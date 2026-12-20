import { setTimeout as sleep } from "node:timers/promises";
import { migrate, orders, queue, transaction } from "./schema.mjs";

const CLAIM = `
  UPDATE jobs SET attempts = attempts + 1, claimed_until = now() + interval '5 seconds'
  WHERE id = (SELECT id FROM jobs WHERE claimed_until <= now()
              ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)
  RETURNING id, order_id`;

// Only a pending order has effects, so a redelivered job changes nothing.
async function confirm(orderId) {
  await transaction(orders, async (tx) => {
    const { rows } = await tx.query(
      `UPDATE orders SET status = 'confirmed' WHERE id = $1 AND status = 'pending'
       RETURNING sku, quantity, email`,
      [orderId],
    );
    if (!rows[0]) return;
    const { sku, quantity, email } = rows[0];
    await tx.query("UPDATE products SET stock = stock - $1 WHERE sku = $2", [quantity, sku]);
    await tx.query(
      "INSERT INTO notifications (order_id, email, kind) VALUES ($1, $2, 'confirmation')",
      [orderId, email],
    );
  });
}

await migrate();
for (;;) {
  try {
    const { rows } = await queue.query(CLAIM);
    if (rows[0]) {
      await confirm(rows[0].order_id);
      await queue.query("DELETE FROM jobs WHERE id = $1", [rows[0].id]);
      continue;
    }
  } catch {
    // The claim expires and the job is delivered again.
  }
  await sleep(200);
}
