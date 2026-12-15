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

test("map library events, inspect a partition and keep gaps visible", async ({
  page,
}) => {
  await withViewer("--data", async (link) => {
    const requests = [];
    page.on("request", (request) => {
      if (request.url().endsWith("/api/data"))
        requests.push(request.postDataJSON());
    });
    const button = (name) => page.getByRole("button", { name, exact: true });
    async function compare(scenario, verdict) {
      await page.getByLabel("Test case").selectOption(scenario);
      await button("Run comparison").press("Enter");
      await expect(
        page.getByRole("heading", { level: 1, name: verdict }),
      ).toBeFocused();
    }
    async function accessible() {
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      ).toBe(true);
      const { violations } = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
        .analyze();
      expect(violations.map((v) => v.id)).toEqual([]);
    }
    await page.goto(link + "project");
    await button("Compare databases").press("Enter");
    await expect(page.getByLabel("Borrower maps to")).toHaveValue("member");
    expect(requests).toEqual([{}]);
    await compare("swap", "Regression");
    await expect(
      page.getByText(/2 loans point to different borrowers/),
    ).toBeVisible();
    await expect(
      page
        .getByRole("list", { name: "Difference examples" })
        .getByRole("listitem"),
    ).toHaveCount(2);
    await expect(
      page.getByRole("row", { name: "Stored records 2 5" }),
    ).toBeVisible();
    await page
      .getByText(/Partition ledger/)
      .first()
      .press("Enter");
    const partition = page.getByRole("combobox", { name: "Partition" });
    await partition.selectOption("0");
    await expect(
      page.getByRole("table", { name: "Partition counts" }),
    ).toBeVisible();
    await page.setViewportSize({ width: 320, height: 680 });
    await accessible();
    await button("Edit mapping").click();
    await accessible();
    await page.getByLabel("Borrower maps to").selectOption("alternate_member");
    await page.getByLabel("Borrower comparison").selectOption("nfc");
    await page
      .getByLabel("History maps to events")
      .selectOption("ordered:text");
    await compare("control", "Regression");
    expect(requests.at(-1).mapping).toMatchObject({
      types: ["nfc", "decimal:2", "ordered:text"],
      target: { fields: ["alternate_member", "charge", "event"] },
    });
    await button("Edit mapping").click();
    await expect(page.getByLabel("Borrower maps to")).toHaveValue(
      "alternate_member",
    );
    await page.getByLabel("Borrower maps to").selectOption("member");
    await page.getByLabel("Borrower comparison").selectOption("text");
    await page
      .getByLabel("History maps to events")
      .selectOption("multiset:text");
    for (const [scenario, verdict] of [
      ["control", "Pass"],
      ["dropped", "Regression"],
      ["duplicate", "Regression"],
      ["delayed", "Pass"],
      ["missing-reader", "Inconclusive"],
      ["missing-cutoff", "Inconclusive"],
      ["swap-gap", "Regression"],
    ]) {
      await compare(scenario, verdict);
      if (scenario === "delayed")
        await expect(page.getByText(/one settlement retry/)).toBeVisible();
      if (verdict === "Inconclusive" || scenario === "swap-gap")
        await expect(page.getByText(/Incomplete coverage/)).toBeVisible();
      await button("Edit mapping").click();
    }
    for (const [shape, counts] of [
      ["1:1", "2 2"],
      ["N:1", "5 2"],
    ]) {
      await page.getByLabel("Storage layout").selectOption(shape);
      await compare("control", "Pass");
      await expect(
        page.getByRole("row", { name: "Stored records " + counts }).first(),
      ).toBeVisible();
      await button("Edit mapping").click();
    }
    await page.getByText("Reuse the initial state mapping").click();
    const download = page.waitForEvent("download");
    await button("Download plan").click();
    const file = await download;
    expect(file.suggestedFilename()).toBe("data-plan.json");
    const { readFile } = await import("node:fs/promises");
    const plan = JSON.parse(await readFile(await file.path(), "utf8"));
    expect(plan.stores[0].checks.before).toMatchObject({
      cardinality: "N:1",
      source: { table: "events" },
    });
    await accessible();
  });
});

test("a read-only multiset report makes no row identity claim", async ({
  page,
}) => {
  await withViewer("--record", async (link) => {
    const requests = [];
    page.on("request", (request) => {
      if (request.method() === "POST")
        requests.push(new URL(request.url()).pathname);
    });
    await page.route("**/api/record", (route) =>
      route.fulfill({
        json: {
          schema: "data/v1",
          verdict: "pass",
          complete: true,
          reason: "equal",
          checks: [
            {
              store: "store_1",
              checkpoint: "before",
              claim: "multiset",
              complete: true,
              verdict: "pass",
              source_records: 2,
              target_records: 2,
              counts: {
                source_rows: 2,
                target_rows: 2,
                source_duplicates: 1,
                target_duplicates: 1,
              },
              examples: [],
              ledger: [],
            },
          ],
        },
      }),
    );
    await page.goto(link + "record");
    await expect(page.getByText(/Row identity is unknown/)).toBeVisible();
    await expect(page.getByText("Distinct keys")).toHaveCount(0);
    await expect(page.getByText("Duplicates")).toHaveCount(0);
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
