// This process lives outside the store container. Only the network namespace
// (loopback) and a read-only view of that run's data volume are shared.
const { createHash } = require("node:crypto");
const { DatabaseSync } = require("node:sqlite");
const { setTimeout: delay } = require("node:timers/promises");
const { chromium } = require("playwright-core");

const origin = "http://127.0.0.1:3000";
const [flow, router, reader] = process.argv.slice(2);

async function ready() {
  const stop = Date.now() + 45000;
  while (Date.now() < stop) {
    try {
      const response = await fetch(origin, {
        redirect: "error",
        signal: AbortSignal.timeout(20000),
      });
      await response.body?.cancel();
      if (response.ok) return;
    } catch {
      // The isolated server may still be starting.
    }
    await delay(200);
  }
  throw new Error("unavailable");
}

function readOrders() {
  const db = new DatabaseSync("/data/orders.sqlite", { readOnly: true });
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

function collectOrders(out) {
  if (reader !== "sqlite") {
    out.issue = "missing_reader";
    return;
  }
  try {
    out.orders = readOrders();
  } catch (error) {
    out.issue = error.message === "invalid_evidence" ? "invalid_evidence" : "missing_reader";
  }
}

async function observe(out) {
  await ready();
  const browser = await chromium.launch({
    executablePath: "/usr/bin/chromium-browser",
    args: ["--disable-background-networking", "--disable-dev-shm-usage"],
  });
  try {
    const context = await browser.newContext({
      locale: "en-US", timezoneId: "UTC", serviceWorkers: "block",
      viewport: {width: 1024, height: 768}, reducedMotion: "reduce",
      acceptDownloads: false,
    });
    await context.route("**/*", route => {
      const url = new URL(route.request().url());
      return url.origin === origin ? route.continue() : route.abort();
    });
    const page = await context.newPage();
    page.setDefaultTimeout(15000);
    await page.clock.setFixedTime(new Date("2026-01-01T12:00:00Z"));
    const click = name => page.getByRole("button", {name, exact: true}).click();
    const money = async () => {
      const total = page.getByTestId("total");
      await total.waitFor({state: "visible"});
      const match = /^\$(\d{1,7})\.(\d{2})$/.exec((await total.innerText()).trim());
      if (!match) throw new Error("invalid_evidence");
      return Number(match[1]) * 100 + Number(match[2]);
    };
    await page.goto(origin, {waitUntil: "domcontentloaded"});
    await click(flow === "wholesale" ? "Wholesale" : "Retail");
    await click("Review order");
    await click("Back");
    await click("Review order");
    out.review = await money();
    // Both pilot APIs return 201 only after COMMIT. If the confirmation UI
    // breaks, this response still lets us read independently without retrying.
    let committed = false;
    page.on("response", response => {
      if (response.url() === origin + "/api/orders" && response.request().method() === "POST"
          && response.status() === 201) committed = true;
    });
    await click(router === "pages" ? "Save" : "Confirm purchase");
    try {
      await page.getByRole("heading", {name: "Order confirmed", exact: true}).waitFor();
      out.confirmation = await money();
    } finally {
      if (committed || out.confirmation !== null) collectOrders(out);
    }
    // Only a digest of the approved synthetic screen may leave the container.
    if (page.url() === origin + "/") {
      const png = await page.screenshot({animations: "disabled"});
      out.screenshot = createHash("sha256").update(png).digest("hex");
    }
  } finally {
    await browser.close();
  }
}

(async () => {
  const out = {review:null, confirmation:null, orders:null, screenshot:null, issue:null};
  try {
    await observe(out);
  } catch (error) {
    if (error.message.includes("strict mode violation")) out.issue = "ambiguous";
    else if (error.name === "TimeoutError") out.issue = "timeout";
    else if (error.message === "invalid_evidence") out.issue = "invalid_evidence";
    else out.issue = "unavailable";
  }
  process.stdout.write(JSON.stringify(out));
})();
