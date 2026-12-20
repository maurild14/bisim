"""Opt-in browser to Docker trial with scripted role responses. No inference."""

import json
import os
import subprocess
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from test_repo import Workspace

from bisim import auto_agents
from bisim.auto_agents_workspace import projection
from bisim.auto_jobs import Jobs
from bisim.repo_cli import WorkspaceViewer
from bisim.viewer import Server
from scripts.auto_library_trial import FAULTS, PINS, URL, candidate

REVIEWED = "501b7a86f781d127999ad8c8b53c59c5090aeb950fc7a8ed676751baae4c755b"

SCRIPT = """
const { chromium } = require('playwright');
(async()=>{
const browser=await chromium.launch({headless:true});
try {
const page=await browser.newPage();
async function login(){
  if(!process.env.TEST_CODE)return;
  await page.getByLabel('Account',{exact:true}).fill('demo');
  await page.getByLabel('Password',{exact:true}).fill(process.env.TEST_PASSWORD);
  await page.getByRole('button',{name:'Sign in',exact:true}).click();
}
await page.goto(process.env.TEST_VIEW);
await login();
if(process.env.TEST_CODE){
  await page.getByText('Pair a runner').click();
  await page.getByLabel('One-time device code').fill(process.env.TEST_CODE);
  await page.getByRole('button',{name:'Confirm pairing'}).click();
  await page.getByText('Paired',{exact:true}).waitFor();
}
await page.locator('input[name=Source]').fill(process.env.TEST_PIN);
await page.locator('input[name=language]').fill("Python");
await page.locator('button[type=submit]').filter({hasText:'Migrate'}).click();
await page.waitForURL(/repo\\/job\\//);
await page.reload();
await login();
const download=page.getByRole('button',{name:'Download verified scope'});
await Promise.race([download.waitFor({timeout:210000}),page.getByRole("heading",{name:/Blocked|Difference found|Disputed|Cancelled/i}).waitFor({timeout:210000}).then(()=>{throw Error()})]);
const [file]=await Promise.all([page.waitForEvent('download'),download.click()]);
const fs=require('fs');
const digest=require('crypto').createHash('sha256').update(fs.readFileSync(await file.path())).digest('hex');
const [report]=await Promise.all([page.waitForEvent('download'),page.getByRole('button',{name:'Report JSON'}).click()]);
const {revision,receipt}=JSON.parse(fs.readFileSync(await report.path(),'utf8'));
console.log(JSON.stringify({digest,revision,receipt}));
} finally {await browser.close()}
})().catch(()=>{process.exitCode=1});
"""


@unittest.skipUnless(
    os.getenv("BISIM_AUTO_BROWSER_TRIAL") == "1",
    "requires public fetch, viewer and reviewed Docker Desktop images",
)
class Journey(Workspace):
    def test_repair_from_browser(self):
        self.exercise(False)

    @unittest.skipUnless(
        os.getenv("BISIM_TRANSFER_E2E") == "1", "needs PostgreSQL and the hosted viewer"
    )
    def test_paired_repair(self):
        self.exercise(True)

    def exercise(self, hosted):
        catalog = {
            "schema": "agent-capabilities/v1",
            "catalog_revision": "demo",
            "refreshed_at": 1,
            "providers": [
                {
                    "provider": "codex",
                    "state": "ready",
                    "billing": "Simulation",
                    "version": "fixture",
                    "connection": "fixture",
                    "reason": "",
                    "models": [
                        {
                            "id": "demo",
                            "label": "Fixture",
                            "is_default": True,
                            "default_effort": None,
                            "efforts": [],
                        }
                    ],
                }
            ],
        }
        roles = []

        def launch(role, settings, view, **opts):
            files = projection(view)
            roles.append(role)
            if role == "author":
                repairing = roles.count(role) > 1
                if repairing:
                    self.assertIn("evidence/public/result.json", files)
                candidate(
                    view / "work/project", URL if repairing else FAULTS["url"]["literal_space"]
                )
            else:
                (view / "work/findings/probes.json").write_text(
                    '[{"args":["https://review.example/path"]}]' if role == "reviewer" else "[]"
                )
            return {"role": role, "observed": {"model": None, "effort": None}}

        from bisim.auto_flow import Workflow

        original = Workflow.save

        def trace(flow, *args, **kwargs):
            print(args[0], flush=True)
            return original(flow, *args, **kwargs)

        def browser(environment):
            return subprocess.run(
                ["node", "-e", SCRIPT],
                cwd=Path.cwd() / "viewer",
                capture_output=True,
                timeout=255,
                check=False,
                env=dict(os.environ, TEST_PIN=PINS["url"], **environment),
            )

        with (
            patch.dict(os.environ, BISIM_REVIEWED_PINS=REVIEWED, BISIM_REPO_ISOLATION="desktop"),
            patch.object(Workflow, "save", trace),
            patch.object(auto_agents, "capabilities", return_value=catalog),
            patch.object(auto_agents, "launch", side_effect=launch),
        ):
            if hosted:
                from hosted_fixture import preview

                with preview(PINS["url"]) as (jobs, environment):
                    proc = browser(environment)
            else:
                jobs = Jobs()
                with Server(None, repository=WorkspaceViewer()) as web:
                    thread = threading.Thread(target=web.serve_forever, daemon=True)
                    thread.start()
                    try:
                        proc = browser({"TEST_VIEW": web.link() + "repo"})
                    finally:
                        web.shutdown()
                        thread.join()
        self.assertTrue(jobs.store.recent(), "Browser did not submit a job")
        report = jobs.status(jobs.store.recent()[0])
        print(
            json.dumps(
                {
                    k: report.get(k)
                    for k in ("state", "counts", "starts", "observations", "reason", "operation")
                }
            )
        )
        self.assertEqual(report["state"], "verified")
        self.assertEqual(roles, ["analyst", "author", "reviewer", "author", "reviewer"])
        self.assertEqual(report["interventions"], 0)
        self.assertEqual(proc.returncode, 0)
        received = json.loads(proc.stdout)
        self.assertEqual(received["digest"], report["receipt"]["artifact_digest"])
        self.assertEqual(received["receipt"], report["receipt"])
        self.assertEqual(received["revision"], report["revision"])
        if not hosted:
            from test_auto_jobs import JobsTests

            self.jobs = jobs
            mcp = JobsTests.read_mcp(self, report["id"])
            self.assertEqual(mcp["receipt"], received["receipt"])
            self.assertEqual(self.cli("jobs", "ci", report["id"])["receipt"], received["receipt"])
