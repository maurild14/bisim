import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { fileURLToPath, pathToFileURL } from "node:url";
import { readFile } from "node:fs/promises";
import { example } from "../src/model.ts";

const root = fileURLToPath(new URL("../../", import.meta.url));
const button = (page, name) => page.getByRole("button", { name, exact: true });
let server, url;
test.beforeAll(async () => {
  server = spawn(
    process.env.BISIM_PYTHON || "python",
    ["-u", "-m", "tests.viewer_fixture"],
    { cwd: root, windowsHide: true, stdio: ["pipe", "pipe", "ignore"] },
  );
  const raw = await Promise.race([
    once(server.stdout, "data"),
    once(server, "exit"),
  ]);
  if (!Buffer.isBuffer(raw[0]))
    throw new Error("Install the trusted verifier wheel first.");
  url = raw[0].toString().trim();
});
test.afterAll(async () => {
  if (server?.exitCode === null) {
    const pending = once(server, "exit");
    server.stdin.end();
    await pending;
  }
});
test.beforeEach(async ({ page }) => {
  const external = [];
  page.on("request", (r) => {
    if (
      !r.url().startsWith(new URL(url).origin + "/") &&
      !r.url().startsWith("blob:") &&
      !r.url().startsWith("file:")
    )
      external.push(r.resourceType());
  });
  page.on("close", () => expect(external).toEqual([]));
  await page.goto(url.replace("&open=", "&open=home"));
  await expect(button(page, "Open project")).toBeVisible();
  expect(page.url().includes("session=")).toBe(false);
});
async function accessible(page) {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(
    results.violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
  ).toEqual([]);
}
async function fits(page) {
  const layout = await page.evaluate(() => {
    const heading = document.querySelector("h1").getBoundingClientRect();
    return {
      overflow: document.documentElement.scrollWidth > innerWidth,
      offset: Math.abs(heading.x + heading.width / 2 - innerWidth / 2),
    };
  });
  expect(layout.overflow).toBe(false);
  expect(layout.offset).toBeLessThan(1);
}
test("keyboard, focus return, revision preview and project-scoped setup", async ({
  page,
}) => {
  await accessible(page);
  await page.keyboard.press("Tab");
  const open = button(page, "Open project");
  await expect(open).toBeFocused();
  await expect(open).toHaveCSS("outline-width", "2px");
  await page.keyboard.press("Enter");
  await expect(button(page, "Run comparison")).toBeEnabled();
  await accessible(page);
  const ref = page.getByLabel("Reference revision");
  await ref.fill("feature/" + "a".repeat(175));
  await expect(page.getByRole("alert")).toBeVisible();
  await fits(page);
  await ref.fill("4968138");
  await button(page, "Pin for agents").click();
  await expect(button(page, "Pinned")).toBeVisible();
  const trigger = button(page, "Integrations");
  await trigger.click();
  const claude = page.getByRole("tab", { name: "Claude Code" });
  await page.getByRole("tab", { name: "Codex" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(claude).toHaveAttribute("aria-selected", "true");
  await expect(
    page.getByRole("checkbox", { name: "Share .mcp.json" }),
  ).not.toBeChecked();
  await page.keyboard.press("ArrowLeft");
  const selected = page.getByRole("tab", { selected: true });
  await expect(selected).toHaveText("Codex");
  await expect(selected).toHaveCSS("background-color", "rgb(255, 255, 255)");
  await expect(selected).toHaveCSS("color", "rgb(0, 0, 0)");
  await accessible(page);
  await button(page, "Review changes").click();
  await expect(page.getByText(".codex/config.toml")).toBeVisible();
  await button(page, "Back").click();
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
  await trigger.click();
  await button(page, "Review changes").click();
  await button(page, "Confirm changes").click();
  await expect(
    page.getByRole("heading", { name: "Connection test" }),
  ).toBeVisible();
  await expect(
    page.getByText("Test completed").locator("[aria-label=Yes]"),
  ).toHaveCount(1);
  await button(page, "Manage").click();
  await button(page, "Review changes").click();
  await button(page, "Confirm removal").click();
  await expect(
    page.getByText("MCP installed").locator("[aria-label=No]"),
  ).toHaveCount(1);
  await button(page, "Done").click();
  await page.keyboard.press("Control+k");
  await expect(page.getByRole("dialog", { name: "Run history" })).toBeVisible();
  await page.keyboard.press("Escape");
});
test("both homepage loops stay round as the entire ribbon moves", async ({
  page,
}) => {
  // Sample the inner and outer edges at nine angles on each circular end.
  // Allow space for the individual characters at the edge of a row.
  const logo = page.locator("canvas.paths");
  const frame = () =>
    logo.evaluate((el) => {
      const thumb = document.createElement("canvas");
      thumb.width = 100;
      thumb.height = 40;
      const ctx = thumb.getContext("2d");
      ctx.imageSmoothingQuality = "high";
      ctx.drawImage(el, 0, 0, 100, 40);
      const pixels = ctx.getImageData(0, 0, 100, 40).data;
      const alpha = Array.from({ length: 4000 }, (_, i) => pixels[4 * i + 3]);
      const { width, height } = el;
      const data = el.getContext("2d").getImageData(0, 0, width, height).data;
      const radii = [];
      for (const side of [-1, 1]) {
        for (let j = -4; j <= 4; j++) {
          const angle = (j * Math.PI) / 8;
          let outer = 0,
            inner = Infinity;
          for (let r = 110; r < 320; r++) {
            for (let delta = -7; delta <= 7; delta++) {
              const x = Math.round(
                width / 2 +
                  side * (462 + r * Math.cos(angle) - delta * Math.sin(angle)),
              );
              const y = Math.round(
                height / 2 + r * Math.sin(angle) + delta * Math.cos(angle),
              );
              if (data[(x + y * width) * 4 + 3] > 30) {
                outer = Math.max(outer, r);
                inner = Math.min(inner, r);
                break;
              }
            }
          }
          radii.push([inner, outer]);
        }
      }
      return { alpha, radii };
    });
  function movement(start, current) {
    const counts = [0, 0, 0, 0],
      moved = [0, 0, 0, 0];
    for (let i = 0; i < start.length; i++) {
      const quarter = (i >= 2000 ? 2 : 0) + (i % 100 >= 50 ? 1 : 0);
      if (start[i] > 12 || current[i] > 12) counts[quarter]++;
      if (Math.abs(start[i] - current[i]) > 12) moved[quarter]++;
    }
    return counts.map((n, i) => moved[i] / Math.max(1, n));
  }
  await page.evaluate(() => document.fonts.ready);
  await expect
    .poll(async () => (await frame()).alpha.filter((v) => v > 12).length)
    .toBeGreaterThan(400);
  const start = await frame();
  function checkArcs({ radii }) {
    expect(radii).toHaveLength(18);
    for (const [inside, outside] of radii) {
      expect(Math.abs(inside - 156)).toBeLessThan(10);
      expect(Math.abs(outside - 280)).toBeLessThan(10);
    }
  }
  checkArcs(start);
  // The coverage of the glyphs changes in all quarters, even with fixed edges.
  await expect
    .poll(async () => Math.min(...movement(start.alpha, (await frame()).alpha)))
    .toBeGreaterThan(0.4);
  checkArcs(await frame());
});
test("homepage infinity flow pauses across navigation and respects reduced motion", async ({
  page,
}) => {
  const logo = page.locator("canvas.paths");
  await expect(logo).toHaveAttribute("aria-hidden", "true");
  const frame = () => logo.evaluate((el) => el.toDataURL());
  const before = await frame();
  await expect.poll(async () => (await frame()) !== before).toBe(true);
  await button(page, "Pause background").click();
  await expect(button(page, "Resume background")).toBeVisible();
  await page.waitForTimeout(100);
  const paused = await frame();
  await page.waitForTimeout(280);
  expect((await frame()) === paused).toBe(true);
  await button(page, "View example").click();
  await expect(button(page, "Resume background")).toBeVisible();
  await expect(logo).toHaveCount(0);
  await button(page, "Bisim").click();
  await button(page, "Resume background").click();
  const resumed = await frame();
  await expect.poll(async () => (await frame()) !== resumed).toBe(true);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(button(page, "Pause background")).toHaveCount(0);
  await page.waitForTimeout(100);
  const still = await frame();
  await page.waitForTimeout(280);
  expect((await frame()) === still).toBe(true);
});

test("background moves only with permission and can be paused", async ({
  page,
}) => {
  await button(page, "View example").click();
  const canvas = page.locator("canvas.contours");
  const frame = () => canvas.evaluate((el) => el.toDataURL());
  await expect(button(page, "Pause background")).toBeVisible();
  const first = await frame();
  await expect.poll(async () => first !== (await frame())).toBe(true);
  await button(page, "Pause background").click();
  await expect(button(page, "Resume background")).toBeVisible();
  await page.waitForTimeout(100);
  const paused = await frame();
  await page.waitForTimeout(260);
  expect((await frame()) === paused).toBe(true);
  await button(page, "Resume background").click();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(button(page, "Pause background")).toHaveCount(0);
  await expect(page.locator(".compare")).toHaveCSS("animation-name", "none");
});
for (const width of [360, 768, 1024, 1440, 720]) {
  test("paired evidence at " + width + " CSS pixels", async ({ page }) => {
    await page.setViewportSize({ width, height: width === 720 ? 450 : 820 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await fits(page);
    await button(page, "View example").click();
    await expect(
      page.getByRole("heading", { name: "Wholesale checkout" }),
    ).toBeVisible();
    await fits(page);
    await expect(page.locator(".stat strong")).toHaveText([
      "$90.00",
      "$100.00",
    ]);
    await expect(page.locator(".mismatch")).toHaveCSS("box-shadow", /2px/);
    await expect(page.getByRole("tablist")).toHaveCount(width <= 760 ? 1 : 0);
    if (width <= 760)
      await page.getByRole("tab", { name: "Candidate" }).click();
    await button(page, "Previous step").click();
    await expect(page.locator(".stepper")).toContainText("Review");
    await button(page, "Next step").click();
    const evidence = button(page, "View evidence");
    await evidence.click();
    await expect(page.getByRole("dialog", { name: "Save" })).toBeVisible();
    await page.getByRole("tab", { name: "Rule" }).click();
    await expect(page.getByText("checkout/v1")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(evidence).toBeFocused();
    if (width === 360 || width === 1024) await accessible(page);
  });
}
test("200% zoom keeps both totals and the active step legible in grayscale", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.addStyleTag({ content: "html { zoom: 2; filter: grayscale(1) }" });
  await button(page, "View example").click();
  await fits(page);
  const values = page.locator(".stat strong");
  await expect(values).toHaveText(["$90.00", "$100.00"]);
  const a = await values.first().boundingBox(),
    b = await values.last().boundingBox();
  expect(a.x + a.width).toBeLessThan(b.x);
  await expect(page.locator(".mismatch")).toHaveCSS("box-shadow", /2px/);
  await button(page, "View evidence").click();
  await expect(page.getByRole("dialog", { name: "Save" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(button(page, "View evidence")).toBeFocused();
});
async function menu(page, name) {
  await button(page, "More options").click();
  await page.getByRole("menuitem", { name, exact: true }).click();
}
test("portable report and machine-readable evidence open offline", async ({
  page,
  context,
}) => {
  await button(page, "View example").click();
  await menu(page, "Run report");
  await expect(page.getByRole("heading", { name: "Run report" })).toBeVisible();
  await accessible(page);
  await context.setOffline(true);
  const [json] = await Promise.all([
    page.waitForEvent("download"),
    menu(page, "Export JSON"),
  ]);
  const data = JSON.parse(await readFile(await json.path(), "utf8"));
  expect(data.result.cases[0].first_difference.actual).toBe(10000);
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    button(page, "Export report").click(),
  ]);
  const report = test.info().outputPath("review.html");
  await file.saveAs(report);
  const html = await readFile(report, "utf8");
  expect(
    html.includes(
      new URLSearchParams(new URL(url).hash.slice(1)).get("session"),
    ),
  ).toBe(false);
  await page.goto(pathToFileURL(report).href);
  await expect(
    page.getByText("Save · Amount · $90.00 → $100.00"),
  ).toBeVisible();
  await expect(page.locator("script")).toHaveCount(0);
  await expect(page.getByText("Font licenses")).toBeVisible();
});

test("live checkout, interrupted connection, linked rerun and cancellation", async ({
  page,
  context,
}) => {
  test.skip(
    process.env.BISIM_VIEWER_E2E !== "1",
    "Requires the trusted checkout runtime",
  );
  test.setTimeout(290000);
  await button(page, "Open project").click();
  await page.getByRole("checkbox", { name: "Retail checkout" }).click();
  await button(page, "Run comparison").click();
  await expect(button(page, "Cancel run")).toBeVisible({ timeout: 35000 });
  const original = page.url().split("#run/")[1];
  expect(original).toMatch(/^[0-9a-f]{32}$/);
  await context.setOffline(true);
  await expect(page.getByRole("status")).toContainText("Disconnected");
  await expect(button(page, "Cancel run")).toBeDisabled();
  await context.setOffline(false);
  await expect(page.getByRole("status")).not.toContainText("Disconnected");
  await page.reload();
  await expect(page.locator(".stat strong")).toHaveText(["$90.00", "$100.00"], {
    timeout: 170000,
  });
  await menu(page, "Run report");
  await expect(page.getByText("Omitted")).toBeVisible();
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    button(page, "Export report").click(),
  ]);
  const report = await readFile(await file.path(), "utf8");
  expect(report.includes(original)).toBe(true);
  expect(report.includes("POST")).toBe(true);
  expect(report.includes("folder")).toBe(false);
  expect(report).toContain("--target same-store");
  await button(page, "Run again").click();
  await button(page, "Cancel run").click({ timeout: 30000 });
  await expect(page.getByRole("heading", { name: "Run report" })).toBeVisible({
    timeout: 40000,
  });
  await expect(page.getByText(/^Cancelled ·/)).toBeVisible();
  await page.getByText("Reproduce").click();
  await button(page, "Parent " + original.slice(0, 8)).click();
  await expect(page.getByText("Save · Regression")).toBeVisible();
  await page.keyboard.press("Control+k");
  await page.getByRole("combobox").fill(original);
  await expect(page.getByRole("option")).toHaveCount(1);
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("heading", { name: "Wholesale checkout" }),
  ).toBeVisible();
});

test("switching folders keeps the current comparison intact even after cancelling the picker", async ({
  page,
}) => {
  await page.setViewportSize({ width: 360, height: 800 });
  const requests = [];
  await page.route("**/api/folder", (route) => {
    requests.push(route.request().postDataJSON());
    return route.fulfill({ json: { opened: requests.length > 1 } });
  });
  await button(page, "Open project").click();
  const choose = button(page, "Choose folder");
  await expect(choose).toBeVisible();
  await page.getByLabel("Candidate revision").fill("bf82756");
  await choose.focus();
  await page.keyboard.press("Enter");
  await expect(choose).toBeEnabled();
  await expect(page.getByLabel("Candidate revision")).toHaveValue("bf82756");
  await fits(page);
  await choose.click();
  await expect(page.getByRole("status")).toContainText(
    "Project opened in a new tab",
  );
  await expect(page.getByLabel("Candidate revision")).toHaveValue("bf82756");
  expect(requests).toEqual([{}, {}]);
});

test("a temporary patch pass never replaces the parent on reopen or reproduces from disk", async ({
  page,
}) => {
  const parent = { ...example, id: "a".repeat(32) };
  const failed = structuredClone(parent);
  failed.id = "b".repeat(32);
  failed.parent_id = parent.id;
  failed.repair = true;
  failed.plan.candidate.revision = "worktree:" + "e".repeat(64);
  const verified = structuredClone(failed);
  verified.id = "c".repeat(32);
  verified.exit_code = 0;
  const item = verified.result.cases[0];
  for (const result of [verified.result, item])
    Object.assign(result, {
      verdict: "pass",
      reason: "match",
      first_difference: null,
    });
  item.evidence.candidate = item.evidence.reference;
  const runs = [verified, failed, parent];
  await page.route("**/api/history", (route) =>
    route.fulfill({
      json: {
        pins: null,
        runs: runs.map((r) => ({
          id: r.id,
          repair: r.repair,
          state: r.state,
          flows: r.plan.flows,
          created_at: r.created_at,
          verdict: r.result.verdict,
          exit_code: r.exit_code,
        })),
      },
    }),
  );
  await page.route(/\/api\/(read|export)$/, (route) => {
    const { id } = route.request().postDataJSON();
    return route.fulfill({
      json: { run: runs.find((r) => r.id === id), events: [] },
    });
  });
  await page.goto(new URL(url).origin + "/");
  await expect(page).toHaveURL(new URL(url).origin + "/#run/" + parent.id);
  await expect(page.locator(".mismatch")).toHaveText("$100.00");
  await button(page, "More options").click();
  await expect(page.getByRole("menuitem", { name: "Run again" })).toBeVisible();
  await expect(
    page.getByRole("menuitem", { name: "Supervised repair" }),
  ).toBeVisible();
  await page.keyboard.press("Escape");

  await button(page, "Run history").click();
  await page.getByRole("combobox").fill("repair");
  const checks = page.getByRole("option").filter({ hasText: "Repair check" });
  await expect(checks).toHaveCount(2);
  await checks.filter({ hasText: "Regression" }).click();
  const label = "Repair check · Temporary candidate copy";
  await expect(page.getByText(label)).toBeVisible();
  await button(page, "More options").click();
  await expect(page.getByRole("menuitem", { name: "Run again" })).toHaveCount(
    0,
  );
  await expect(
    page.getByRole("menuitem", { name: "Supervised repair" }),
  ).toHaveCount(0);
  await page.keyboard.press("Escape");

  await page.goto(new URL(url).origin + "/#report/" + verified.id);
  await expect(page.getByText(label)).toBeVisible();
  await expect(page.getByText("Reproduce")).toHaveCount(0);
  await expect(button(page, "Run again")).toHaveCount(0);
  await page.getByText("Verification details").click();
  await expect(button(page, "Parent aaaaaaaa")).toBeVisible();
  await expect(page.locator("main")).not.toContainText("--worktree");
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    button(page, "Export report").click(),
  ]);
  const html = await readFile(await file.path(), "utf8");
  expect(html).toContain(label);
  expect(html).toContain("Original run · " + parent.id);
  expect(html).not.toContain("--worktree");
  const [record] = await Promise.all([
    page.waitForEvent("download"),
    menu(page, "Export JSON"),
  ]);
  expect(JSON.parse(await readFile(await record.path(), "utf8")).repair).toBe(
    true,
  );
  await button(page, "Parent aaaaaaaa").click();
  await expect(button(page, "Run again")).toBeVisible();
});
