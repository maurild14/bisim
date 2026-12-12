# Bisim

Two checkouts show **USD 90**. One saves **USD 100**.

Bisim runs the same purchase on two Git revisions, reads the orders from SQLite, and reports the first confirmed difference. The local CLI works without an AI account.

```text
wholesale · regression · Save · amount · expected USD 90 · stored USD 100
```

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

[Run the complete pilot](docs/quickstart.md) · [Read the CLI contract](docs/engineering/cli.md) · [View CI runs](https://github.com/maurild14/bisim/actions/workflows/ci.yml)

## Use Codex or Claude Code

Phase 2 adds optional project skills and eight MCP tools. Ask either client to compare checkout, explain a saved amount, or recover an interrupted session. The verifier runs in a separate project worker so closing the chat leaves the comparison running.

[Connect a client](docs/agents/connection.md) · [Explore the tools](docs/agents/mcp.md) · [Review permissions](docs/security.md#agent-access)

## What a pass covers

Each selected flow starts with two independent reference runs. The candidate must match the agreed review total, confirmation total, and one stored order with the right amount, currency, item, and quantity. A missing reader or ambiguous control leaves coverage incomplete. A confirmed regression remains visible even when another check cannot finish.

The current pilot supports a purpose-built Next.js store with synthetic orders, Chromium, and SQLite. The verifier runs from source. It has no published package release or official merge authority. Other stores, languages, and browsers need [separate evidence](docs/product/compatibility.md).

![Viewer design mockup. Both screens show $90. The candidate saves $100 at the Save step.](docs/design/figures/comparison.png)

The visual report above is a [Phase 3 design](docs/design/viewer.md). Today, inspect the recorded evidence in the terminal or export it as JSON.

[Product requirements](docs/README.md) · [Five implementation phases](docs/implementation.md) · [Acceptance criteria](docs/product/acceptance.md)

## Contribute

See the [contribution guide](CONTRIBUTING.md), [code of conduct](CODE_OF_CONDUCT.md), and [support options](SUPPORT.md). Use synthetic data and report security concerns [privately](SECURITY.md).

[MIT license](LICENSE)
