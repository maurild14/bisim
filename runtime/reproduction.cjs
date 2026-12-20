// A separate entry point makes a stale image fail before any attempted Save.
const { ready, launch, observe } = require("./observer.cjs");

function preview(page) {
  const scripts = [];
  page.on("request", request => {
    if (request.resourceType() === "script") scripts.push(request);
  });
  return async () => {
    try {
      await page.waitForLoadState("load");
      if (page.url() !== "http://127.0.0.1:3000/" || !scripts.length) return null;
      const sizes = await Promise.all(scripts.map(request => request.sizes()));
      if (sizes.some(size => !(size.responseBodySize > 0))) return null;
      const title = (await page.title()).trim();
      const description = page.locator('meta[name="description" i]');
      const content = await description.count() === 1 && await description.getAttribute("content");
      return {
        script_body_bytes: sizes.reduce((sum, size) => sum + size.responseBodySize, 0),
        unnamed_buttons: await page.getByRole("button", {name: "", exact: true}).count(),
        missing_metadata: Number(!title) + Number(!content || !content.trim()),
      };
    } catch {
      // Missing diagnostics cannot decide whether the intent maps.
      return null;
    }
  };
}

async function main() {
  const [flow, action, mode] = process.argv.slice(2);
  if (!["direct", "preview-save"].includes(mode)) throw new Error("Unknown experiment");
  await ready();
  const browser = await launch();
  try {
    const options = mode === "direct" ? {direct: true} : {preview};
    const result = await observe(browser, flow, action, "sqlite", null, options);
    // Reduced paths are never canonical traces.
    result.steps = result.trace.map(event => event.step);
    delete result.trace;
    process.stdout.write(JSON.stringify(result));
  } finally {
    await browser.close();
  }
}

main().catch(() => {
  process.exitCode = 1;
});
