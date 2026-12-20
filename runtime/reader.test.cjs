const assert = require("node:assert/strict");
const { mkdtempSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { DatabaseSync } = require("node:sqlite");
const test = require("node:test");
const { readOrders, readEvidence } = require("./reader.cjs");

function fixture(t, setup) {
  const directory = mkdtempSync(join(tmpdir(), "bisim-reader-"));
  t.after(() => rmSync(directory, { recursive: true }));
  const path = join(directory, "orders.sqlite");
  const db = new DatabaseSync(path);
  try {
    db.exec(setup);
  } finally {
    db.close();
  }
  return path;
}

const table = "CREATE TABLE orders (id INTEGER PRIMARY KEY, amount, quantity, currency, sku);";
const insert = "INSERT INTO orders VALUES (NULL, 9000, 1, 'USD', 'SKU-01');";

test("the checkout broker refuses unknown capabilities and caller paths", () => {
  for (const reader of ["postgres", "constructor", "sqlite/path", null]) {
    assert.throws(() => readEvidence(reader, "orders"), /missing_reader/);
  }
  assert.throws(() => readEvidence("sqlite", "other"), /missing_reader/);
  assert.throws(() => readEvidence("sqlite", "orders", "override"), /missing_reader/);
});

function report(path) {
  // Check the evidence as received by the coordinator over JSON.
  return JSON.parse(JSON.stringify(readOrders(path)));
}

test("preserves distinct saved rows with the same values", t => {
  const order = { amount: 9000, quantity: 1, currency: "USD", sku: "SKU-01" };
  assert.deepEqual(report(fixture(t, table + insert.repeat(2))), [order, order]);
});

test("refuses a view that supplies constant values", t => {
  const view = "CREATE VIEW orders(id, amount, quantity, currency, sku) AS "
    + "SELECT 1, 9000, 1, 'USD', 'SKU-01'";
  assert.throws(() => readOrders(fixture(t, view)), /invalid_evidence/);
});

test("refuses a generated amount", t => {
  const generated = "CREATE TABLE orders (id, amount AS (9000), quantity, currency, sku)";
  assert.throws(() => readOrders(fixture(t, generated)), /invalid_evidence/);
});

test("withholds arbitrary values and unsafe numbers", t => {
  const data = "INSERT INTO orders VALUES (1, '9000', 9007199254740992, 'EUR', 'private-marker')";
  assert.deepEqual(report(fixture(t, table + data)), [
    { amount: null, quantity: null, currency: "XXX", sku: "other" },
  ]);
});

test("refuses to report a truncated count", t => {
  assert.throws(() => readOrders(fixture(t, table + insert.repeat(65))), /invalid_evidence/);
});
