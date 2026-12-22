import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { fileURLToPath } from "node:url";
import { existsSync } from "node:fs";
import { createHash } from "node:crypto";

// Synthetic transport fixtures exercise the compiled app. Never open provider
// sessions or execute user code here. Service and worker tests live in tests/.
const source = "https://github.com/synthetic/original";
const button = (page, name) => page.getByRole("button", { name, exact: true });
const heading = (page, name) =>
  page.getByRole("heading", { name, exact: true });
const hostedDir = new URL("../dist/", import.meta.url);
const provider = (provider) => ({
  provider,
  state: "ready",
  reason: "",
  connection: "Isolated worker",
  billing: "Runner account billed",
  version: "1",
  models: [
    {
      id: provider + "-default",
      label: "Account default",
      is_default: true,
      efforts: ["low", "high"],
      default_effort: "low",
    },
    {
      id: provider + "-extra",
      label: "Extra",
      is_default: false,
      efforts: ["medium"],
      default_effort: "medium",
    },
  ],
});
async function layout(page) {
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(
    result.violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
  ).toEqual([]);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
}
async function fixture(
  page,
  {
    setup = false,
    local = false,
    hosted = false,
    offline = false,
    loseAck = false,
    profile = undefined,
  } = {},
) {
  const base = hosted
    ? hostedDir
    : new URL("../../bisim/web/", import.meta.url);
  const job = {
    id: "synthetic",
    mode: "migrate",
    language: "python",
    state: "running",
    revision: 2,
    started: Math.floor(Date.now() / 1000),
    operation: "Capturing reference",
    starts: 1,
    events: [{ seq: 1, message: "Discovered a library" }],
    inventory: {
      files: 6,
      languages: ["javascript"],
      components: 1,
      omitted: 0,
    },
    attempts: [
      {
        role: "analyst",
        provider: "codex",
        observed: { model: null, effort: null },
      },
    ],
  };
  const catalog = {
    providers: [provider("codex"), provider("claude")],
    catalog_revision: "r1",
    refreshed_at: Math.floor(Date.now() / 1000),
    location: "Local runner",
    online: !offline,
    enabled: true,
    languages: ["python", "javascript", "cpp", "csharp"],
  };
  if (setup || local)
    for (const p of catalog.providers) {
      p.connection = "local";
      p.local = setup ? "connect" : "disconnect";
      if (setup) Object.assign(p, { state: "setup", models: [] });
    }
  const calls = [];
  let waitingForHeartbeat = false;
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.route("https://synthetic.invalid/**", async (route) => {
    const request = route.request(),
      path = new URL(request.url()).pathname;
    if (path === "/api/repo" && !hosted)
      return route.fulfill({ json: { ids: [], handle: "private-handle" } });
    if (path === "/api/connection" && (setup || local) && !hosted) {
      const body = request.postDataJSON();
      calls.push(body);
      const row = catalog.providers.find((p) => p.provider === body.provider);
      if (body.action !== "disconnect") {
        Object.assign(row, provider(body.provider), {
          local: "disconnect",
          connection: body.action === "api" ? "api" : "local",
        });
        if (row.provider === "claude") {
          row.models[0].is_default = false;
          row.models[0].label = "Claude Sonnet";
        }
      } else
        Object.assign(row, {
          state: "setup",
          local: "enable",
          connection: "local",
          models: [],
        });
      return route.fulfill({ json: { changed: true } });
    }
    if (path === "/api/auto") {
      const headers = await request.allHeaders();
      if (
        hosted
          ? !headers.authorization || headers["x-bisim-session"]
          : headers["x-bisim-session"] !== "synthetic"
      )
        return route.fulfill({ status: 403, json: { error: "Access denied" } });
      const body = request.postDataJSON();
      calls.push(body);
      switch (body.action) {
        case "start":
          if (body.mode === "inspect")
            return route.fulfill({
              json: {
                id: "inspection",
                state: "inspected",
                revision: 1,
                inventory: {
                  revision: "a".repeat(40),
                  files: 3,
                  components: 2,
                  omitted: 1,
                  languages: ["javascript"],
                  ...(profile ? { profile } : {}),
                },
              },
            });
          if (loseAck) {
            loseAck = false;
            return route.abort();
          }
          break;
        case "repair":
          Object.assign(job, {
            mode: "migrate",
            state: "running",
            repairable: false,
            operation: "Repairing candidate",
            revision: 3,
          });
          break;
        case "recent":
          return route.fulfill({ json: { jobs: [job] } });
        case "capabilities":
          if (waitingForHeartbeat) {
            waitingForHeartbeat = false;
            catalog.online = true;
            return route.fulfill({ json: { ...catalog, online: false } });
          }
          return route.fulfill({ json: catalog });
        case "stop":
          Object.assign(job, { state: "cancelled", revision: 4 });
          break;
        case "resume":
          Object.assign(job, {
            state: "running",
            resumable: false,
            detected_profile: undefined,
            profile: body.profile ?? job.profile,
            revision: job.revision + 1,
          });
          break;
        case "devices":
          return route.fulfill({ json: { devices: [] } });
        case "pair":
          waitingForHeartbeat = true;
          return route.fulfill({ json: { paired: true } });
        case "revoke":
          catalog.online = false;
          return route.fulfill({ json: { revoked: true } });
        case "download":
          return route.fulfill({
            json: { zip: Buffer.from("synthetic").toString("base64") },
          });
      }
      return route.fulfill({ json: job });
    }
    if (!["/", "/styles.css", "/viewer.js"].includes(path))
      return route.abort();
    return route.fulfill({
      path: fileURLToPath(new URL(path.slice(1) || "index.html", base)),
    });
  });
  await page.goto(
    "https://synthetic.invalid/" +
      (hosted ? "" : "#session=synthetic&open=repo"),
  );
  return { calls, job, catalog };
}
async function fill(page) {
  await page.getByLabel("Source GitHub URL").fill(source);
  await page.getByLabel("Destination language").fill("Python");
}

