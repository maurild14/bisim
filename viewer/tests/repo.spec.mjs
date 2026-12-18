import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { fileURLToPath } from "node:url";

// The native picker and worker observations are synthetic. The authenticated
// service, persisted state, evaluator and reviewer decisions are real.
const fixture = String.raw`
import json, os, threading, secrets, shutil, sqlite3, subprocess, sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from io import BytesIO

def public_fixture(project, ref, component, tree):
    assert project == "synthetic/example"
    for path, data in [("index.js", b"export default value => value;"), ("package.json", b'{"type":"module","main":"index.js"}')]:
        tree.claim(path)
        tree.write(path, BytesIO(data), len(data), "100644")
    return "f"*40

def observed(profile,path,role,case,**kwargs):
    binding=case["steps"][0]["target" if role=="T" else "source"]
    value=(binding["argv"] or [""])[0]
    if role=="R2" and value=="unstable":
        value="changed"
    if role=="T" and value=="bad":
        value="different"
    response={"stdout":value,"stderr":"","exit":0}
    if binding["channel"]=="browser":
        response={"status":200,"body":[step["name"] for step in binding["body"] if step["action"]=="read"]}
    return dict(generation=secrets.token_hex(16), reset=secrets.token_hex(16),
        artifact="1"*64, facts={case["steps"][0]["id"]:{"response":response}},gaps=[])

with TemporaryDirectory() as home:
    root = Path(home).resolve()
    os.environ["BISIM_STATE_HOME"] = str(root / "state")
    os.environ.pop("BISIM_AGENT_CLAUDE_KEY", None)
    os.environ.pop("BISIM_AGENT_CODEX_HOME", None)
    os.environ.update(BISIM_SOURCE_IMAGE="sha256:"+"1"*64, BISIM_TARGET_IMAGE="sha256:"+"2"*64, BISIM_REPO_RELEASE="3"*64)
    # Pin the verifier code for the lifetime of a test even during local edits.
    shutil.copytree("bisim", root/"bisim",ignore=shutil.ignore_patterns("__pycache__"))
    sys.path.insert(0, str(root))
    from bisim.viewer import Server
    from bisim.repo_cli import WorkspaceViewer
    db=sqlite3.connect(root/"frozen.db")
    db.executescript("CREATE TABLE records(owner TEXT, number INTEGER, active INTEGER,PRIMARY KEY(owner,number));INSERT INTO records VALUES ('a',1,0),('b',1,1);")
    db.close()
    class PickDatabase(WorkspaceViewer):
        def request(self,body):
            if body=={"action":"database"}:
                self.databases["fixture"]=str(root/"frozen.db")
                return {"handle":"fixture"}
            return super().request(body)
    for key in ("old", "new"):
        path = root / key
        path.mkdir()
        (path / "go.mod").write_text("module synthetic\n")
        (path / "main.go").write_text("package main\nfunc main() {}\n")
    repository = PickDatabase()
    with patch("bisim.repo_intake._github", public_fixture), patch("bisim.viewer.choose_folder", side_effect=[root/"old",root/"new",root]), patch("bisim.repo_driver.observe",observed), Server(None, repository=repository) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        print(server.link()+"repo/guided",flush=True)
        while token := input():
            if token=="expand":
                for i in range(105):
                    (root/"new"/("z%03d.txt"%i)).write_text("synthetic")
                    (root/"old"/("private%03d"%i)).mkdir()
                    (root/"old"/("private%03d"%i)/".env").write_text("")
                print("expanded", flush=True)
                continue
            if token.startswith("view "):
                repository.initial = token[5:]
                print("ready", flush=True)
                continue
            def task(operation, data=b""):
                result = subprocess.run([sys.executable, "-m", "bisim", "repo", "task", operation, "--json"],
                    cwd=root, env={**os.environ,"BISIM_REPO_TASK":token},
                    input=data, capture_output=True, timeout=15, check=True)
                return json.loads(result.stdout)
            author = task("read")
            assert "challenge" not in json.dumps(author)
            assert author["files"] == ["program.py","README.md"]
            task("submit", json.dumps({"schema":"proposal/v1","base":author["base"],"changes":[
                {"action":"create","path":name,"preimage":None,"content":"synthetic\n"}
                for name in author["files"]]}).encode())
        server.shutdown()
`;
let server;
const button = (page, name) => page.getByRole("button", { name, exact: true });
test.beforeEach(async ({ page }) => {
  server = spawn(process.env.BISIM_PYTHON || "python", ["-u", "-c", fixture], {
    cwd: fileURLToPath(new URL("../../", import.meta.url)),
    windowsHide: true,
    stdio: ["pipe", "pipe", "ignore"],
  });
  const [url] = await Promise.race([
    once(server.stdout, "data"),
    once(server, "exit"),
  ]);
  if (!Buffer.isBuffer(url))
    throw new Error("Unable to start repository viewer");
  await page.goto(url.toString().trim());
  await expect(page.getByRole("tab", { name: "Compare" })).toBeVisible();
  expect(page.url()).not.toContain("session=");
});
test.afterEach(async () => {
  if (server?.exitCode === null) {
    const finished = once(server, "exit");
    server.stdin.end("\n");
    await finished;
  }
});

