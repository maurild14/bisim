// Read the real browser result for one locally reviewed comparison receipt.
// Only the ID is sent to the private loopback viewer. Never print its URL.
import { spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { resolve } from "node:path";
import { createInterface } from "node:readline";
import { isDeepStrictEqual } from "node:util";

const require = createRequire(
  new URL("../viewer/package.json", import.meta.url),
);
const { chromium } = require("@playwright/test");

function requireMatch(value) {
  if (!value) throw new Error("Receipt mismatch");
}
const python = process.env.BISIM_PYTHON || "python";
function readReport(id) {
  const packet = {
    jsonrpc: "2.0",
    id: 1,
    method: "tools/call",
    params: {
      name: "read_report",
      arguments: {},
      _meta: {
        "io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientCapabilities": {},
        "io.modelcontextprotocol/clientInfo": {
          name: "qualification",
          version: "1",
        },
      },
    },
  };
  const mcp = spawnSync(python, ["-m", "bisim", "repo", "mcp", id], {
    windowsHide: true,
    encoding: "utf8",
    input: JSON.stringify(packet) + "\n",
    timeout: 30000,
    maxBuffer: 65536,
  });
  requireMatch(mcp.status === 0);
  const reply = JSON.parse(mcp.stdout);
  requireMatch(reply.id === 1 && !reply.result.isError);
  return reply.result.structuredContent;
}
async function verify(folder) {
  const read = async (name) =>
    JSON.parse(await readFile(resolve(folder, name + ".json"), "utf8"));
  const run = await read("run");
  const ci = await read("ci");
  requireMatch(
    /^[a-f0-9]{32}$/.test(run.id) &&
      ci.id === run.id &&
      ci.digest === run.digest &&
      ci.verdict === run.verdict,
  );
  requireMatch(isDeepStrictEqual(readReport(run.id), ci));
  const proc = spawn(
    python,
    [
      "-u",
      "-c",
      String.raw`
import sys, threading
from bisim.viewer import Server
from bisim.repo_cli import WorkspaceViewer
with Server(None, repository=WorkspaceViewer(sys.argv[1])) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    print(server.link()+"repo")
    sys.stdin.readline()
    server.shutdown()
`,
      run.id,
    ],
    { windowsHide: true, stdio: ["pipe", "pipe", "ignore"] },
  );
  const finished = once(proc, "exit");
  let browser;
  try {
    const lines = createInterface({ input: proc.stdout });
    const [url] = await Promise.race([once(lines, "line"), finished]);
    requireMatch(
      typeof url === "string" && url.startsWith("http://127.0.0.1:"),
    );
    browser = await chromium.launch();
    const page = await browser.newPage();
    const origin = new URL(url).origin;
    await page.route("**/*", (route) =>
      new URL(route.request().url()).origin === origin
        ? route.continue()
        : route.abort(),
    );
    await page.goto(url);
    await page
      .getByRole("heading", {
        name: run.verdict === "pass" ? "Selected checks passed" : "Regression",
        exact: true,
      })
      .waitFor();
    await page.getByText("Private evidence", { exact: true }).click();
    const visible = JSON.parse(
      await page
        .locator("details[open] > pre")
        .filter({ hasText: run.digest })
        .first()
        .innerText(),
    );
    for (const key of [
      "id",
      "digest",
      "scope",
      "verdict",
      "coverage",
      "first_difference",
    ]) {
      requireMatch(isDeepStrictEqual(visible[key], run[key]));
    }
    const first = run.first_difference;
    if (first) {
      const values = await page
        .locator(".repo-finding .repo-columns pre")
        .allTextContents();
      requireMatch(
        isDeepStrictEqual(
          values.map((value) => JSON.parse(value)),
          [first.expected, first.observed],
        ),
      );
    }
    console.log("Viewer, CLI, MCP and CI agree", run.verdict, run.digest);
  } finally {
    proc.stdin.end("\n");
    await browser?.close();
    await finished;
  }
}

try {
  if (process.argv.length < 3) throw new Error();
  for (const folder of process.argv.slice(2)) await verify(folder);
} catch {
  console.error(
    "Check the current engine, private state, viewer build and trial receipts.",
  );
  process.exitCode = 1;
}
