# Security policy

## Supported versions

Security fixes target the latest tagged minor release. Upgrade to that release before reporting an issue unless doing so would prevent reproducing it.

## Report a vulnerability privately

Use [GitHub's private vulnerability reporting form](https://github.com/rriyansh/junit-triage/security/advisories/new) if it is available. If it isn't, use the contact method listed on the maintainer's [GitHub profile](https://github.com/rriyansh) to ask for a private channel. Do not disclose exploit details, credentials, or live CI logs in public issues. Include the version, impact, and a minimal synthetic report or steps to reproduce.

## Deploy safely

- Treat XML and paths from untrusted CI jobs as untrusted inputs. Use a read-only token and avoid providing secrets to a job that checks out or executes pull-request code.
- Only pass reports you intend to read. Never use uploaded XML or its filenames as shell source.
- The parser rejects DTDs and enforces resource limits. The tool does not fetch a remote report or make a network request at runtime.
- The PR-comment format opts into diagnostic text. Review it for secrets and personal data before posting. Test names and class names can be sensitive even in ordinary output.
- Pin GitHub Actions and source installs to a trusted tag or immutable commit. The composite action writes a job summary but does not post PR comments and does not require a write token.
