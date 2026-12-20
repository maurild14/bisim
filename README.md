# Bisim

**0.7 engineering preview** · [Start a migration or a provider-free comparison](docs/engineering/autonomous.md) and [check the release gates](docs/product/autonomous-results.md). Automatic exports currently cover a dependency-free JavaScript default export rewritten in Python or TypeScript. Use Guided mode for the existing repository and data workflows.

**Compare and Migrate** · [Generate checks from GitHub or local folders](docs/engineering/automation.md), [rehearse a database move](docs/engineering/repo-transfer.md) or [review observed results and limits](docs/product/automation-results.md).

## Examples

Two checkouts show **USD 90**. One saves **USD 100**.

Bisim runs the same purchase on two Git revisions, reads the orders from SQLite, and reports the first confirmed difference. The local CLI works without an AI account.

```text
wholesale · regression · Save · amount · expected USD 90 · stored USD 100
```

![Bisim at Save. Both checkouts show $90. The candidate stores $100.](docs/design/figures/review.png)

## Catch a data migration that balances but loses ownership

Four loans go in and four come out. The north branch now lists the south branch's borrower. Reproduce the mismatch, correct the mapping and disconnect the writer immediately after commit.

```sh
python -m bisim transfer demo
python -m bisim transfer demo --recovery gap
```

The first rehearsal verifies the correction and recovers two later writes. The second must hold. [Rehearse a transfer](docs/engineering/transfer.md) with Python 3.10+ and synthetic SQLite data, or try the disposable PostgreSQL profiles. No provider or customer database is required.

## Catch a migration that returns the wrong copy

A library migrates its return operation to SQLite. Both branches have the same copy number. The proposed rewrite updates exactly one row, but it releases the wrong branch's loan.

```sh
python -m bisim application demo
```

With Python 3.10+ and SQLite 3.37+, reproduce the failure and its correction without a model. [Delegate the operation](docs/agents/application.md) from the viewer to review a two-file change, retry a failed control and export the verified patch. Only the bundled synthetic SQL profile is supported.

## Try a migration rehearsal

What happens when a library receives the same return twice? Compare a Python implementation with a Node.js rewrite. The faulty rewrite releases two copies. An independent HTTP example shows why two matching responses can still leave a migration unverified.

From this trusted clone with Python 3.11+ and Node.js 24, run the following commands. Installation grants permission to run only the two bundled examples under your account.

```sh
python -m bisim project inspect --source .
python -m bisim project adapter install python --confirm
python -m bisim project adapter install node --confirm
python -m bisim project compare --confirm
python -m bisim project compare --case changed --confirm
python -m bisim project compare --channel http --confirm
```

Expect exit codes **0**, **1** and **2** for the three comparisons. See the [migration walkthrough](docs/engineering/rehearsal.md) for the viewer, disposable repositories, revocation and scope. Use the [repository worker](docs/engineering/repository-driver.md) for approved runs of unfamiliar projects.

## Discover a rule before rewriting

Does each request release a copy, or does each **loan** release one copy? A single successful return fits both rules. Retry and concurrent requests separate them.

```sh
python -m bisim flow explore --write-budget 18 --confirm
python -m bisim flow reduce --role librarian --step select --step review --step back --step review --step return --step retry --write-budget 32 --confirm
```

The second command reproduces a seeded bug twice. It drops the extra retry and keeps the Back step that released the wrong branch's copy. Both commands use disposable in-memory stores. [Record your own sequence](docs/engineering/discovery.md) or choose **Open project → Discover flows** in the viewer. You can also review synthetic observations from your own test harness offline.

## Catch a borrower swap

Two loans become five events. The totals still match after the borrowers trade places. Compare the business keys, relationship and event history with Python 3.10+ and SQLite 3.37+.

```sh
python -m bisim data demo --case control
python -m bisim data demo --case swap
python -m bisim data demo --case missing-cutoff
```

Expect a pass, a regression and an inconclusive result. Choose **Open project → Compare databases** to edit the mapping and inspect each partition. [Compare your own synthetic snapshots](docs/engineering/data-evidence.md) with the CLI. The [reader experiments](docs/engineering/data-readers.md) cover SQLite, PostgreSQL, MySQL and MongoDB.

## Open the viewer