test("Losing a start acknowledgement preserves the request identity through reload", async ({
  page,
}) => {
  const { calls } = await fixture(page, { loseAck: true });
  await fill(page);
  await button(page, "Migrate").click();
  await expect(page.getByRole("alert")).toHaveText("Connection lost");
  await page.reload();
  await button(page, "Migrate").click();
  await expect(button(page, "Stop")).toBeVisible();
  const requests = calls.filter(
    (c) => c.action === "start" && c.mode !== "inspect",
  );
  expect(requests).toHaveLength(2);
  expect(requests[0]).toEqual(requests[1]);
});
test("Repair reuses the compared pins and a modified delivery is refused", async ({
  page,
}) => {
  const { calls, job } = await fixture(page);
  Object.assign(job, {
    mode: "compare",
    state: "difference",
    repairable: true,
  });
  await page.getByRole("tab", { name: "Compare" }).click();
  await page.getByLabel("Source GitHub URL").fill(source);
  await page.getByLabel("Target GitHub URL").fill(source + "-rewrite");
  await button(page, "Compare").click();
  await button(page, "Repair with AI").click();
  await expect(heading(page, "Repairing candidate")).toBeVisible();
  const repair = calls.find((c) => c.action === "repair");
  expect(repair).toMatchObject({
    id: job.id,
    revision: 2,
    export: true,
    settings: { catalog_revision: "r1" },
  });
  expect(repair.source).toBeUndefined();
  Object.assign(job, {
    state: "verified",
    revision: 4,
    download: true,
    receipt: { artifact_digest: "f".repeat(64) },
  });
  const downloads = [];
  page.on("download", (file) => downloads.push(file));
  await button(page, "Download verified scope").click();
  await expect(page.getByRole("alert")).toContainText("Download blocked");
  expect(downloads).toEqual([]);
});
test("Public lookup waits for a stable URL, drops stale answers and can be disabled", async ({
  page,
}) => {
  const { calls } = await fixture(page);
  const lookups = () =>
    calls.filter((c) => c.action === "start" && c.mode === "inspect");
  const field = page.getByLabel("Source GitHub URL");
  await field.fill("https://github.com/synthetic/draft");
  await field.fill(source);
  await expect(
    page.getByRole("status").filter({ hasText: "2 components" }),
  ).toBeVisible();
  expect(lookups().map((c) => c.source)).toEqual([source]);
  await page.getByRole("checkbox", { name: /Inspect public URLs/ }).click();
  await field.fill("https://github.com/synthetic/other");
  await page.waitForTimeout(900);
  expect(lookups()).toHaveLength(1);
});

