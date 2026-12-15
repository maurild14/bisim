const { DatabaseSync } = require("node:sqlite");

function readOrders(path) {
  const db = new DatabaseSync(path, { readOnly: true });
  try {
    // Check the schema and read the rows in the same snapshot. Views and
    // generated columns can produce a receipt without storing its values.
    db.exec("PRAGMA trusted_schema = OFF; PRAGMA query_only = ON; BEGIN");
    const table = db.prepare("PRAGMA main.table_list('orders')").get();
    const columns = db.prepare("PRAGMA main.table_xinfo('orders')").all();
    const fields = ["id", "amount", "quantity", "currency", "sku"];
    if (table?.type !== "table" || !fields.every(field =>
      columns.some(column => column.name === field && column.hidden === 0)
    )) throw new Error("invalid_evidence");

    // SQLite permits arbitrary storage classes in ordinary integer columns.
    // Only safe integers, fixed identifiers and null may cross the boundary.
    const rows = db.prepare(`
      SELECT
        CASE WHEN typeof(amount) = 'integer' AND amount BETWEEN -9007199254740991 AND 9007199254740991
          THEN amount END AS amount,
        CASE WHEN typeof(quantity) = 'integer' AND quantity BETWEEN -9007199254740991 AND 9007199254740991
          THEN quantity END AS quantity,
        CASE WHEN typeof(currency) = 'text' AND currency GLOB '[A-Z][A-Z][A-Z]'
          THEN CASE WHEN currency COLLATE BINARY = 'USD' THEN 'USD' ELSE 'XXX' END END AS currency,
        CASE WHEN typeof(sku) = 'text' AND length(trim(sku)) > 0
          THEN CASE WHEN sku COLLATE BINARY = 'SKU-01' THEN 'SKU-01' ELSE 'other' END END AS sku
      FROM main.orders ORDER BY id LIMIT 65
    `).all();
    // A truncated list would be reported as an exact count by the comparator.
    if (rows.length > 64) throw new Error("invalid_evidence");
    return rows;
  } finally {
    db.close();
  }
}

// Only the trusted checkout profile can grant this capability. The browser
// cannot choose a database, table, query or path in the observer container.
function readEvidence(reader, projection) {
  if (arguments.length !== 2 || reader !== "sqlite" || projection !== "orders") {
    throw new Error("missing_reader");
  }
  return readOrders("/data/orders.sqlite");
}

module.exports = { readEvidence, readOrders };
