import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { fileURLToPath } from "node:url";

async function withViewer(mode, check) {
  const server = spawn(
    process.env.BISIM_PYTHON || "python",
    ["-u", "-m", "tests.viewer_fixture", mode],
    {
      cwd: fileURLToPath(new URL("../../", import.meta.url)),
      windowsHide: true,
      stdio: ["pipe", "pipe", "ignore"],
    },
  );
  try {
    const [output] = await Promise.race([
      once(server.stdout, "data"),
      once(server, "exit"),
    ]);
    if (!Buffer.isBuffer(output))
      throw new Error("The private fixture failed to start.");
    await check(output.toString().trim());
  } finally {
    if (server.exitCode === null) {
      const done = once(server, "exit");
      server.stdin.end();
      await done;
    }
  }
}

test("read-only inventory hides session and never requests project history", async ({
  page,
}) => {
  await withViewer("--record", async (link) => {
    const requests = [];
    page.on("request", (request) => {
      if (request.method() === "POST")
        requests.push(new URL(request.url()).pathname);
    });
    await page.goto(link + "record");
    await expect(
      page.getByRole("heading", { name: "Project inventory" }),
    ).toBeVisible();
    expect(page.url().includes("session=")).toBe(false);
    await expect(page.getByRole("button")).toHaveCount(0);
    expect(requests).toEqual(["/api/record"]);
  });
});

test("inspect a checkout and compare independent library examples", async ({
  page,
}) => {
  await withViewer("--library", async (link) => {
    await page.goto(link + "project");
    await page.getByRole("button", { name: "Inspect project" }).click();
    await expect(
      page.getByRole("heading", { name: "Project inventory" }),
    ).toBeVisible();
    await page.getByText("Proposed lifecycle").click();
    await expect(page.getByText("require receipt")).toBeVisible();
    for (const [value, headline] of [
      ["control", "Results match"],
      ["changed", "One extra copy released"],
      ["missing", "Evidence incomplete"],
      ["http", "Evidence incomplete"],
    ]) {
      await page.getByRole("combobox").selectOption(value);
      const response = page.waitForResponse((r) =>
        r.url().endsWith("/api/rehearsal"),
      );
      await page.getByRole("button", { name: "Run example" }).click();
      expect((await response).ok()).toBe(true);
      await expect(page.getByRole("heading", { name: headline })).toBeVisible();
      if (value === "changed")
        await expect(
          page.getByRole("cell", { name: "2", exact: true }),
        ).toBeVisible();
    }
    await expect(page.getByText("persisted", { exact: true })).toBeVisible();
    await expect(page.getByRole("cell", { name: "Missing" })).toHaveCount(3);
    await page.setViewportSize({ width: 320, height: 680 });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    const results = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
      .analyze();
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });
});
