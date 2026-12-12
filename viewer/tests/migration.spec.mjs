import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { spawn, spawnSync } from "node:child_process";
import { readFile } from "node:fs/promises";
import { once } from "node:events";
import { fileURLToPath } from "node:url";
import { join } from "node:path";

const root = fileURLToPath(new URL("../../", import.meta.url));
const button = (page, name) => page.getByRole("button", { name, exact: true });
const capture = async (page, name) => {
  const dir = process.env.BISIM_PREVIEWS;
  if (!dir) return;
  await page.evaluate(() => document.fonts.ready);
  for (const [width, height, suffix] of [
    [1280, 820, ""],
    [390, 844, "-mobile"],
  ]) {
    await page.setViewportSize({ width, height });
    await page.screenshot({
      path: join(dir, "Bisim-phase5-" + name + suffix + ".png"),
      animations: "disabled",
    });
  }
  await page.setViewportSize({ width: 1280, height: 820 });
};
let server, base;
test.beforeEach(async ({ page }) => {
  server = spawn(
    process.env.BISIM_PYTHON || "python",
    ["-u", "-m", "tests.viewer_fixture", "--task"],
    { cwd: root, windowsHide: true, stdio: ["pipe", "pipe", "ignore"] },
  );
  const [data] = await Promise.race([
    once(server.stdout, "data"),
    once(server, "exit"),
  ]);
  if (!Buffer.isBuffer(data))
    throw Error("Start the viewer in a trusted full clone.");
  const fixture = JSON.parse(data.toString());
  base = fixture.base;
  await page.goto(fixture.url + "project");
  await button(page, "Plan migration").click();
  await expect(button(page, "Review plan")).toBeEnabled();
});
test.afterEach(async () => {
  if (server?.exitCode === null) {
    const pending = once(server, "exit");
    server.stdin.end();
    await pending;
  }
});
const accessible = async (page) => {
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(violations.map((v) => [v.id, v.nodes.map((n) => n.target)])).toEqual(
    [],
  );
};

function cli(id, content) {
  const args = [
    "-m",
    "bisim",
    "--project",
    join(base, "pilot"),
    "migration",
    id,
    "--json",
  ];
  if (content) args.push("--submit");
  const command = spawnSync(process.env.BISIM_PYTHON || "python", args, {
    cwd: root,
    encoding: "utf8",
    input: content,
    windowsHide: true,
    timeout: 90000,
    env: { ...process.env, BISIM_STATE_HOME: join(base, "private") },
  });
  expect(command.status).toBe(0);
  return JSON.parse(command.stdout);
}