test("Start binds the inspected profile and a pause resumes with the detected one", async ({
  page,
}) => {
  const { calls, job } = await fixture(page, { profile: "web-app" });
  await fill(page);
  await expect(
    page.getByRole("status").filter({ hasText: "Web-app profile" }),
  ).toBeVisible();
  await button(page, "Migrate").click();
  await expect(heading(page, "Capturing reference")).toBeVisible();
  expect(
    calls.filter((c) => c.action === "start" && c.mode !== "inspect"),
  ).toEqual([expect.objectContaining({ source, profile: "web-app" })]);
  Object.assign(job, {
    state: "blocked",
    revision: 3,
    resumable: true,
    detected_profile: "web-app",
    reason: "A different profile and budget apply. Review them and resume.",
  });
  await button(page, "Use Web-app profile").click();
  expect(calls.filter((c) => c.action === "resume")).toEqual([
    expect.objectContaining({ id: job.id, revision: 3, profile: "web-app" }),
  ]);
});

test("Start from two fields, retain focus on refresh, recover and download verified scope", async ({
  page,
}) => {
  const { calls, job } = await fixture(page);
  await fill(page);
  await layout(page);
  await button(page, "Migrate").focus();
  await page.keyboard.press("Enter");
  await expect(heading(page, "Capturing reference")).toBeVisible();
  expect(
    calls.filter((c) => c.action === "start" && c.mode !== "inspect"),
  ).toEqual([
    expect.objectContaining({
      source,
      language: "python",
      export: true,
      settings: expect.objectContaining({
        provider: "auto",
        effort: "auto",
        catalog_revision: "r1",
      }),
    }),
  ]);
  await button(page, "Stop").focus();
  Object.assign(job, { operation: "Assessing candidate", revision: 3 });
  await expect(heading(page, "Assessing candidate")).toBeVisible();
  await expect(button(page, "Stop")).toBeFocused();
  await page.reload();
  await expect(heading(page, "Assessing candidate")).toBeVisible();
  Object.assign(job, {
    state: "verified",
    revision: 4,
    download: true,
    counts: {
      inputs: 83,
      strings: 79,
      assertions: 120,
      provenance: { upstream: 11, sealed: 72 },
    },
    gaps: ["Standalone CLI"],
    receipt: {
      install: "Install from the archive.",
      artifact_digest: createHash("sha256").update("synthetic").digest("hex"),
    },
  });
  await expect(heading(page, "Verified scope")).toBeVisible();
  await expect(page.getByText("Standalone CLI")).toBeVisible();
  await expect(page.getByText("Provenance")).toBeVisible();
  await layout(page);
  const download = page.waitForEvent("download");
  await button(page, "Download verified scope").click();
  expect((await download).suggestedFilename()).toBe("bisim-verified.zip");
  expect(calls.at(-1)).toEqual({ action: "download", id: job.id, revision: 4 });
  expect(
    calls.filter((c) => c.action === "start" && c.mode !== "inspect"),
  ).toHaveLength(1);
});
test("Role pins reset effort, reject a stale choice and submit the refreshed revision", async ({
  page,
}) => {
  const { calls, catalog } = await fixture(page);
  await page.setViewportSize({ width: 320, height: 690 });
  await fill(page);
  await page.getByText("Agent settings").click();
  const select = (name) =>
    page.getByRole("combobox", { name, exact: true }).first();
  await select("Provider").selectOption("claude");
  await select("Effort").selectOption("high");
  await select("Model").selectOption("claude-extra");
  await expect(select("Effort")).toHaveValue("auto");
  await select("Effort").selectOption("medium");
  await page.getByText(/Advanced ·/).click();
  await page.getByLabel("Override for reviewer").check();
  const reviewer = page.getByRole("group", { name: "reviewer" });
  await reviewer.getByLabel("Provider").selectOption("codex");
  await reviewer.getByLabel("Effort").selectOption("high");
  await layout(page);
  catalog.providers[1].models.pop();
  catalog.catalog_revision = "r2";
  await button(page, "Refresh connections").click();
  await expect(page.getByRole("alert")).toContainText("Selection unavailable");
  await expect(button(page, "Migrate")).toBeDisabled();
  await select("Model").selectOption("auto");
  await page.getByLabel("Export privately").uncheck();
  await button(page, "Migrate").click();
  await expect(button(page, "Stop")).toBeVisible();
  const start = calls.find((c) => c.action === "start" && c.mode !== "inspect");
  expect(start.settings).toEqual({
    catalog_revision: "r2",
    model: "auto",
    provider: "claude",
    effort: "auto",
    roles: { reviewer: { provider: "codex", model: "auto", effort: "high" } },
  });
  expect(start.export).toBe(false);
  await button(page, "Stop").click();
  await expect(heading(page, "Cancelled")).toBeVisible();
  await layout(page);
});
test("Compare uses folder handles without a provider and displays the first discrepancy", async ({
  page,
}) => {
  const { calls, job } = await fixture(page);
  await page.setViewportSize({ width: 390, height: 720 });
  await page.getByRole("tab", { name: "Migrate" }).focus();
  await page.keyboard.press("ArrowRight");
  await button(page, "Choose source folder").click();
  await page.getByLabel("Target GitHub URL").fill(source);
  Object.assign(job, {
    mode: "compare",
    state: "difference",
    findings: [
      {
        operation: "Remove ending",
        classification: "return",
        args: ["x"],
        expected: null,
        observed: ["<script>"],
        evidence: "witness-1",
        action: "Check the return type.",
      },
    ],
  });
  await button(page, "Compare").click();
  await expect(heading(page, "Difference found")).toBeVisible();
  await expect(
    page.getByText("Check the return type.", { exact: true }),
  ).toBeVisible();
  await expect(button(page, "Repair with AI")).toHaveCount(0);
  expect(
    calls.find((c) => c.action === "start" && c.mode !== "inspect"),
  ).toMatchObject({
    mode: "compare",
    local: true,
    source: "private-handle",
    target: source,
    settings: {},
    export: false,
  });
  await layout(page);
});
test("Hosted sign-in, pairing, application zoom and draft recovery", async ({
  page,
}) => {
  test.skip(
    !existsSync(new URL("viewer.js", hostedDir)),
    "Run npm run build:hosted first",
  );
  const { calls } = await fixture(page, { hosted: true, offline: true });
  const login = async () => {
    await page.getByLabel("Account").fill("synthetic");
    await page.getByLabel("Password").fill("synthetic");
    await button(page, "Sign in").click();
  };
  await login();
  await fill(page);
  await page.reload();
  await login();
  await expect(page.getByLabel("Source GitHub URL")).toHaveValue(source);
  await expect(page.getByLabel("Destination language")).toHaveValue("Python");
  await page.getByText("Pair a runner").click();
  await page.getByLabel("One-time device code").fill("example");
  await button(page, "Confirm pairing").click();
  await expect(button(page, "Migrate")).toBeEnabled();
  await page.setViewportSize({ width: 780, height: 900 });
  await page.evaluate(() => (document.body.style.zoom = "200%"));
  await layout(page);
  await button(page, "Migrate").click();
  await expect(heading(page, "Capturing reference")).toBeVisible();
  expect(
    calls.filter((c) => c.action === "start" && c.mode !== "inspect"),
  ).toHaveLength(1);
  await button(page, "New workspace").click();
  await page.getByText("Pair a runner").click();
  await button(page, "Disconnect runners").click();
  await button(page, "Keep connected").click();
  expect(calls.filter((c) => c.action === "revoke")).toHaveLength(0);
  await button(page, "Disconnect runners").click();
  await button(page, "Disconnect all").click();
  await expect(button(page, "Inspect repository")).toBeEnabled();
  await expect(page.getByText(/Inspect public GitHub metadata/)).toBeVisible();
  await button(page, "Sign out").click();
  await expect(heading(page, "Sign in")).toBeVisible();
});

