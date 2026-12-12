import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { example } from "../src/model.ts";

const run = { ...example, id: "a".repeat(32) };
const scope = { id: run.id, flow: "wholesale" };
const diff =
  '--- a/examples/store/lib/checkout.js\n+++ b/examples/store/lib/checkout.js\n@@ -26,3 +26,3 @@\n   function back() {\n-    setDraft({ tier: "Retail" });\n+    setDraft({ tier });\n   }\n';
const attempt = {
  id: "b".repeat(32),
  provider: "codex",
  file: "lib/checkout.js",
  state: "verified",
  reason: null,
  fingerprint: "e".repeat(64),
  diff,
  check: "c".repeat(32),
  suite: "d".repeat(32),
};
const enabled = {
  enabled: true,
  providers: ["codex", "claude"],
  files: ["lib/checkout.js", "lib/orders.js"],
  attempts: [],
  blocked: null,
};
const preview = {
  proof: "preview",
  launch_proof: "launch-preview",
  failure: {
    flow: "wholesale",
    step: "Save",
    rule: "amount",
    expected: 9000,
    actual: 10000,
  },
  source: "function back() {}",
  remaining_seconds: 900,
};
const button = (page, name) => page.getByRole("button", { name, exact: true });
const dialog = (page) =>
  page.getByRole("dialog", { name: "Supervised repair" });

async function check(page) {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(
    results.violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
  ).toEqual([]);
  expect(
    await dialog(page).evaluate((el) => el.scrollWidth > el.clientWidth),
  ).toBe(false);
}

async function open(page, handlers, record = run) {
  const calls = [];
  // Synthetic, in-memory responses. Unmatched requests never leave the browser.
  await page.route("**/*", async (route) => {
    const request = route.request();
    const { pathname, origin } = new URL(request.url());
    expect(origin).toBe("https://viewer.test");
    if (["/", "/viewer.js", "/styles.css"].includes(pathname)) {
      const path = fileURLToPath(
        new URL(
          "../../bisim/web" + (pathname === "/" ? "/index.html" : pathname),
          import.meta.url,
        ),
      );
      return route.fulfill({ path });
    }
    const op = pathname.slice(5);
    const payload = request.postDataJSON();
    const json = {
      history: { runs: [], pins: null },
      read: { run: record, events: [] },
    }[op];
    if (json) return route.fulfill({ json });
    calls.push([op, payload]);
    expect(Object.keys(handlers)).toContain(op);
    const response = await handlers[op](payload);
    if (response === null) return route.abort();
    return route.fulfill({ json: response });
  });
  await page.goto("https://viewer.test/#run/" + record.id);
  await button(page, "More options").click();
  await page
    .getByRole("menuitem", { name: "Supervised repair" })
    .press("Enter");
  await expect(dialog(page)).toBeVisible();
  return calls;
}

