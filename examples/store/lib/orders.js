import { DatabaseSync } from "node:sqlite";
import { item, quote } from "./catalog";

export function placeOrder(tier) {
  const { total } = quote(tier);
  const db = new DatabaseSync("/data/orders.sqlite");
  try {
    db.exec("BEGIN IMMEDIATE");
    db.exec(`
      CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY,
        amount INTEGER NOT NULL,
        currency TEXT NOT NULL,
        sku TEXT NOT NULL,
        quantity INTEGER NOT NULL
      )
    `);
    const insert = db.prepare("INSERT INTO orders (amount, currency, sku, quantity) VALUES (?, ?, ?, ?)");
    insert.run(total, item.currency, item.sku, item.quantity);
    insert.run(total, item.currency, item.sku, item.quantity);
    db.exec("COMMIT");
  } catch (error) {
    if (db.isTransaction) db.exec("ROLLBACK");
    throw error;
  } finally {
    db.close();
  }
}
