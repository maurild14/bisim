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

test("record, challenge and freeze a library return", async ({ page }) => {
  await withViewer("--discovery", async (link) => {
    const discoveryRequests = [];
    page.on("request", (r) => {
      if (r.url().endsWith("/api/discovery"))
        discoveryRequests.push(r.postDataJSON());
    });
    await page.goto(link + "project");
    await page.getByRole("button", { name: "Discover flows" }).click();
    await expect(
      page.getByRole("heading", { name: "Discover flows" }),
    ).toBeVisible();
    expect(discoveryRequests).toEqual([{}]);
    await expect(page.getByText("2 writes for both replays.")).toBeVisible();
    await page.getByRole("button", { name: "Replay recording twice" }).click();
    await expect(page.getByText("write budget", { exact: true })).toBeVisible();
    await page.getByLabel("Maximum synthetic writes").fill("2");
    await page.getByRole("button", { name: "Replay recording twice" }).click();
    await expect(page.getByText("Reference 2 · returned")).toBeVisible();
    await expect(page.getByLabel("Rehearsal mode")).toHaveValue("explore");
    await page.getByLabel("Priority after baseline").selectOption("retry");
    await page.getByRole("button", { name: "Explore reference cases" }).click();
    await expect(page.getByText("Coverage and gaps")).toBeVisible();
    expect(discoveryRequests.at(-1)).toMatchObject({
      criticality: { retry: 3 },
      recording_id: expect.stringMatching(/^[a-f0-9]{64}$/),
    });
    await expect(
      page.getByRole("button", { name: /Approve and freeze/ }),
    ).toHaveCount(0);
    await page.getByLabel("Maximum synthetic writes").fill("32");
    await page.getByRole("button", { name: "Explore reference cases" }).click();
    await expect(
      page.getByText("one release per request", { exact: true }),
    ).toBeVisible();
    await page.getByText("Coverage and gaps").click();
    await expect(page.getByText(/Uncovered transitions/)).toBeVisible();
    await page.getByText("concurrent · complete", { exact: true }).click();
    await page.getByText("Reference 2 · one release", { exact: true }).click();
    await expect(
      page.getByText("Barriers · both received → both committed").last(),
    ).toBeVisible();
    await page.getByText("back · complete", { exact: true }).click();
    await expect(
      page.getByText("select → review → back → review → return", {
        exact: true,
      }),
    ).toBeVisible();
    await page.getByRole("button", { name: /Approve and freeze/ }).click();
    await expect(
      page.getByRole("heading", { name: "Frozen return contract" }),
    ).toBeVisible();
    await page.setViewportSize({ width: 320, height: 680 });
    await page.getByRole("button", { name: "Preview handoff" }).click();
    const preview = page.getByLabel("Author preview");
    await expect(preview).toContainText("owner_demonstration");
    await expect(preview).not.toContainText(
      /challenge|seed|recording_id|evidence_id/,
    );
    await expect(
      page.getByRole("button", { name: "Copy handoff" }),
    ).toBeVisible();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    const results = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });
});

test("stop at role boundaries and reproduce the Back failure on disposable data", async ({
  page,
}) => {
  await withViewer("--discovery", async (link) => {
    await page.setViewportSize({ width: 320, height: 680 });
    await page.goto(link + "discovery");
    await page.getByLabel("Test identity").selectOption("member");
    for (const action of ["other", "review", "return"]) {
      await page.getByLabel("Next action").selectOption(action);
      await page.getByRole("button", { name: "Add action" }).click();
    }
    await expect(
      page.getByRole("button", { name: "Add action" }),
    ).toBeDisabled();
    await page.getByRole("button", { name: "Replay recording twice" }).click();
    await expect(page.getByText("Reference 2 · denied")).toBeVisible();
    await page.getByLabel("Rehearsal mode").selectOption("reduce");
    await page.getByLabel("Maximum synthetic writes").fill("32");
    await page.getByRole("button", { name: "Reproduce and reduce" }).click();
    await expect(
      page.getByRole("heading", { name: "Reduced failing sequence" }),
    ).toBeFocused();
    await expect(page.getByText("Original · 6 steps")).toBeVisible();
    await expect(page.getByText("Reduced · 5 steps")).toBeVisible();
    await expect(
      page.getByText("Observed releases · north 0 · south 1"),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: /Approve and freeze/ }),
    ).toHaveCount(0);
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
