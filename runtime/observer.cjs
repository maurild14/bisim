// This process lives outside the store container. Only the network namespace
// (loopback) and a read-only view of that run's data volume are shared.
const { createHash } = require("node:crypto");
const { readOrders } = require("./reader.cjs");
const { setTimeout: delay } = require("node:timers/promises");
const { chromium } = require("playwright-core");

const origin = "http://127.0.0.1:3000";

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

function collectOrders(out, reader) {
  if (reader !== "sqlite") {
    out.issue = "missing_reader";
    return;
  }
  try {
    out.orders = readOrders("/data/orders.sqlite");
  } catch (error) {
    out.issue = error.message === "invalid_evidence" ? "invalid_evidence" : "missing_reader";
  }
}

function launch() {
  return chromium.launch({
    executablePath: "/usr/bin/chromium-browser",
    args: ["--disable-background-networking", "--disable-dev-shm-usage"],
  });
}

async function observe(browser, flow, saveAction, reader, prepare, {direct, preview} = {}) {
  const out = {review:null, confirmation:null, orders:null, screenshot:null, issue:null, trace:[]};
  const context = await browser.newContext({
    locale: "en-US", timezoneId: "UTC", serviceWorkers: "block",
    viewport: {width: 1024, height: 768}, reducedMotion: "reduce",
    acceptDownloads: false,
  });
  try {
    await context.route("**/*", route => {
      const url = new URL(route.request().url());
      if (preview && route.request().method() !== "GET") return route.abort();
      return url.origin === origin ? route.continue() : route.abort();
    });
    const page = await context.newPage();
    const inspect = preview?.(page);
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
    const start = performance.now();
    const record = (step, total, network = null) => {
      out.trace.push({step, elapsed_ms: Math.round(performance.now() - start), total, network});
    };
    await page.goto(origin, {waitUntil: "domcontentloaded"});
    // Only the warm-service measurement harness supplies a setup sequence.
    if (prepare) await prepare(page);
    await click(flow === "wholesale" ? "Wholesale" : "Retail");
    record("select_customer", await money());
    if (inspect) out.route = await inspect();
    if (!direct) {
      await click("Review order");
      record("review_initial", await money());
      await click("Back");
      record("back", await money());
    }
    await click("Review order");
    out.review = await money();
    record("review", out.review);
    if (preview) {
      await page.getByRole("button", {name: saveAction, exact: true}).click({trial: true});
      out.mapped = true;
      return out;
    }
    // Both pilot APIs return 201 only after COMMIT. If the confirmation UI
    // breaks, this response still lets us read independently without retrying.
    let committed = false;
    page.on("response", response => {
      if (response.url() !== origin + "/api/orders" || response.request().method() !== "POST") return;
      if (out.trace.at(-1).step === "review") {
        record("save", out.review, {
          method: "POST", operation: "create_order", status: response.status(),
        });
      }
      if (response.status() === 201) committed = true;
    });
    await click(saveAction);
    try {
      await page.getByRole("heading", {name: "Order confirmed", exact: true}).waitFor();
      if (out.trace.at(-1).step === "review") record("save", out.review);
      out.confirmation = await money();
      record("confirm", out.confirmation);
    } finally {
      if (committed || out.confirmation !== null) collectOrders(out, reader);
    }
    // Only a digest of the approved synthetic screen may leave the container.
    if (page.url() === origin + "/") {
      const png = await page.screenshot({animations: "disabled"});
      out.screenshot = createHash("sha256").update(png).digest("hex");
    }
  } catch (error) {
    if (error.message.includes("strict mode violation")) out.issue = "ambiguous";
    else if (error.name === "TimeoutError") out.issue = "timeout";
    else if (error.message === "invalid_evidence") out.issue = "invalid_evidence";
    else out.issue = "unavailable";
  } finally {
    await context.close();
  }
  return out;
}

async function main() {
  await ready();
  const browser = await launch();
  try {
    const [flow, saveAction, reader] = process.argv.slice(2);
    process.stdout.write(JSON.stringify(await observe(browser, flow, saveAction, reader)));
  } finally {
    await browser.close();
  }
}

if (require.main === module) {
  main().catch(() => {
    process.exitCode = 1;
  });
}

module.exports = { ready, launch, observe };
