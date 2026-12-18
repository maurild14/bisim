// Opt-in browser qualification. Never invoked by npm test. No traces, browser
// profiles, credentials, downloaded bytes or private reports are retained.
import { chromium } from "playwright";
import { once } from "node:events";
import { spawn } from "node:child_process";
import { readFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";

const commit = "9a3d124e5513af792aa46174bf7ab17fcc10b91e";
const project =
  "https://github.com/sindresorhus/is-url-superb/commit/" + commit;
const local = String.raw`
import os, threading
from tempfile import TemporaryDirectory
from pathlib import Path

with TemporaryDirectory() as tmp:
    os.environ["BISIM_STATE_HOME"]=str(Path(tmp).resolve()/"state")
    os.environ["BISIM_AUTONOMOUS"]="0"
    os.environ.pop("BISIM_AGENT_CODEX_HOME",None)
    os.environ.pop("BISIM_AGENT_CLAUDE_KEY",None)
    from bisim.viewer import Server
    from bisim.repo_cli import WorkspaceViewer
    with Server(None, repository=WorkspaceViewer()) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        print(server.link()+"repo",flush=True)
        input()
        server.shutdown()
`;

const mode = process.argv[2];
const env = process.env;
const hosted = mode === "hosted";
let stage = "Check trial arguments",
  browser,
  server;
const check = (value) => {
  if (!value) throw new Error();
};
async function launch() {
  if (!hosted) {
    check(mode === "inspect");
    stage = "Start the local viewer";
    server = spawn(env.BISIM_PYTHON || "python", ["-u", "-c", local], {
      windowsHide: true,
      stdio: ["pipe", "pipe", "ignore"],
      cwd: fileURLToPath(new URL("../", import.meta.url)),
    });
    const [link] = await Promise.race([
      once(server.stdout, "data"),
      once(server, "exit"),
    ]);
    check(Buffer.isBuffer(link));
    return link.toString().trim();
  }
  check(env.BISIM_AUTHORIZE_TRIAL === "one-public-migration");
  const site = new URL(env.BISIM_TRIAL_SITE);
  check(site.protocol === "https:" && site.href === site.origin + "/");
  check(
    env.BISIM_TRIAL_ACCOUNT &&
      env.BISIM_TRIAL_PASSWORD &&
      ["codex", "claude"].includes(env.BISIM_TRIAL_PROVIDER) &&
      env.BISIM_TRIAL_MODEL &&
      env.BISIM_TRIAL_EFFORT &&
      env.BISIM_TRIAL_MODEL !== "auto" &&
      env.BISIM_TRIAL_EFFORT !== "auto",
  );
  return site.href;
}
async function download(page, name) {
  const pending = page.waitForEvent("download");
  await page.getByRole("button", { name, exact: true }).click();
  const file = await pending;
  const bytes = await readFile(await file.path());
  await file.delete();
  return bytes;
}
try {
  const url = await launch();
  stage = "Load the trusted viewer";
  browser = await chromium.launch();
  const page = await browser.newPage({
    serviceWorkers: "block",
    reducedMotion: "reduce",
  });
  await page.route("**/*", (route) =>
    new URL(route.request().url()).origin === new URL(url).origin
      ? route.continue()
      : route.abort(),
  );
  await page.goto(url);
  const button = (name) => page.getByRole("button", { name, exact: true });
  if (hosted) {
    stage = "Authenticate the assigned account";
    check(new URL(page.url()).origin === new URL(url).origin);
    await page.getByLabel("Account").fill(env.BISIM_TRIAL_ACCOUNT);
    await page.getByLabel("Password").fill(env.BISIM_TRIAL_PASSWORD);
    await button("Sign in").click();
    stage = "Resolve an authorized non-default model and effort";
    await page.getByText("Agent settings").click();
    const select = (name) => page.getByRole("combobox", { name, exact: true });
    await select("Provider").selectOption(env.BISIM_TRIAL_PROVIDER);
    await select("Model").selectOption(env.BISIM_TRIAL_MODEL);
    check(
      (await select("Model")
        .locator("option:checked")
        .getAttribute("data-default")) === "false",
    );
    await select("Effort").selectOption(env.BISIM_TRIAL_EFFORT);
    check(await page.getByLabel("Export privately").isChecked());
  }
  stage = "Submit the public pin";
  await page.getByLabel("Source GitHub URL").fill(project);
  await page.getByLabel("Destination language").fill("Python");
  const started = Date.now();
  await button(hosted ? "Migrate" : "Inspect repository").click();
  await page.waitForURL(/#repo\/job\//);
  const receipt_ms = Date.now() - started;
  stage = "Wait for terminal outcome";
  await page
    .getByRole("heading", {
      level: 1,
      name: /^(Inspected|Blocked|Difference found|Verified scope|Cancelled|Expired|Disputed|Checked scope matched)$/,
    })
    .waitFor({ timeout: hosted ? 1900000 : 125000 });
  const report = JSON.parse((await download(page, "Report JSON")).toString());
  const summary = {
    mode,
    state: report.state,
    receipt_ms,
    elapsed_ms: Date.now() - started,
    starts: report.starts,
    interventions: report.interventions,
    files: report.inventory?.files,
    components: report.inventory?.components,
    omitted: report.inventory?.omitted,
  };
  console.log(JSON.stringify(summary));
  stage = "Confirm the public pin and decision";
  check(report.inventory.revision === commit && report.interventions === 0);
  if (hosted) {
    check(
      report.state === "verified" &&
        report.starts <= 7 &&
        report.receipt?.retest?.passed,
    );
    stage = "Confirm archive digest";
    const archive = await download(page, "Download verified scope");
    check(
      createHash("sha256").update(archive).digest("hex") ===
        report.receipt.artifact_digest,
    );
    stage = "Confirm each role and observed provider settings";
    const attempts = report.attempts;
    check(
      ["analyst", "author", "reviewer"].every((role) =>
        attempts.some((a) => a.role === role),
      ),
    );
    check(
      attempts.every(
        (a) =>
          a.provider === env.BISIM_TRIAL_PROVIDER &&
          a.observed?.model === env.BISIM_TRIAL_MODEL &&
          a.observed?.effort === env.BISIM_TRIAL_EFFORT,
      ),
    );
    console.log(
      JSON.stringify({
        archive_verified: true,
        settings_verified: true,
        author_starts: report.author_starts,
        repair_exercised: report.author_starts > 1,
      }),
    );
  } else check(report.state === "inspected" && report.starts === 0);
} catch {
  console.error("Trial blocked or failed at step · " + stage);
  process.exitCode = 1;
} finally {
  if (browser) await browser.close();
  if (server?.exitCode === null) server.stdin.end("\n");
}
