// Benchmark-only helpers for the two fixed, synthetic Git snapshots.
// The store can reset only its own tmpfs. Only the observer emits evidence.
const { createInterface } = require("node:readline");

function reset(name) {
  const { rmSync } = require("node:fs");
  const path = "/data/orders.sqlite";
  for (const suffix of ["", "-journal", "-wal", "-shm"]) rmSync(path + suffix, {force: true});
  if (!name) return;
  const duplicate = "INSERT INTO orders VALUES (NULL, NEW.amount, NEW.currency, NEW.sku, NEW.quantity);";
  const faults = {
    cent_up: "UPDATE orders SET amount = amount + 1;",
    cent_down: "UPDATE orders SET amount = amount - 1;",
    wrong_tier: "UPDATE orders SET amount = 19000 - amount;",
    zero_amount: "UPDATE orders SET amount = 0;",
    missing: "DELETE FROM orders;",
    duplicate,
    triplicate: duplicate.repeat(2),
    wrong_currency: "UPDATE orders SET currency = 'EUR';",
    wrong_item: "UPDATE orders SET sku = 'SKU-02';",
    double_quantity: "UPDATE orders SET quantity = quantity * 2;",
  };
  if (!Object.hasOwn(faults, name)) throw new Error("Unknown fault");
  const { DatabaseSync } = require("node:sqlite");
  const db = new DatabaseSync(path);
  try {
    db.exec(`CREATE TABLE orders (
      id INTEGER PRIMARY KEY, amount INTEGER NOT NULL, currency TEXT NOT NULL,
      sku TEXT NOT NULL, quantity INTEGER NOT NULL
    );
    CREATE TRIGGER mutation AFTER INSERT ON orders WHEN NEW.id = 1
      BEGIN ${faults[name]} END;`);
  } finally {
    db.close();
  }
}

async function main() {
  // Attach stdin only once the consumer is ready. Eager readline listeners can
  // otherwise discard the first request while Chromium is launching.
  const input = () => createInterface({input: process.stdin, terminal: false});
  if (process.argv[1] === "reset") {
    for await (const line of input()) {
      reset(JSON.parse(line));
      console.log("true");
    }
    return;
  }
  const { ready, launch, observe } = require("/opt/bisim/observer.cjs");
  await ready();
  const browser = await launch();
  try {
    for await (const line of input()) {
      const { flow, path, action } = JSON.parse(line);
      const other = flow === "wholesale" ? "Retail" : "Wholesale";
      const tier = flow === "wholesale" ? "Wholesale" : "Retail";
      const setup = {
        direct: [],
        switch: [other],
        reselect: [tier, other],
        revisit: [tier, "Review order", "Back"],
        correct: [other, "Review order", "Back"],
      };
      const out = await observe(browser, flow, action, "sqlite", async page => {
        for (const name of setup[path]) {
          await page.getByRole("button", {name, exact: true}).click();
        }
      });
      console.log(JSON.stringify(out));
    }
  } finally {
    await browser.close();
  }
}

main().catch(() => process.exit(1));
