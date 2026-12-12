# Getting help

Start with the [checkout quickstart](docs/quickstart.md) and [requirements index](docs/README.md). For setup problems, check for full Git history, a running local Docker engine in Linux mode, and a freshly built runtime. Run `python -m bisim doctor` in your trusted clone.

For agent connections, start with the [diagnostic states](docs/agents/connection.md#troubleshooting). Share only the public version numbers, status, and a minimal synthetic reproduction. Keep full reports private.

| What you need | Where to go |
| --- | --- |
| A CLI bug, setup problem or question | Search [existing issues](https://github.com/maurild14/bisim/issues). If needed, open a [bug or question](https://github.com/maurild14/bisim/issues/new?template=problem.yml) with the public revision, command, exit code, and a short sanitized description. |
| A mistake in a requirement or example | Open a [documentation issue](https://github.com/maurild14/bisim/issues/new?template=documentation.yml) and include the requirement ID. |
| A new use case | Propose a [change](https://github.com/maurild14/bisim/issues/new?template=proposal.yml). Describe the operation, source and target stacks, and independently observable result. |
| A vulnerability or exposed secret | Use the [private reporting process](SECURITY.md). Keep details out of public issues. |

Use English and synthetic data. Omit real customer records, full logs, local paths, credentials, and private repository links.