test("Local accounts expose verified choices without sending credentials", async ({
  page,
}) => {
  const { calls } = await fixture(page, { setup: true });
  await fill(page);
  await page.locator(".auto-settings > summary").click();
  const select = (name) =>
    page.getByRole("combobox", { name, exact: true }).first();
  await expect(select("Model")).toHaveCount(0);
  await layout(page);
  await button(page, "Sign in to Claude Code").click();
  await expect(page.getByText("Using your Claude subscription")).toBeVisible();
  await expect(select("Effort")).toBeDisabled();
  await select("Model").selectOption("claude-default");
  await select("Effort").selectOption("high");
  await page.setViewportSize({ width: 390, height: 844 });
  await layout(page);
  await button(page, "Disconnect Claude Code").click();
  await button(page, "Disconnect").click();
  await button(page, "Enable Claude Code").click();
  await expect(page.getByText("Using your Claude subscription")).toBeVisible();
  await button(page, "Sign in to Codex").click();
  await expect(page.getByText("Using your ChatGPT subscription")).toBeVisible();
  await expect(select("Provider")).toHaveValue("codex");
  await expect(select("Effort")).toBeEnabled();
  await select("Effort").selectOption("high");
  await page.reload();
  await page.locator(".auto-settings > summary").click();
  await expect(select("Effort")).toHaveValue("high");
  expect(
    calls.filter((c) =>
      ["connect", "disconnect", "enable", "api"].includes(c.action),
    ),
  ).toEqual([
    { action: "connect", provider: "claude" },
    { action: "disconnect", provider: "claude" },
    { action: "enable", provider: "claude" },
    { action: "connect", provider: "codex" },
  ]);
});

