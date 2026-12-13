# Contributing to JUnit Triage

Thanks for improving JUnit Triage. Check existing issues and pull requests before starting. Small changes can go straight to a focused pull request; discuss compatibility changes (identity matching, failure gates, JSON, or Action inputs) first.

## Run locally

Use Python 3.10+. Install the project and run the same core checks locally:

```bash
python -m pip install -e .
python -m pip install ruff mypy coverage
python -m ruff check .
python -m mypy --strict src
python -m coverage run --source=src/junit_triage -m unittest discover -s tests -v
python -m coverage report
```

Follow the commands and versions pinned in [CI](.github/workflows/ci.yml) when reproducing a hosted failure. Keep runtime dependencies at zero. Developer and CI tooling do not count as runtime dependencies.

## Reporting and testing a regression

1. Make the smallest synthetic pair of reports that shows the behavior. Do not share private CI logs, test names, personal data or credentials.
2. Include the JUnit producer, command, Python version, and expected versus actual category, output, or exit code. Note whether cases came from multiple shards or from retries.
3. Add a test that fails before the fix. Cover both a nearby non-regression case and the boundary that originally failed. Use fixed inputs and deterministic ordering.
4. Update the README for public behavior changes and add a changelog entry. Preserve compatibility or explain the migration for machine consumers.

Keep absent cases distinct from fixed failures. Mixed retries are evidence of multiple outcomes, not proof of flakiness. Invalid or empty XML must never silently pass, and new output paths must not copy diagnostic text into formats that previously excluded it.

## Submit a pull request

Create a feature branch, keep commits focused, and link the issue the PR resolves. Include the checks you actually ran and flag any checks you couldn't run. Changes to Action inputs, exit policies or report formats need matching documentation and regression tests.

Report suspected vulnerabilities using [SECURITY.md](SECURITY.md), not a public issue.
