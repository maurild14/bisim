// Inspect an actual verified proposal without logging the capability or the diff.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chromium } from "../viewer/node_modules/playwright/index.mjs";

const { link, client, launch } = JSON.parse(readFileSync(0, "utf8"));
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
  const dialog = page.getByRole("dialog", { name: "Supervised repair" });
  const name = client === "codex" ? "Codex" : "Claude Code";
  if (launch) {
    stage = "authorize";
    await button(`Start ${name} session`).click();
  }
  stage = "proposal";
  await dialog.getByText("Ready for review", { exact: true }).waitFor({ timeout: 105000 });
  assert.equal(calls.filter((p) => p === "/api/repairstart").length, launch ? 1 : 0);
  const diff = dialog.getByRole("region", { name: "Proposed changes" });
  await diff.waitFor();
  assert.ok((await diff.innerText()).includes("@@"));
  assert.ok((await dialog.innerText()).includes(name));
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