async function approve(page, migrate = false) {
  const side = { image: "sha256:" + "1".repeat(64), invoke: ["program"] };
  await button(page, "Edit profile").click();
  await page.getByLabel("Runner profile JSON").fill(
    JSON.stringify({
      schema: "runner-profile/v1",
      release: "2".repeat(64),
      source: side,
      target: side,
    }),
  );
  await button(page, "Import profile").click();
  await button(page, "Edit scope").click();
  const cases = ["control", "counterexample", "challenge"].map((kind) => {
    const expected = !migrate && kind === "counterexample" ? "bad" : kind;
    const binding = { channel: "cli", argv: [expected] };
    return {
      id: kind,
      kind,
      actor: "operator",
      entity: "item",
      steps: [{ id: "action", source: binding, target: binding }],
      rules: [
        {
          id: "output",
          step: "action",
          at: "response",
          path: "/stdout",
          expected,
        },
      ],
    };
  });
  await page.getByLabel("Scope JSON").fill(
    JSON.stringify({
      schema: "scope/v1",
      selected: ["inspect"],
      operations: [{ id: "inspect", schema: "operation/v3", cases }],
      tasks: migrate
        ? [
            {
              id: "package",
              files: ["program.py", "README.md"],
              operations: ["inspect"],
            },
          ]
        : [],
    }),
  );
  if (migrate) {
    const client = page.getByLabel("Author client");
    await client.selectOption("codex");
    await expect(page.getByLabel("Maximum paid starts")).toHaveValue("0");
    await expect(
      page.getByLabel("Include provider access in the approval request"),
    ).not.toBeChecked();
    await client.selectOption("cli");
  }
  await button(page, "Import plan").click();
  for (const name of [
    "Capture source",
    "Approve scope",
    "Run approved scope",
  ]) {
    await button(page, name).click();
    await page
      .getByRole("dialog")
      .getByRole("button", {
        name: name === "Run approved scope" ? "Run scope" : name,
      })
      .click();
  }
}

test("Authenticated repository viewer inspects an intake fixture without an agent and reopens its record", async ({
  page,
}) => {
  await button(page, "Bisim").click();
  await expect(
    page.getByRole("heading", { name: "Migrate a repository" }),
  ).toBeVisible();
  const url = "https://github.com/synthetic/example";
  await page.getByLabel("Source GitHub URL").fill(url);
  await page.getByLabel("Destination language").fill("Python");
  await button(page, "Inspect repository").click();
  const result = page.getByRole("heading", { name: "Inspected", exact: true });
  await expect(result).toBeVisible();
  await expect(page.getByText(/0 agent starts/)).toBeVisible();
  await page.reload();
  await expect(result).toBeVisible();
  await button(page, "Return to draft").click();
  await expect(page.getByLabel("Source GitHub URL")).toHaveValue(url);
  await button(page, "Recent workspaces").click();
  await page
    .getByRole("button", { name: /Inspect Python .* Inspected/ })
    .click();
  await expect(result).toBeVisible();
  await button(page, "New workspace").click();
  await button(page, "Guided mode").click();
  await expect(button(page, "Choose source folder")).toBeVisible();
});