From a trusted full clone, use an active Python 3.10+ virtual environment, Git, Node.js 24 and npm. Build the viewer before installing the verifier.

```sh
npm ci --prefix viewer --ignore-scripts
npm run build --prefix viewer
python -m pip install ".[agents]"
bisim view
```

Choose **View example** to inspect the saved amounts without Docker. For a live comparison, build the runtime below, then choose **Open project** and **Run comparison**. The [viewer guide](docs/design/viewer.md) covers project access, keyboard controls, and offline reports.

## Try the checkout

Use Python 3.10+, Git with full history, and a local Docker engine running Linux containers. Run these commands from a trusted clone of this repository.

```sh
docker build -t bisim-checkout:1 runtime
python -m bisim doctor
python -m bisim compare --reference 4968138 --candidate 1c9ef49 --flow wholesale
```

The last command should exit with **1**. The App Router revision drops the wholesale discount after **Back**. Its confirmation screen still matches the Pages Router reference.

Try the fix against **both** the wholesale order and the retail control. Expect exit **0**.

```sh
python -m bisim compare --reference 4968138 --candidate 9944233
```

[Run the complete pilot](docs/quickstart.md) · [Read the CLI contract](docs/engineering/cli.md) · [CI workflow](.github/workflows/ci.yml)

## Migrate one flow

Try the [Python and Flask rewrite](examples/python-store/checkout.py) of the same store. Rebuild the runtime if you have the earlier Next.js image.

```sh
python -m bisim compare --reference 4968138 --candidate 224eceb --target flask
```

In the viewer choose **Open project → Plan migration**. Select the destination and flow, review the required second checkout and approve the plan. Check the pinned candidate or give an agent one file to change. Both flows must pass before you can accept the results. [Review a migration](docs/agents/migration.md) explains how to retrieve a verified patch.

The [local shared execution example](docs/engineering/shared.md) uses separate organization keys, project limits and runner credentials. Remote execution stays disabled pending independent isolation review.

## Use Codex or Claude Code

Phase 2 adds optional project skills and eight MCP tools. Ask either client to compare checkout, explain a saved amount, or recover an interrupted session. The verifier runs in a separate project worker so closing the chat leaves the comparison running.

[Connect a client](docs/agents/connection.md) · [Explore the tools](docs/agents/mcp.md) · [Review permissions](docs/security.md#agent-access)

## Fix a migration regression

After building the viewer and runtime, sign in to Codex or Claude Code on your machine. Start the viewer with the clients you want to use. Plain `bisim view` leaves repair off.

```sh
bisim view --session codex --session claude
```

Open the project or choose a trusted local Git folder containing the pilot. Compare the old checkout with the migrated version. If the new store loses the discount or saves two orders, open **More options → Supervised repair**. Choose a file and start a session in that project. You can also copy the task into an existing project chat.

Bisim tests the proposed change in a temporary copy. It repeats the failed purchase, then checks wholesale and retail. You review the diff and decide whether to apply it to a matching working copy. The client uses its own sign-in and usage allowance. Bisim has no API-key option. Read the [walkthrough and limits](docs/agents/repair.md) before starting.

## What a pass covers

Each selected flow starts with two independent reference runs. The candidate must match the agreed review total, confirmation total, and one stored order with the right amount, currency, item, and quantity. A missing reader or ambiguous control leaves coverage incomplete. A confirmed regression remains visible even when another check cannot finish.

The current pilot covers a purpose-built checkout with Next.js and Flask implementations, synthetic orders, Chromium and SQLite. The verifier runs from source. It has no published package release or official merge authority. [Compatibility evidence](docs/product/compatibility.md) applies to the tested revisions only.

The [checkout advisory](docs/engineering/github.md) verifies reviewed store revisions on GitHub. It remains advisory while the [human clarity test and branch rollout](docs/product/acceptance.md#design-tests) are pending. See the [measured results](docs/product/measurements.md) for detection, stability, and warm checkout times.

[Product requirements](docs/README.md) · [Five implementation phases](docs/implementation.md) · [Acceptance criteria](docs/product/acceptance.md)

## Contribute

See the [contribution guide](CONTRIBUTING.md), [code of conduct](CODE_OF_CONDUCT.md), and [support options](SUPPORT.md). Use synthetic data and report security concerns [privately](SECURITY.md).

[MIT license](LICENSE)
