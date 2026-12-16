# Guided repository review

Use [installation and quickstarts](repositories.md) to open the local viewer with `bisim repo view`. Keep the tab URL, downloaded plans, test values and author handoff private. Only use synthetic inputs in a worker you have reviewed. The [isolation guide](repository-driver.md) explains how to prepare the driver and offline images.

On a fresh workspace, try [Generate checks](automation.md) to populate both the profile and the scope. For combined verification, rehearse the [database transfer](repo-transfer.md) first. The manual steps below let you review or extend coverage when the inferred contract is incomplete.

## Compare commands

1. Select **Compare**. Choose source and target folders or supply pinned GitHub URLs and confirm public access. Inspect both inventories and any omitted files. Select **Discover behavior**.
2. Open **Edit profile**. Enter the reviewed driver SHA-256 and both local image IDs. Enter one argument per line in each invocation, beginning with the executable. For example, use `python3` on the first line and `main.py` on the second. Keep case-specific arguments for the scope. Use **Build and server commands** for an offline build, startup or readiness check. Review the lock hashes and imported settings before selecting **Import profile**.
3. In **Edit scope**, choose a source suggestion or give the operation a lowercase ID. Choose **Command line**, then **Add operation**. Expand the control, counterexample and held-out challenge. Use different inputs for each. Enter the exact stdout, stderr and exit code. A final newline matters. Arguments are one per line. For a different target syntax clear **Use the same input on both sides** and edit the target fields.
4. Add more examples or operations as needed. Select prerequisites as well as the checks that require them. Choose **Import plan**, then **Check worker**. Review any failures before starting a job.
5. Select **Capture source**. Two fresh executions must agree with the reviewed expectations. When they agree with each other but disagree with a simple text or integer expectation, the initial draft may offer **Review observed expectations**. Inspect the proposed values. Import the changed scope and capture it again only if the behavior is correct. Missing observations, unstable responses, prior runs and active repair workflows preclude that suggestion.
6. Approve the resulting digest and review the execution settings. Run the approved scope. Inspect the first difference, selected checks and gaps. A scoped pass can leave project behavior unverified. Replay a failed case to reproduce it in fresh environments.

## Exercise a service

For HTTP or browser actions, configure a startup command and readiness path on each side. Use `{port}` in the server arguments. Paths are relative to the private service origin. Include repeated query parameters directly in the path.

**HTTP GET** checks response status and a text field. Set the response pointer to `/body` for a text response or `/body/name` for a string field. Use the JSON editor for other methods, types, headers and complex projections.

**Browser sequence** lets you enter click, fill, back and read actions using accessible roles and names. Include a read action. Bisim checks the initial navigation status and the first read result. Use **Add browser action** to extend the sequence. The worker repeats the actions during capture and verification. In contrast, the separate **Record sequence** form adds a passive discovery hint without executing anything. A successful UI check cannot establish a durable write. For those operations add independent readers and before and commit rules through the JSON editor.

## Migrate a project

Choose **Migrate**, the destination language and the runtime and data assumptions. Start with an empty destination or choose a partial rewrite. For a combined application and data rehearsal use **Move application and data**, then **Rehearse transfer**. Preview and confirm the [offline transfer](repo-transfer.md) before application approval. A successful PostgreSQL rehearsal and independent application observations are required for the combined check. A data-only workspace leaves the application unverified.

Discovery can suggest task files for recognized components. The closest component root and file evidence determine which task owns a hint. Suggestions carry no authorization. For custom operations or unsupported layouts use **Add author task**. Review the following before capture.

- Choose exact writable files. Each path belongs to one task. A proposal must include every allowed file. Review existing file contents and include both old and new bytes in the budget. The editor preserves explicit deletes from imported plans. Use manual exchange for deletions.
- Assign each selected operation to a task. Operation prerequisites imply task dependencies. You can add more edges under **Requires**. The planner combines mutually dependent tasks so the author can complete them together. Inspect the combined context, file list, dependencies and budget before approval. A combined task is capped at 512 KiB. Excessive file counts or instructions require a smaller unit.
- Write a synthetic specification. **Append public CLI examples** copies the arguments, stdin and expected response fields of public single-step CLI cases into the instructions. It omits held-out challenges. Review the text and refresh examples manually if checks change. Keep repository content, sensitive values and reserved examples out of the instructions.
- Choose manual CLI, MCP, Codex or Claude Code. A native client requires explicit disclosure consent and a positive start budget. Review the provider, model when available, file scope, instructions, operation IDs, attempt limits, time and possible usage costs in the approval dialog. Start limits do not set a monetary cap.

After capture, approve and run the plan. Review the proposed changes and all failed or omitted checks. Accept a passing result only for the tested scope. Export into a new folder and verify the exact export.

## Troubleshooting

| Observation | Action |
| --- | --- |
| Worker unavailable | Check the driver release, image IDs and requested capabilities before configuring a new profile. |
| No matching operation | Create a custom operation and retain unsupported surfaces in the coverage report. |
| Source expectations differ | Check input syntax, whitespace, initial state and readiness. Use the diagnostic details to compare both reference readings. |
| Protected file or conflicting paths | Remove protected files, duplicate names, overlapping paths or missing deletion preimages. |
| Unreachable task | Check that every task has selected checks, writable files and enough bytes for the original and proposed changes. |
| Disconnected during work | Reopen the same workspace and inspect its receipt. Cancel or reconcile uncertain work before authorizing a retry. |

The [browser controls](../../viewer/tests/repo.spec.mjs) exercise these workflows using synthetic worker observations. [Planner checks](../../tests/test_repo_planning.py) cover nested components, file conflicts, prerequisite order and cyclic dependencies. See [qualification evidence](../product/repository-results.md) before relying on a profile.