async function guided(page, migrate = false) {
  if (migrate) {
    await page.getByRole("tab", { name: "Migrate" }).click();
    await page.getByLabel("Target language").fill("python");
  }
  await button(page, "Choose source folder").click();
  if (!migrate) await button(page, "Choose target folder").click();
  await button(
    page,
    migrate ? "Inspect source" : "Inspect repositories",
  ).click();
  await button(page, "Discover behavior").click();
  await button(page, "Edit profile").click();
  await page.getByLabel("Reviewed driver SHA-256").fill("2".repeat(64));
  for (const side of ["Source", "Target"]) {
    await page.getByLabel(side + " image ID").fill("sha256:" + "1".repeat(64));
    await page.getByLabel(side + " invocation").fill("python3\nmain.py");
  }
  await button(page, "Import profile").click();
  await button(page, "Edit scope").click();
}
async function runGuided(page) {
  await button(page, "Import plan").click();
  for (const step of [
    "Capture source",
    "Approve scope",
    "Run approved scope",
  ]) {
    await button(page, step).click();
    await button(
      page.getByRole("dialog"),
      step === "Run approved scope" ? "Run scope" : step,
    ).click();
  }
}
async function addCommand(page) {
  await button(page, "Add operation").click();
  for (const value of ["control", "bad", "private-example"]) {
    const i = ["control", "bad", "private-example"].indexOf(value);
    const row = page.locator(".repo-checks details").nth(i);
    await row.locator("summary").click();
    await row.getByLabel("Source arguments").fill(value);
    await row.getByLabel("Expected stdout").fill(value);
  }
}
test("Guided compare runs inputs and strict rules without editing JSON", async ({
  page,
}) => {
  await guided(page);
  await addCommand(page);
  await page.setViewportSize({ width: 360, height: 760 });
  await accessible(page);
  await runGuided(page);
  await expect(page.getByRole("heading", { name: "Regression" })).toBeVisible();
  await expect(page.getByText('"different"', { exact: true })).toBeVisible();
});
test("Guided browser actions become executable checks", async ({ page }) => {
  await guided(page);
  await page
    .getByRole("combobox", { name: "Interface", exact: true })
    .selectOption("browser");
  await button(page, "Add operation").click();
  for (let i = 0; i < 3; i++) {
    const row = page.locator(".repo-checks details").nth(i);
    await row.locator("summary").click();
    await row.getByLabel("Source path").fill("/view/" + i);
    await row.getByLabel("Accessible name").fill("Page " + i);
    await row.getByLabel("Expected first read").fill("Page " + i);
  }
  await runGuided(page);
  await expect(
    page.getByRole("heading", { name: "Selected checks passed" }),
  ).toBeVisible();
});
test("A stable source can suggest a correction, but an unstable source never can", async ({
  page,
}) => {
  await guided(page);
  await addCommand(page);
  await page.getByLabel("Expected stdout").first().fill("unknown");
  async function capture() {
    await button(page, "Import plan").click();
    await button(page, "Capture source").click();
    await button(page.getByRole("dialog"), "Capture source").click();
    await expect(
      page.getByRole("heading", { name: "Source checks incomplete" }),
    ).toBeVisible();
    await expect(button(page, "Approve scope")).toHaveCount(0);
  }
  await capture();
  await button(page, "Review observed expectations").click();
  await page.locator(".repo-checks details summary").first().click();
  await expect(page.getByLabel("Expected stdout").first()).toHaveValue(
    "control",
  );
  await page.getByLabel("Source arguments").first().fill("unstable");
  await capture();
  await expect(button(page, "Review observed expectations")).toHaveCount(0);
});
test("Guided migration previews scoped context and withholds challenge inputs", async ({
  page,
}) => {
  await guided(page, true);
  await addCommand(page);
  const files = page.getByLabel("Allowed files");
  await expect(files).toHaveValue(/pyproject.toml/);
  await files.fill("program.py\nREADME.md");
  await button(page, "Append public CLI examples").click();
  const context = page.getByLabel("Author instructions");
  await expect(context).toHaveValue(/control/);
  await expect(context).not.toHaveValue(/private-example/);
  await runGuided(page);
  await expect(
    page.getByRole("heading", { name: "cli · authorized" }),
  ).toBeVisible();
  await expect(
    page.getByText("program.py, README.md", { exact: true }),
  ).toBeVisible();
});
test("Frozen case fails, reproduces on a new run and stays out of acceptance", async ({
  page,
}) => {
  for (const side of ["source", "target"])
    await button(page, "Choose " + side + " folder").click();
  await button(page, "Inspect repositories").click();
  await approve(page);
  const heading = page.getByRole("heading", { name: "Regression" });
  await expect(heading).toBeVisible();
  await expect(page.getByText('"different"', { exact: true })).toBeVisible();
  await expect(button(page, "Accept result")).toHaveCount(0);
  await accessible(page);
  const url = page.url();
  await button(page, "Replay case").click();
  const reduce = page.getByLabel("Test a shorter failing sequence");
  await expect(reduce).not.toBeChecked();
  await reduce.check();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Replay case" })
    .click();
  await expect(page).not.toHaveURL(url);
  await expect(heading).toBeVisible();
  const replay = page.url();
  const ready = once(server.stdout, "data");
  server.stdin.write("view " + replay.split("/").at(-1) + "\n");
  await ready;
  await page.goto(replay.split("#")[0] + "#repo");
  await expect(page).toHaveURL(replay);
  await page.reload();
  await expect(heading).toBeVisible();
  await button(page, "CI report").click();
  await expect(page.getByRole("heading", { name: "CI report" })).toBeVisible();
  await expect(
    page.getByRole("status").filter({ hasText: "CI report" }),
  ).not.toContainText("different");
});