test.describe("live migration", () => {
  test.skip(
    process.env.BISIM_MIGRATION_E2E !== "1",
    "Requires the isolated checkout image",
  );
  for (const fault of [true, false]) {
    test(
      "through the CLI and viewer · " +
        (fault ? "failed dependency" : "accepted proposal"),
      async ({ page }) => {
        test.setTimeout(480000);
        await button(page, "Review plan").click();
        await button(page, "Approve plan").click();
        await expect(button(page, "Copy task")).toBeVisible();
        // Intercept only the clipboard write so the private task never changes a system clipboard.
        await page.evaluate(() =>
          Object.defineProperty(navigator, "clipboard", {
            value: {
              writeText: async (value) => {
                window.copiedTask = value;
              },
            },
          }),
        );
        await button(page, "Copy task").click();
        const key = await page.evaluate(
          () => window.copiedTask.match(/migration ([a-f0-9]{32}) --json/)[1],
        );
        const task = cli(key);
        expect(task.file).toBe("examples/python-store/checkout.py");
        const file = join(base, "pilot", task.file);
        const before = await readFile(file);
        const replacement = task.source.replace(
          'amount = quote(tier)["total"]',
          fault
            ? 'amount = quote("Wholesale")["total"]'
            : 'amount = SUBTOTAL - quote(tier)["discount"]',
        );
        expect(cli(key, replacement).submitted).toBe(true);
        await expect(
          page.getByRole("heading", { name: "Checking migration" }),
        ).toBeVisible({ timeout: 45000 });
        if (!fault && process.env.BISIM_PREVIEWS) {
          await expect(page.getByText("Pass", { exact: true })).toBeVisible({
            timeout: 180000,
          });
          await capture(page, "progress");
        }
        await page.reload();
        await expect(
          page.getByRole("heading", { name: "Review results" }),
        ).toBeVisible({ timeout: 360000 });
        const accept = button(page, "Accept results");
        await expect(page.locator(".results button").first()).toContainText(
          "$90.00",
        );
        const dependency = page.locator(".results button").nth(1);
        await expect(dependency).toContainText(fault ? "Regression" : "Pass");
        await expect(dependency).toContainText(fault ? "$90.00" : "$100.00");
        await accessible(page);
        for (const width of [360, 768, 1024, 1440]) {
          await page.setViewportSize({ width, height: 820 });
          expect(
            await page.evaluate(
              () => document.documentElement.scrollWidth <= innerWidth,
            ),
          ).toBe(true);
        }
        await capture(page, fault ? "regression" : "review");
        await button(page, "Full patch").click();
        await expect(page.getByLabel("Proposed change")).toContainText(
          "+++ b/" + task.file,
        );
        await button(page, "Changes only").click();
        await button(page, "Run report").click();
        await expect(button(page, "Run again")).toHaveCount(0);
        await expect(page.getByText("Reproduce", { exact: true })).toHaveCount(
          0,
        );
        await button(page, "Migration review").click();
        await dependency.click();
        await expect(
          page.getByRole("heading", { name: "Retail checkout" }),
        ).toBeVisible();
        await button(page, "Migration review").click();
        if (fault) {
          await expect(accept).toBeDisabled();
          await button(page, "Reject results").click();
          await expect(
            page.getByRole("heading", { name: "Plan closed" }),
          ).toBeVisible();
        } else {
          await expect(accept).toBeEnabled();
          await accept.click();
          await expect(
            page.getByRole("heading", { name: "Results accepted" }),
          ).toBeVisible();
          await page.reload();
          await expect(button(page, "Save patch")).toBeVisible();
          const download = page.waitForEvent("download");
          await button(page, "Save patch").click();
          const patch = await readFile(await (await download).path(), "utf8");
          expect(patch.includes("+++ b/" + task.file)).toBe(true);
          expect(
            patch.includes('+    amount = SUBTOTAL - quote(tier)["discount"]'),
          ).toBe(true);
          await capture(page, "accepted");
        }
        expect(before.equals(await readFile(file))).toBe(true);
        await button(page, "New plan").click();
        await expect(button(page, "Review plan")).toBeEnabled();
      },
    );
  }
  test("diagnostic with missing reader cannot be accepted", async ({
    page,
  }) => {
    test.setTimeout(480000);
    await button(page, "Candidate order reader").click();
    await button(page, "Review plan").click();
    await button(page, "Approve plan").click();
    await button(page, "Check candidate").click();
    await expect(
      page.getByRole("heading", { name: "Review results" }),
    ).toBeVisible({ timeout: 360000 });
    await expect(page.getByText("Inconclusive", { exact: true })).toHaveCount(
      2,
    );
    await expect(button(page, "Accept results")).toBeDisabled();
    await expect(page.getByText(/Candidate reader off/)).toBeVisible();
    expect(new URL(page.url()).hash.startsWith("#migration/")).toBe(true);
    await capture(page, "missing");
    await button(page, "Reject results").click();
    await expect(
      page.getByRole("heading", { name: "Plan closed" }),
    ).toBeVisible();
  });
});
test("migration scope, required checks and keyboard review", async ({
  page,
}) => {
  await capture(page, "plan");
  await accessible(page);
  await button(page, "Review plan").click();
  await expect(
    page.getByText("examples/python-store/checkout.py"),
  ).toBeVisible();
  await capture(page, "scope");
  await accessible(page);
  await page.keyboard.press("Escape");
  await expect(button(page, "Review plan")).toBeFocused();
  await page.getByRole("tab", { name: /Python/ }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: /Next.js/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await page.getByLabel("Flow", { exact: true }).selectOption("retail");
  await button(page, "Review plan").click();
  await expect(page.getByRole("dialog")).toContainText("Wholesale checkout");
  await expect(page.getByRole("dialog")).toContainText("lib/orders.js");
});
test("approved task survives reload, supports rejection and identifies a missing reader", async ({
  page,
}) => {
  await button(page, "Review plan").click();
  await button(page, "Approve plan").click();
  await expect(button(page, "Copy task")).toBeVisible();
  await page.reload();
  await expect(button(page, "Check candidate")).toBeVisible();
  await accessible(page);
  await capture(page, "approved");
  for (const width of [360, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: 820 });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
  }
  await button(page, "Discard plan").click();
  await button(page, "New plan").click();
  await button(page, "Candidate order reader").click();
  await button(page, "Review plan").click();
  await expect(page.getByRole("dialog")).toContainText("blocks acceptance");
  await button(page, "Approve plan").click();
  await expect(button(page, "Check candidate")).toBeVisible();
  await expect(button(page, "Copy task")).toHaveCount(0);
});