test("Local subscriptions work before provisioning a worker and API billing requires consent", async ({
  page,
}) => {
  const { calls, catalog } = await fixture(page, { local: true });
  await fill(page);
  for (const p of catalog.providers) {
    p.state = "restricted";
    p.reason =
      "Connect a local isolated Docker worker with a pinned Python image.";
  }
  await page.locator(".auto-settings > summary").click();
  await button(page, "Refresh connections").click();
  await expect(button(page, "Inspect repository")).toBeVisible();
  await expect(page.getByText("Connected", { exact: true })).toHaveCount(2);
  await expect(page.getByText("Using your ChatGPT subscription")).toBeVisible();
  await page
    .getByRole("combobox", { name: "Provider", exact: true })
    .selectOption("claude");
  await page
    .getByRole("combobox", { name: "Model", exact: true })
    .selectOption("claude-default");
  await page
    .getByRole("combobox", { name: "Effort", exact: true })
    .selectOption("high");
  await expect(page.getByText("Using your Claude subscription")).toBeVisible();
  await expect(button(page, "Use an Anthropic API key")).toBeHidden();
  await layout(page);
  await page.getByText(/Advanced/).click();
  await button(page, "Use an Anthropic API key").click();
  await expect(page.getByRole("dialog")).toContainText("billed separately");
  expect(calls.filter((c) => c.provider)).toEqual([]);
  await button(page, "Enter key on device").click();
  await expect(
    page.getByText("Using the Anthropic API. Billed separately."),
  ).toBeVisible();
  expect(calls.filter((c) => c.provider)).toEqual([
    { provider: "claude", action: "api" },
  ]);
});