test("Migrate through private CLI handoff, resume, review, export and recheck", async ({
  page,
}) => {
  test.setTimeout(100000);
  await page.getByRole("tab", { name: "Migrate" }).click();
  await page.getByLabel("Target language").fill("python");
  await button(page, "Choose source folder").click();
  await button(page, "Inspect source").click();
  await approve(page, true);
  await expect(
    page.getByRole("heading", { name: "cli · authorized" }),
  ).toBeVisible();
  await page.reload();
  await page.getByText("Private handoff").click();
  const token = await page.locator(".repo-gap details code").textContent();
  server.stdin.write(token + "\n");
  await expect(
    page.getByRole("heading", { name: "cli · submitted" }),
  ).toBeVisible({ timeout: 35000 });
  await page.getByText("Review changes").click();
  await expect(page.locator(".repo-gap pre")).toContainText("+synthetic");
  const confirm = async (name) => {
    await button(page, name).click();
    await page.getByRole("dialog").getByRole("button", { name }).click();
  };
  await confirm("Resume work");
  const passed = page.getByRole("heading", { name: "Selected checks passed" });
  await expect(passed).toBeVisible();
  await expect(page.getByText("Review changes")).toBeVisible();
  const original = page.url();
  await confirm("Accept result");
  await button(page, "View result").click();
  await button(page, "Export delivery").click();
  await confirm("Verify delivery");
  await expect(page).not.toHaveURL(original);
  await expect(passed).toBeVisible();
  await expect(button(page, "Accept result")).toHaveCount(0);
});
async function accessible(page) {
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

async function rehearse(page, mode) {
  await page.getByRole("tab", { name: "Migrate" }).click();
  await button(page, "Choose source folder").click();
  await page.getByText("Runtime and data").click();
  await page.getByLabel("Data mode").selectOption(mode);
  if (mode === "move") await page.getByLabel("Target language").fill("python");
  await button(page, "Inspect source").click();
  await button(page, "Rehearse transfer").click();
  await button(page, "Choose database").click();
  const mapping = { tenant: "owner", num: "number", live: "active" };
  const doc = {
    schema: "offline-transfer/v1",
    target: "sqlite",
    interrupt: "after",
    recovery: "reverse",
    budget_ms: 60000,
    chunk: 1,
    tables: [
      {
        source: "records",
        target: "items",
        columns: { tenant: "text", num: "integer", live: "boolean" },
        mapping,
        projection: mapping,
        key: ["tenant", "num"],
        references: {},
      },
    ],
    edits: [{ table: "items", key: ["a", 1], column: "live", value: true }],
  };
  const edit = page.getByLabel("Transfer plan JSON");
  if (mode === "only") {
    await button(page, "Suggest mapping").click();
    await expect(edit).toHaveValue(/offline-transfer/);
  }
  await edit.fill(JSON.stringify(doc));
  await button(page, "Preview transfer").click();
  if (mode === "move") {
    await expect(page.getByRole("alert")).toContainText(
      "target store mismatch",
    );
    await expect(button(page, "Confirm transfer")).toHaveCount(0);
    doc.target = "postgres";
    await edit.fill(JSON.stringify(doc));
    await button(page, "Preview transfer").click();
  }
  await expect(button(page, "Confirm transfer")).toBeVisible();
  await edit.fill(JSON.stringify({ ...doc, interrupt: "before" }));
  await expect(button(page, "Confirm transfer")).toHaveCount(0);
  await button(page, "Preview transfer").click();
  if (mode === "move" && process.env.BISIM_TRANSFER_E2E !== "1") {
    await expect(button(page, "Confirm transfer")).toBeVisible();
    return;
  }
  await button(page, "Confirm transfer").click();
  await expect(
    page.getByRole("heading", { name: "Transfer · pass" }),
  ).toBeVisible();
  await expect(page.getByText("Application behavior unverified")).toBeVisible();
}
test("Data-only rehearsal requires an exact preview and keeps the application unverified", async ({
  page,
}) => {
  await rehearse(page, "only");
  await expect(button(page, "Export recovery kit")).toHaveCount(0);
  await button(page, "Accept transfer").click();
  await button(page.getByRole("dialog"), "Accept result").click();
  await expect(button(page, "Export recovery kit")).toBeVisible();
});
test("Independent inventory pages include uneven omissions and files", async ({
  page,
}) => {
  server.stdin.write("expand\n");
  await once(server.stdout, "data");
  for (const side of ["source", "target"])
    await button(page, "Choose " + side + " folder").click();
  await button(page, "Inspect repositories").click();
  await button(page, "Browse files").click();
  const left = page.getByRole("navigation", { name: "Source inventory pages" });
  const right = page.getByRole("navigation", {
    name: "Target inventory pages",
  });
  await button(right, "Next").click();
  await expect(page.getByText("z104.txt", { exact: true })).toBeVisible();
  await expect(left).toContainText("Page 1 of 2");
  await button(left, "Next").click();
  await expect(left).toContainText("Page 2 of 2");
  await expect(right).toContainText("Page 2 of 2");
  await expect(button(right, "Next")).toBeDisabled();
});
test("Generate, inspect and capture a draft without automatic approval", async ({
  page,
}) => {
  for (const side of ["source", "target"])
    await button(page, "Choose " + side + " folder").click();
  await button(page, "Inspect repositories").click();
  await button(page, "Generate checks").click();
  await expect(page.getByText(/Generated inputs/)).toBeVisible();
  await button(page, "Capture source").click();
  await button(page.getByRole("dialog"), "Capture source").click();
  await expect(page.getByText(/Expectations derived/)).toBeVisible();
  await expect(button(page, "Approve scope")).toBeVisible();
  await expect(button(page, "Run approved scope")).toHaveCount(0);
});
test("Move rejects a mismatched store and permits PostgreSQL review", async ({
  page,
}) => {
  test.setTimeout(150000);
  await rehearse(page, "move");
  if (process.env.BISIM_TRANSFER_E2E !== "1") return;
  await page.reload();
  await expect(button(page, "Edit profile")).toBeVisible();
  await approve(page, true);
  await expect(
    page.getByRole("heading", { name: "cli · authorized" }),
  ).toBeVisible();
  await expect(button(page, "Rehearse transfer")).toHaveCount(0);
});
test("Compare can rehearse a transfer without an author", async ({ page }) => {
  for (const side of ["source", "target"])
    await button(page, "Choose " + side + " folder").click();
  await page.getByLabel(/seeded and migrated PostgreSQL/).check();
  await button(page, "Inspect repositories").click();
  await expect(button(page, "Rehearse transfer")).toBeVisible();
  await page.reload();
  await expect(button(page, "Rehearse transfer")).toBeVisible();
});
test("Compare uses native handles and reopens an inspected draft", async ({
  page,
}) => {
  await accessible(page);
  for (const side of ["source", "target"])
    await button(page, "Choose " + side + " folder").click();
  await button(page, "Inspect repositories").click();
  await expect(
    page.getByRole("heading", { name: "Review scope" }),
  ).toBeVisible();
  await expect(page.getByText("2 files", { exact: true })).toHaveCount(2);
  await page.reload();
  await expect(button(page, "Discover behavior")).toBeVisible();
  await page.setViewportSize({ width: 360, height: 720 });
  await accessible(page);
  await button(page, "Browse files").click();
  await expect(
    page.getByText("main.go", { exact: true }).first(),
  ).toBeVisible();
  await button(page, "Discover behavior").click();
  await expect(button(page, "Edit profile")).toBeVisible();
  await button(page, "Edit profile").click();
  const doc = page.getByLabel("Runner profile JSON");
  await expect(doc).toHaveValue(/runner-profile/);
  await doc.fill('{"invalid":true}');
  await button(page, "Import profile").click();
  await expect(page.getByRole("alert")).toBeVisible();
});
test("Migrate starts blank and GitHub access requires a separate action", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 360, height: 720 });
  await page.getByRole("tab", { name: "Compare" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Migrate" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await page.getByLabel("Target language").fill("python");
  await page
    .getByLabel("Source GitHub URL")
    .fill("https://github.com/synthetic/remote");
  await accessible(page);
  await button(page, "Preview access").click();
  await expect(button(page, "Fetch and inspect")).toBeVisible();
  await button(page, "Back").click();
  await button(page, "Choose source folder").click();
  await button(page, "Inspect source").click();
  await expect(
    page.getByRole("heading", { name: "Review scope" }),
  ).toBeVisible();
  await expect(page.getByText("Empty destination")).toBeVisible();
  await accessible(page);
  await button(page, "Cancel workspace").click();
  await button(page, "Confirm cancellation").click();
  await expect(page.getByRole("heading", { name: "Cancelled" })).toBeVisible();
});