test("repair is off by default and absent in the example", async ({ page }) => {
  const calls = await open(page, {
    repairs: () => ({ ...enabled, enabled: false, providers: [] }),
  });
  await expect(dialog(page)).toContainText("Repair is off");
  await expect(button(page, "Start Codex session")).toHaveCount(0);
  await expect(button(page, "Use existing chat")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(button(page, "More options")).toBeFocused();
  await page.goto("https://viewer.test/#example");
  await button(page, "More options").click();
  await expect(
    page.getByRole("menuitem", { name: "Back to Bisim" }),
  ).toBeVisible();
  await expect(
    page.getByRole("menuitem", { name: "Supervised repair" }),
  ).toHaveCount(0);
  expect(calls).toEqual([["repairs", scope]]);
});

test("keyboard authorization binds client and file before a separate patch confirmation", async ({
  page,
}) => {
  let started = false;
  const calls = await open(page, {
    repairs: () => ({
      ...enabled,
      attempts: started ? [{ ...attempt, provider: "claude" }] : [],
    }),
    repairpreview: ({ provider }) => ({
      ...preview,
      launch_proof: "proof-" + provider,
    }),
    repairstart: () => {
      started = true;
      return {
        ...enabled,
        attempts: [
          { ...attempt, provider: "claude", state: "checking", suite: null },
        ],
      };
    },
    repairapply: () => ({
      ...enabled,
      blocked: "Already applied",
      attempts: [{ ...attempt, provider: "claude", state: "applied" }],
    }),
  });
  await expect(button(page, "Start Codex session")).toBeEnabled();
  const authorize = button(page, "Start Claude Code session");
  await page.getByRole("tab", { name: "Codex" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Claude Code" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("combobox")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(dialog(page).getByText("Session details")).toBeFocused();
  const limits = dialog(page).getByText(/Attempt 1 of 3/);
  await expect(limits).toBeHidden();
  await expect(
    dialog(page).getByText("Opens in this project · Review before apply"),
  ).toBeVisible();
  await expect(authorize).toBeEnabled();
  await page.keyboard.press("Enter");
  await expect(limits).toBeVisible();
  await expect(limits).toContainText("15 min left");
  await expect(dialog(page).getByText(/can read other files/)).toBeVisible();
  await expect(dialog(page)).toContainText(preview.source);
  await check(page);
  expect(calls.every(([op]) => ["repairs", "repairpreview"].includes(op))).toBe(
    true,
  );
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  await expect(authorize).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(dialog(page)).toContainText("Rechecking failure");
  await expect(button(page, "Apply patch")).toHaveCount(0);
  await expect(dialog(page)).toContainText("Ready for review");
  expect(calls.filter(([op]) => op === "repairstart")).toEqual([
    [
      "repairstart",
      {
        ...scope,
        provider: "claude",
        file: "lib/checkout.js",
        proof: "proof-claude",
        launch: true,
      },
    ],
  ]);
  await check(page);
  await button(page, "Apply patch").click();
  await expect(dialog(page)).toContainText("No commit or merge");
  expect(calls.some(([op]) => op === "repairapply")).toBe(false);
  await button(page, "Back").click();
  await button(page, "Apply patch").click();
  await button(page, "Confirm apply").click();
  await expect(dialog(page)).toContainText("Applied locally");
  expect(calls.at(-1)).toEqual([
    "repairapply",
    {
      ...scope,
      attempt: attempt.id,
      fingerprint: attempt.fingerprint,
      reviewed: true,
    },
  ]);
});

test("mobile review compares attempts, keeps hostile text inert and saves a conflicting patch", async ({
  page,
}) => {
  await page.setViewportSize({ width: 360, height: 760 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  const hostile = '<img src="untrusted" onerror="alert()">';
  const attempts = [
    {
      ...attempt,
      id: "1".repeat(32),
      state: "failed",
      reason: "Saved $100.00 instead of $90.00.",
      suite: null,
      provider: "claude",
      diff: "+ " + hostile + "\n",
    },
    {
      ...attempt,
      id: "2".repeat(32),
      state: "stopped",
      suite: null,
      check: null,
      diff: null,
    },
    attempt,
  ];
  const history = {
    ...enabled,
    attempts,
    blocked: "All three attempts have been used.",
  };
  const calls = await open(page, {
    repairs: () => history,
    repairapply: () => ({
      ...history,
      attempts: [attempts[0], attempts[1], { ...attempt, state: "conflict" }],
    }),
    repairdiscard: () => ({
      ...history,
      attempts: [
        attempts[0],
        attempts[1],
        { ...attempt, state: "discarded", diff: null },
      ],
    }),
  });
  await expect(dialog(page)).toContainText("Ready for review");
  await check(page);
  await page.getByRole("tab", { name: "Attempt 1" }).click();
  await expect(dialog(page)).toContainText(attempts[0].reason);
  await expect(dialog(page)).toContainText(hostile);
  await expect(dialog(page).locator("img")).toHaveCount(0);
  await expect(button(page, "Apply patch")).toHaveCount(0);
  await expect(button(page, "New attempt")).toHaveCount(0);
  await page.keyboard.press("ArrowRight");
  await expect(dialog(page)).toContainText("Stopped");
  await page.keyboard.press("ArrowRight");
  await button(page, "Apply patch").click();
  await button(page, "Confirm apply").click();
  await expect(dialog(page)).toContainText("Working copy changed");
  await expect(button(page, "Apply patch")).toHaveCount(0);
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    button(page, "Save patch").click(),
  ]);
  expect(download.suggestedFilename()).toBe("bisim.patch");
  expect(await readFile(await download.path(), "utf8")).toBe(diff);
  await button(page, "Discard").click();
  expect(calls.at(-1)[0]).toBe("repairapply");
  await button(page, "Confirm discard").click();
  await expect(dialog(page)).toContainText("Discarded");
  expect(calls.at(-1)).toEqual([
    "repairdiscard",
    { ...scope, attempt: attempt.id },
  ]);
  await expect(
    dialog(page).getByRole("region", { name: "Proposed changes" }),
  ).toHaveCount(0);
});

test("copy the task and stop after reconnecting to a signed-in session", async ({
  page,
}) => {
  const prompt =
    "Run bisim proposal " + scope.id + " wholesale " + attempt.id + " --json";
  await page.setViewportSize({ width: 360, height: 800 });
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", {
      value: {
        writeText: async (text) => {
          window.copied = text;
        },
      },
    });
  });
  const ongoing = {
    prompt,
    ...attempt,
    state: "proposing",
    suite: null,
    check: null,
    diff: null,
  };
  let reads = 0;
  const calls = await open(page, {
    repairs: () =>
      ++reads === 1
        ? enabled
        : reads === 2
          ? null
          : { ...enabled, attempts: [ongoing] },
    repairpreview: () => preview,
    repairstart: () => ({ ...enabled, attempts: [ongoing] }),
    repairstop: () => ({
      ...enabled,
      attempts: [{ ...ongoing, state: "stopped" }],
      blocked: "The 15-minute repair window ended.",
    }),
  });
  await button(page, "Use existing chat").click();
  await expect(dialog(page)).toContainText("Waiting for Codex");
  expect(calls.find(([op]) => op === "repairstart")).toEqual([
    "repairstart",
    {
      ...scope,
      provider: "codex",
      file: attempt.file,
      proof: preview.proof,
      launch: false,
    },
  ]);
  await expect(page.getByRole("region", { name: "Repair task" })).toHaveText(
    prompt,
  );
  await button(page, "Copy task").click();
  expect(await page.evaluate(() => window.copied)).toEqual(prompt);
  await expect(dialog(page)).toContainText("Disconnected");
  await expect(dialog(page)).not.toContainText("Disconnected");
  await button(page, "Stop attempt").click();
  await expect(dialog(page)).toContainText("repair window ended");
  await expect(button(page, "New attempt")).toHaveCount(0);
  expect(calls.at(-1)).toEqual([
    "repairstop",
    { ...scope, attempt: attempt.id },
  ]);
});

