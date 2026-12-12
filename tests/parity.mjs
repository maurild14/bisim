// Only the parent test receives the one-word result. Never log the session URL,
// report, Playwright errors, screenshots, or browser profile locations.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chromium } from "../viewer/node_modules/playwright/index.mjs";

async function check(browser) {
  const { link, report } = JSON.parse(readFileSync(0, "utf8"));
  const flask = report.plan.candidate.router === "flask";
  const saved = flask ? "$90.00" : "$100.00";
  const { origin } = new URL(link);
  const page = await browser.newPage({
    serviceWorkers: "block",
    reducedMotion: "reduce",
  });
  let unexpected = false;
  await page.route("**/*", (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (
      url.origin !== origin ||
      (req.method() !== "GET" &&
        !["/api/history", "/api/read"].includes(url.pathname))
    ) {
      unexpected = true;
      return route.abort();
    }
    return route.continue();
  });
  const [reply] = await Promise.all([
    page.waitForResponse(origin + "/api/read"),
    page.goto(link),
  ]);
  assert.equal(reply.status(), 200);
  assert.deepEqual((await reply.json()).run, report);
  await page.getByRole("heading", { name: "Wholesale checkout" }).waitFor();
  assert.equal(new URL(page.url()).hash, "#run/" + report.id + "/wholesale");
  assert.equal(
    await page.locator(".compare .sr-only").textContent(),
    flask ? "Pass" : "Regression",
  );
  assert.deepEqual(await page.locator(".notice").allTextContents(), [
    "Retail omitted",
  ]);
  assert.deepEqual(
    await page.locator(".desktop .screen strong").allTextContents(),
    ["$90.00", "$90.00"],
  );
  const totals = page.locator(".stat strong");
  assert.deepEqual(await totals.allTextContents(), ["$90.00", saved]);
  assert.deepEqual(
    await page.locator(".stat .mismatch").allTextContents(),
    flask ? [] : ["$100.00"],
  );
  const step = page.locator(".stepper [role=status]");
  assert.match(await step.textContent(), /^Save\s+5 \/ 6$/);
  const evidence = page.getByRole("button", { name: "View evidence" });
  await evidence.click();
  const dialog = page.getByRole("dialog", { name: "Save" });
  const stored = dialog.getByRole("row", { name: /^Stored / });
  await stored.waitFor();
  assert.deepEqual(await stored.getByRole("cell").allTextContents(), [
    "$90.00",
    saved,
  ]);
  await dialog.getByRole("tab", { name: "Trace" }).click();
  assert.equal(
    await dialog.getByText("POST · 201", { exact: true }).count(),
    2,
  );
  await dialog.getByRole("tab", { name: "Rule" }).click();
  await dialog
    .getByText(flask ? "Matched" : "Save · amount", { exact: true })
    .waitFor();
  for (const side of ["reference", "candidate"]) {
    const commit = report.plan[side].revision;
    assert.equal(await dialog.getByText(commit, { exact: true }).count(), 1);
  }
  await page.keyboard.press("Escape");
  await dialog.waitFor({ state: "hidden" });
  await page
    .locator("button:focus")
    .filter({ hasText: "View evidence" })
    .waitFor();
  await page.getByRole("button", { name: "Previous step" }).click();
  assert.match(await step.textContent(), /^Review\s+4 \/ 6$/);
  assert.deepEqual(await totals.allTextContents(), ["$90.00", "$90.00"]);
  await page.getByRole("button", { name: "Next step" }).click();
  assert.deepEqual(await totals.allTextContents(), ["$90.00", saved]);
  await page.getByRole("button", { name: "More options" }).click();
  await page.getByRole("menuitem", { name: "Run report" }).click();
  await page.getByText("Reproduce", { exact: true }).click();
  const target = flask ? "flask" : "same-store";
  assert.equal(
    await page.locator("details[open] > code").textContent(),
    `bisim compare --reference ${report.plan.reference.revision} --target ${target} --candidate ${report.plan.candidate.revision} --flow wholesale`,
  );
  assert.equal(unexpected, false);
}

let browser;
try {
  browser = await chromium.launch();
  await check(browser);
  process.stdout.write("verified");
} catch {
  process.exitCode = 1;
} finally {
  await browser?.close();
}
