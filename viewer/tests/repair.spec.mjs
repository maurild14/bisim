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
  budget_cents: 50,
  state: "verified",
  reason: null,
  fingerprint: "e".repeat(64),
  diff,
  cost_cents: 4,
  input_tokens: 1024,
  output_tokens: 921,
  check: "c".repeat(32),
  suite: "d".repeat(32),
};
const enabled = {
  enabled: true,
  providers: ["codex", "claude"],
  files: ["lib/checkout.js", "lib/orders.js"],
  max_cents: 100,
  attempts: [],
  blocked: null,
};
const preview = {
  proof: "preview",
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
  await page.getByRole("menuitem", { name: "Supervised repair" }).click();
  await expect(dialog(page)).toBeVisible();
  return calls;
}

test("repair is off by default and absent in the example", async ({ page }) => {
  const calls = await open(page, {
    repairs: () => ({ ...enabled, enabled: false, providers: [] }),
  });
  await expect(dialog(page)).toContainText("Repair is off");
  await expect(button(page, "Authorize attempt")).toHaveCount(0);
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

test("keyboard authorization binds provider, file and valid budget before a separate patch confirmation", async ({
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
      proof: "proof-" + provider,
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
  const authorize = button(page, "Authorize attempt");
  await expect(authorize).toBeEnabled();
  await page.getByRole("tab", { name: "Codex" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Claude Code" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("combobox")).toBeFocused();
  await page.keyboard.press("Tab");
  const budget = page.getByRole("textbox", { name: /Budget/ });
  await expect(budget).toBeFocused();
  for (const bad of ["0", "0.001", "1.01", "1e0"]) {
    await budget.fill(bad);
    await expect(authorize).toBeDisabled();
  }
  await budget.fill("0.50");
  await expect(authorize).toBeEnabled();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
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
        budget_cents: 50,
        proof: "proof-claude",
      },
    ],
  ]);
  await expect(dialog(page)).toContainText("$0.04 spent");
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
