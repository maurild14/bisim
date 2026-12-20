"""One live application migration through the hosted bundle, relay and paired runner.

The site, PostgreSQL relay and runner share this machine on loopback. Nothing is deployed.
Inference is real and spends the signed-in account. Never run this in ordinary CI.
Run `python tests/live_hosted.py OUTPUT SOURCE --provider codex --effort medium` from the
repository root with the runner environment from docs/engineering/autonomous.md.
Add `--rehearse` to stop before Migrate without any agent start.
"""

import argparse
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from hosted_fixture import preview
from test_auto_jobs import JobsTests

from bisim.cli import main
from bisim.repo_cli import WorkspaceViewer

SCRIPT = r"""
const { chromium } = require('playwright');
const fs = require('fs');
const o = JSON.parse(process.env.TEST_OPTIONS);
let step = 'launch';
(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ acceptDownloads: true });
    const login = async () => {
      await page.getByLabel('Account', { exact: true }).fill('demo');
      await page.getByLabel('Password', { exact: true }).fill(process.env.TEST_PASSWORD);
      await page.getByRole('button', { name: 'Sign in', exact: true }).click();
    };
    step = 'sign in';
    await page.goto(process.env.TEST_VIEW);
    await login();
    step = 'pair';
    await page.getByText('Pair a runner').click();
    await page.getByLabel('One-time device code').fill(process.env.TEST_CODE);
    await page.getByRole('button', { name: 'Confirm pairing' }).click();
    await page.getByText('Paired', { exact: true }).waitFor();
    step = 'settings';
    await page.getByText('Agent settings').click();
    const choose = async (scope, value) => {
      await scope.locator('select').nth(0).selectOption(value.provider);
      if (value.model) await scope.locator('select').nth(1).selectOption(value.model);
      if (value.effort) await scope.locator('select').nth(2).selectOption(value.effort);
    };
    await choose(page.locator('details.auto-settings > .auto-options'), o);
    if (o.author) {
      await page.getByText('Advanced · Settings by role').click();
      await page.getByLabel('Override for author').check();
      const role = page.locator('fieldset fieldset').filter({ hasText: 'Override for author' });
      await choose(role, { ...o, effort: o.author });
    }
    step = 'preview';
    await page.locator('input[name=Source]').fill(o.source);
    await page.locator('input[name=language]').fill('Python');
    await page.getByText(/Web.app profile/i).waitFor({ timeout: 90000 });
    const preview = await page.getByText(/Web.app profile/i).innerText();
    if (o.rehearse) return console.log(JSON.stringify({ preview }));
    step = 'start';
    await page.locator('button[type=submit]').filter({ hasText: 'Migrate' }).click();
    await page.waitForURL(/repo\/job\//);
    step = 'reload';
    await page.reload();
    await login();
    step = 'wait';
    const download = page.getByRole('button', { name: 'Download verified scope' });
    const ended = page.getByRole('heading', { name: /^(Blocked|Difference found|Disputed|Cancelled|Expired)$/ });
    await download.or(ended).first().waitFor({ timeout: o.minutes * 60000 });
    if (!(await download.isVisible())) throw Error('ended without a delivery');
    step = 'download';
    const [file] = await Promise.all([page.waitForEvent('download'), download.click()]);
    await file.saveAs(o.output + '/delivery.zip');
    const [report] = await Promise.all([
      page.waitForEvent('download'),
      page.getByRole('button', { name: 'Report JSON' }).click(),
    ]);
    await report.saveAs(o.output + '/report.json');
    console.log(JSON.stringify({ preview }));
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(step + ': ' + String(error.message).split('\n')[0]);
  process.exitCode = 1;
});
"""


def receipts(jobs, key):
    """Read one revision through every interface against the runner's own store."""
    with patch("bisim.auto_jobs.Jobs", lambda: jobs):
        viewer = WorkspaceViewer().automatic({"action": "status", "id": key})
        found = {"local": viewer["receipt"]}
        for name in ("status", "ci"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main(["repo", "jobs", name, key, "--json"])
            found[name] = json.loads(out.getvalue())["receipt"]
    probe = JobsTests()
    probe.jobs = jobs
    found["mcp"] = probe.read_mcp(key)["receipt"]
    return found


def run():
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    p.add_argument("source")
    p.add_argument("--provider", required=True)
    p.add_argument("--model", default="")
    p.add_argument("--effort", default="")
    p.add_argument("--author", default="", help="effort for the author role")
    p.add_argument("--minutes", type=int, default=100)
    p.add_argument("--rehearse", action="store_true")
    options = vars(p.parse_args())
    folder = options["output"].resolve()
    folder.mkdir(parents=True, exist_ok=True)
    options["output"] = str(folder)
    with preview(options["source"]) as (jobs, environment):
        proc = subprocess.run(
            ["node", "-e", SCRIPT],
            cwd=Path.cwd() / "viewer",
            capture_output=True,
            encoding="utf-8",
            check=False,
            env=dict(os.environ, TEST_OPTIONS=json.dumps(options), **environment),
        )
        print(proc.stdout, proc.stderr, flush=True)
        rows = [jobs.status(key) for key in jobs.store.recent()]
        job = next((r for r in rows if r["mode"] == "migrate"), None)
        if options["rehearse"]:
            return proc.returncode or int(job is not None)
        if not job:
            return 1
        result = {
            k: job.get(k) for k in ("id", "state", "reason", "starts", "interventions", "counts")
        }
        result["migrations"] = sum(r["mode"] == "migrate" for r in rows)
        if proc.returncode == 0:
            hosted = json.loads((folder / "report.json").read_text(encoding="utf-8"))["receipt"]
            result["digest"] = hashlib.sha256((folder / "delivery.zip").read_bytes()).hexdigest()
            result["digest_matches"] = result["digest"] == hosted["artifact_digest"]
            result["receipts_match"] = {
                k: v == hosted for k, v in receipts(jobs, job["id"]).items()
            }
        (folder / "result.json").write_text(json.dumps({**result, "job": job}), encoding="utf-8")
        print(json.dumps(result), flush=True)
        good = proc.returncode == 0 and result["digest_matches"] and result["migrations"] == 1
        return int(not (good and all(result["receipts_match"].values())))


if __name__ == "__main__":
    sys.exit(run())
