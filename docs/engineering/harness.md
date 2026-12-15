# Trusted migration fixtures

The [phase 1 harnesses](../../bisim/harness.py) exercise a synthetic library. Each invocation creates a fresh environment for one side and returns only the number of available copies at the north branch. The file and image fixtures include a second branch to catch counts that ignore the branch.

| Channel | Operation | Isolation and scope |
| --- | --- | --- |
| `file` | Count available copies from individual CSV records or a JSON summary. Read the resulting artifact. | A new temporary directory and fixed filenames on every pass. |
| `image` | Run the packaged JavaScript calculation in the [pilot image](../quickstart.md#start-from-a-trusted-clone). | A disposable container pinned by local image ID with no host mounts or external network. |
| `browser` | Read the labeled availability output in Chromium. | A fresh container, loopback server and browser context. Only the exact expected main-frame GET can proceed. Redirects, subrequests, page scripts, service workers and downloads are disabled. |
| `http` | Read availability or explicitly authorize one synthetic return. | Each pass binds a fresh IPv4 loopback port and tenant. The client connects directly to that socket and never follows a redirect. |

HTTP and browser check the release before and after replay, including on the observation response itself. A changed pin discards the result. Neither channel has an independent durable reader. Even identical responses leave persistence **unverified**.

## Exercise one return

Preview the operation, then explicitly authorize one in-memory loan return on each of the two fresh references and the candidate. The pin includes the operation mode. Using a read-only pin for a return fails before starting a server.

```sh
bisim project compare --channel http --allow-write
bisim project compare --channel http --allow-write --confirm
```

The second command should exit with code 2. All three responses report one available copy, but no independent reader has checked the stored return. Omit `--allow-write` for the read-only diagnostic. Run `bisim project compare --channel file --confirm` for a passing calculation with no required persistence check.

The server starts with a fresh loan and issues one reset receipt for its tenant. The driver must present the receipt with the matching release and tenant on the return. A successful write consumes the receipt. A failed response ends the attempt without retrying. Receipts and URLs remain private.

## Check the boundary

Run `python -m unittest discover -s tests -p test_harness.py -v`. Set `BISIM_E2E=1` with the local pilot image built to include real image and Chromium runs. The [tests](../../tests/test_harness.py) cover stale releases, redirect refusal, cleanup, read-only plans, cross-tenant writes and receipt replay.

The [pilot trust assumptions](../security.md#phase-1-boundary) apply. The image and browser rely on a trusted local Docker engine and operator-built image. The browser shares its container with a fixed synthetic page. These examples accept no repository code, commands, image references, remote URLs or user files. Inspecting a descriptor cannot grant execution. Unfamiliar workloads remain blocked pending independent isolation review.
