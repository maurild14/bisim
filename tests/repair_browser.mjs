// Inspect an actual verified proposal without logging the capability or the diff.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chromium } from "../viewer/node_modules/playwright/index.mjs";

const { link, client } = JSON.parse(readFileSync(0, "utf8"));
const browser = await chromium.launch();
let stage = "open";
try {
  const page = await browser.newPage({
    reducedMotion: "reduce",
    serviceWorkers: "block",
  });
  const button = (name) => page.getByRole("button", { name, exact: true });
  const origin = new URL(link).origin;
  const calls = [];
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.abort();
    calls.push(url.pathname);
    return route.continue();
  });
  await page.goto(link);
  await button("More options").click();
  await page.getByRole("menuitem", { name: "Supervised repair" }).click();
  stage = "proposal";
  const dialog = page.getByRole("dialog", { name: "Supervised repair" });
  await dialog.getByText("Ready for review", { exact: true }).waitFor();
  const diff = dialog.getByRole("region", { name: "Proposed changes" });
  await diff.waitFor();
  assert.ok((await diff.innerText()).includes("@@"));
  assert.ok((await dialog.innerText()).includes(client === "codex" ? "Codex" : "Claude Code"));
  stage = "confirmation";
  await button("Apply patch").click();
  await button("Confirm apply").waitFor();
  await button("Back").click();
  assert.ok(!calls.includes("/api/repairapply"));
  stage = "linked report";
  await dialog.getByRole("button", { name: /^Open required suite report/ }).click();
  await page.waitForURL(/#report\/[a-f0-9]{32}$/);
  await page.getByText(/Temporary candidate copy/i).first().waitFor({timeout:5000});
  assert.equal(await button("Run again").count(), 0);
  process.stdout.write("verified");
} catch {
  process.stdout.write(stage);
  process.exitCode = 1;
} finally {
  await browser.close();
}
