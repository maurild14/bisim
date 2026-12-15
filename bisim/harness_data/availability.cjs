// Trusted stdin program for the network-isolated pilot image.
const { createServer } = require("node:http");
const { once } = require("node:events");
const { chromium } = require("playwright-core");

function available(side) {
  if (side === "source") {
    const copies = [["north", true], ["south", true], ["north", false]];
    return copies.filter(([branch, free]) => branch === "north" && free).length;
  }
  const north = { total: 2, out: 1 };
  return north.total - north.out;
}

async function observe(side, release) {
  const server = createServer((request, response) => {
    const check = request.url === "/release";
    if (request.method !== "GET" || (!check && request.url !== "/availability")) {
      return response.writeHead(403).end();
    }
    response.writeHead(200, {
      "Content-Type": "text/html; charset=UTF-8",
      "Content-Security-Policy": "default-src 'none'; form-action 'none'; base-uri 'none'",
      "Cache-Control": "no-store",
      ETag: release,
    });
    const value = check ? "ready" : available(side);
    response.end('<output aria-label="Available">' + value + "</output>");
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  let browser;
  try {
    const origin = "http://127.0.0.1:" + server.address().port;
    browser = await chromium.launch({
      executablePath: "/usr/bin/chromium-browser",
      args: ["--disable-background-networking", "--disable-dev-shm-usage"],
      timeout: 5000,
    });
    const context = await browser.newContext({
      serviceWorkers: "block", acceptDownloads: false, javaScriptEnabled: false,
    });
    const page = await context.newPage();
    let expected;
    let blocked = false;
    await context.route("**/*", async (route) => {
      const request = route.request();
      if (request.url() !== expected || request.method() !== "GET" ||
          !request.isNavigationRequest() || request.frame() !== page.mainFrame()) {
        blocked = true;
        return route.abort();
      }
      expected = null;
      // A redirect can skip the route handler. Refuse it before Chromium sees it.
      const response = await route.fetch({ maxRedirects: 0, timeout: 2000 });
      if (response.status() !== 200 || response.headers().etag !== release ||
          "location" in response.headers()) {
        return route.abort();
      }
      return route.fulfill({ response });
    });
    page.setDefaultTimeout(2500);
    async function read(path) {
      const url = origin + path;
      expected = url;
      await page.goto(url);
      if (blocked || page.url() !== url || expected !== null) throw Error();
      return page.getByLabel("Available", { exact: true }).innerText();
    }
    if (await read("/release") !== "ready") throw Error();
    const count = await read("/availability");
    if (await read("/release") !== "ready") throw Error();
    return count;
  } finally {
    server.close();
    server.closeAllConnections();
    await browser?.close();
  }
}

async function main() {
  const [channel, side, release] = process.argv.slice(2);
  const count = channel === "browser" ? await observe(side, release) : available(side);
  if (!/^[012]$/.test(String(count))) throw Error();
  process.stdout.write(String(count));
}

main().catch(() => { process.exitCode = 1; });