test("retry previews only the chosen file and reports worktree access before authorization at 200% zoom", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.addInitScript(() =>
    document.addEventListener("DOMContentLoaded", () => {
      document.documentElement.style.zoom = 2;
    }),
  );
  const record = structuredClone(run);
  record.plan.candidate.revision = "worktree:" + "1a2b".repeat(16);
  const history = {
    ...enabled,
    providers: ["codex"],
    attempts: [{ ...attempt, state: "failed", suite: null }],
  };
  const calls = await open(
    page,
    {
      repairs: () => history,
      repairpreview: ({ file }) => ({
        ...preview,
        source:
          file === "lib/orders.js"
            ? "function placeOrder() {}"
            : preview.source,
        remaining_seconds: 530,
      }),
    },
    record,
  );
  await button(page, "New attempt").click();
  await expect(dialog(page)).toContainText("Copy 1a2b1a2b");
  await expect(dialog(page)).toContainText("private copy");
  const authorize = button(page, "Start Codex session");
  await expect(authorize).toBeEnabled();
  await dialog(page).locator("summary").click();
  await expect(dialog(page)).toContainText(preview.source);
  await page.getByRole("combobox").selectOption("lib/orders.js");
  await expect(authorize).toBeDisabled();
  await expect(dialog(page)).toContainText("function placeOrder()");
  await expect(dialog(page)).not.toContainText(preview.source);
  expect(calls.at(-1)).toEqual([
    "repairpreview",
    { ...scope, provider: "codex", file: "lib/orders.js" },
  ]);
  await check(page);
  await button(page, "Back to attempts").click();
  await expect(dialog(page)).toContainText("Verification failed");
  await button(page, "Open original case report cccccccc").click();
  await expect(page).toHaveURL("https://viewer.test/#report/" + attempt.check);
  expect(calls.some(([op]) => op === "repairstart")).toBe(false);
});

for (const launched of [true, false]) {
  test(
    "session launch " +
      (launched ? "opens a terminal" : "offers manual handoff on failure"),
    async ({ page }) => {
      const task = {
        ...attempt,
        state: "proposing",
        prompt: "Read the synthetic checkout failure.",
        launch: true,
        launched,
        reason: launched ? null : "Could not open a terminal.",
        check: null,
        suite: null,
        diff: null,
      };
      let started = false;
      const calls = await open(page, {
        repairs: () => (started ? { ...enabled, attempts: [task] } : enabled),
        repairpreview: () => preview,
        repairstart: () => {
          started = true;
          return {
            ...enabled,
            attempts: [{ ...task, launched: false, reason: null }],
          };
        },
      });
      await button(page, "Start Codex session").click();
      await expect(dialog(page)).toContainText("Opening Codex");
      await expect(button(page, "Copy task")).toHaveCount(0);
      await expect(dialog(page)).toContainText("Waiting for Codex");
      await expect(dialog(page)).toContainText("You control the terminal");
      if (launched) {
        await expect(dialog(page)).toContainText(
          "Continue in the new terminal",
        );
        await button(page, "Show task").click();
      } else {
        await expect(dialog(page)).toContainText(task.reason);
        await expect(button(page, "Show task")).toHaveCount(0);
      }
      await expect(dialog(page)).toContainText(task.prompt);
      await check(page);
      expect(calls.filter(([op]) => op === "repairstart")).toEqual([
        [
          "repairstart",
          {
            ...scope,
            provider: "codex",
            file: attempt.file,
            proof: preview.launch_proof,
            launch: true,
          },
        ],
      ]);
    },
  );
}
