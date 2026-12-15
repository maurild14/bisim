# Security policy

This policy applies to all contributions, documentation, automation, and project discussions. Report problems in the current source, runtime, examples, or design. The [checkout pilot](docs/quickstart.md) is experimental. No published releases are supported yet.

## Check before publishing

For the [application exercise](docs/agents/application.md), rebuild the trusted viewer and run `python -I scripts/privacy.py --application-source application.zip`. The archive includes a fixed list of source files, tests, notices and viewer assets with normalized ZIP metadata. Inspect the contents before sharing. Recognizable code and project names can still connect releases.

Run `python -I scripts/privacy.py --history` locally to check configured identities and local commit metadata, including account-linked masked emails. Set private markers as described below. A match blocks a clean result even when every working file passes. The [standalone comparison kit](docs/engineering/data-source.md) can be built with `python -I scripts/privacy.py --data-source comparison.zip`. It packages an explicit list of source files with fixed archive metadata and no Git history. Shared code and project names can still link two releases.

Run `python -I scripts/privacy.py` on the working tree and `python -I scripts/privacy.py --wheel PATH` on the built package. For local checks, supply extra private substrings through the newline-separated environment variable `BISIM_PRIVATE_MARKERS`. Keep those values out of source control and CI. The checker reports counts only. It looks for common local paths, credential patterns, personal email domains and unexpected PNG metadata. It preserves two reviewed third-party copyright notices.

Review the staged snapshot separately. Check Git author, committer, signing identity, remotes, hosted account, workflow output and prior history before any publication. The scanner cannot establish anonymity or remove past disclosures. This project pins historical commits for reproducibility. Publishing the same history or recognizable source can link releases across accounts.

## Report a vulnerability privately

Use GitHub's private reporting form under **Security → Report a vulnerability**. Include the affected revision, impact, minimal steps using synthetic data, and the expected outcome. If the form is unavailable, request a private channel without disclosing the incident publicly. See [GitHub's reporting guide](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately).

Keep sensitive details out of public issues, pull requests, comments, and screenshots. If a credential may have leaked, revoke or rotate it immediately and notify the maintainers privately. Removing a file from the latest commit can leave copies in history, artifacts, and logs. Coordinate cleanup with maintainers.

## Before sharing a change

- Use synthetic identities, orders, and test services. Keep operational evidence and authentication state outside the repository.
- Privately review `git status --short`, `git diff --cached --stat`, and `git diff --cached`. Inspect image contents and metadata, filenames, paths, links, commit messages, authors, and committers for every outgoing commit. Use a public identity and a [GitHub-provided private email address](https://docs.github.com/en/account-and-profile/reference/email-addresses-reference).
- Exclude secrets, personal records, sessions, absolute paths, private infrastructure details, original source documents, and unauthorized code. Recreate problems with fictitious data. Block publication or model access if you cannot establish what would be disclosed.
- Check scripts and CI output too. Ignore rules and [GitHub push protection](https://docs.github.com/en/code-security/concepts/secret-security/push-protection) provide additional coverage but cannot identify every private value.

Read the [pilot security limits](docs/security.md) before running tests. Use a trusted verifier, local Docker engine, and synthetic store. Keep production data, unreviewed third-party code, and shared execution outside this pilot.
