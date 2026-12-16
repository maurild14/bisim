# Delegate a library return

Two branches both have copy 17. A first implementation returns the northern copy even when the librarian selected the southern one. The affected row count looks right. The independent reader sees the wrong branch change.

This local preview migrates a Python library operation to two parameterized SQLite statements. It includes a partial rewrite, an empty target, a dependent read and a human-reviewed patch. It runs with Python 3.10+ and SQLite 3.37+. The examples use only synthetic records.

## Reproduce the mistake

```sh
python -m bisim application demo
python -m bisim application demo --target partial --case dependency
python -m bisim application demo --case repeat --json
```

A successful demonstration reproduces a regression and a passing correction. It grants no approval. The dependency example reads from an independently seeded post-return state, isolating a broken availability query. The repeat example changes the same loan twice.

## Review the first change

Use a trusted local Git directory. If using the history-free ZIP, extract into a fresh directory and run `git init` there. No commit, remote or sign-in is needed. The kit includes the built viewer and its source. The historical checkout exercises require a separate full clone.

From a source clone, build the viewer first with Node.js 24.

```sh
npm ci --prefix viewer --ignore-scripts --no-fund --no-audit
npm run build --prefix viewer
```

1. Run `python -m bisim view`. Choose **Open project → Delegate application**. Select **Empty project** and **Local CLI**. Choose **Preview task**.
2. Read the plan and the exact author context. The contract and two services form a cycle. The planner groups them into one operation after the schema prerequisite. The independent availability flow and controls gate review. The source remains available throughout.
3. Choose **Approve task**. Try **Single branch only → Check example**. Four public checks pass. Inspect the committed counts under **Hidden branch check**. The changed files are investigation leads.
4. Review the limited feedback and choose **Approve retry**. Try **Branch-aware return**. The verifier repeats the failed example first, then runs every remaining case on the same tree. Compare the complete SQL files and both attempts.
5. Choose **Accept proposal** and **Save patch**. A rejected, incomplete or altered proposal cannot be exported. For a second trial start a **New task** with **Partial rewrite**. Try **Broken availability** before the correction.

## Edit a plan and send a bundle

```sh
python -m bisim application template --target partial --json
python -m bisim application template --json | python -m bisim application plan --json
```

Edit the template, then paste it under **Edit plan → Import a CLI plan instead**. The compiled plan shows the base, dependencies, evidence, budgets and recovery action. Only the SQLite 3 SQL profile with the retained source, fixture and reader is supported. An unknown runtime, framework or dependency blocks the plan. Review deletion authority separately. Deleting a required file leaves a gap. Dependency files, hooks, reference edits, arbitrary SQL, executable modes, links and additional paths are outside this profile.

The viewer supplies a private command. With the same verifier and state directory, replace TOKEN below with its grant. Each retry has a different token. Keep tokens out of logs, screenshots and shared terminal history.

```sh
python -m bisim application read TOKEN --json
python -m bisim application recipe --target partial --case correct --json | python -m bisim application submit TOKEN --json
```

An author can instead fill in the returned `bundle_template` and pipe one UTF-8 JSON object to submit. Include only changes relative to the original base. The SQL grammar is finite. Each file must match one statement in the contract, including its final LF. Bisim reconstructs the statement from the local allowlist. The schemas are `bisim/schemas/application-spec.json` and `bisim/schemas/application-bundle.json`. The CLI also accepts its own version 2 envelope.

## Check the actual patch

Keep the patch outside the project. In these commands it is named `bisim.patch` in the parent directory. Choose the approved target, either `blank` or `partial`. The scaffold creates a fresh directory and refuses an existing one. Its base digest must match the reviewed plan.

```sh
python -m bisim application scaffold --target blank --tree ../candidate
git -C ../candidate -c core.autocrlf=false apply --check ../bisim.patch
git -C ../candidate -c core.autocrlf=false apply ../bisim.patch
python -m bisim application check TASK_ID --tree ../candidate --json
```

Copy the last command from **Verify the integrated tree** and set its folder. Bisim verifies the exact bytes and replays all controls. Extra files, line-ending conversions or a different reader block the check. Keep the previously verified tree intact. To recover, abandon the disposable candidate and reconstruct the earlier accepted tree from its base and patch. No operation updates the source, commits, merges or routes traffic.

## Client boundaries and retention

- Local CLI and deterministic recipes work without a model. For MCP, install the agents extra from trusted source and select **MCP client**. Connect the copied `bisim application mcp TOKEN` command over standard streams. Only `read_application` and `submit_application` are exposed. The comparison and repair grants remain separate.
- For an interactive client, install the current package with `python -m pip install ".[agents]"` and run `bisim view --session codex` or `bisim view --session claude`. Select that client, review the disclosure, approve and choose to start the session. The launcher checks native sign-in, starts in an empty temporary directory and passes a synthetic task command. Approval alone starts no provider. Signing in, the terminal, permissions and any provider billing stay under operator control.
- The viewer is the reviewer. Author tools cannot accept a result. The local account, viewer session and private registry are trusted. A client with unrestricted account access can read other files or change settings. Use an isolated principal for an untrusted author. Public fixture code reveals the challenge design. Only the task disclosure withholds challenge inputs. Never use real records or secrets.
- A transaction reserves the exact receipt before verification. Replaying the same submission reuses it. A second change requires fresh approval. Reopen the viewer to recover a pending task. After 15 seconds without a result the next status read can replay from fresh disposable databases. Cancellation or revocation wins over a late result.
- The default is three attempts and 900 seconds across the repair. A larger budget needs an edited and approved plan. The preview rejects budgets that cannot fit the required files and their smallest conforming contents. Repeating a failed tree stops the task. The viewer estimates active time from foreground interaction intervals capped at 30 seconds and records totals at approval, retry and acceptance. The verifier records proposal bytes and verification duration. Model cost stays unknown.
- A native launch reserves the grant before opening a client. If status says `launch_uncertain`, check your terminal. Continue the existing task or revoke it before authorizing a fresh session. Reloading cannot start a second process.
- Private task evidence expires seven days after approval. Audit records retain fixed roles, timestamps, actions, destinations, outcomes and digests for up to thirty days. Expiry runs on registry access. Downloaded files, backups, transcripts and terminal history have separate lifetimes.

## Reproduce the local checks

```sh
python -m unittest discover -s tests -p "test_application*.py"
```

These tests exercise synthetic SQLite, signed-in launch simulations and, with the agents extra installed, MCP over real local pipes. Live provider behavior, independent client certification, arbitrary application execution and external adoption remain unqualified.
