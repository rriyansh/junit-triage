# Contributing to JUnit Triage

Start with a focused issue or pull request. Explain what changed, which JUnit producer emitted the report, what the CLI printed, and the exit status you expected. Include the tool and Python versions. If reporting a CI problem, note whether the reports were sharded, filtered, or collected after retries.

## Run the checks

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
python -m compileall -q src tests
```

Use Python 3.10 or later. Keep runtime dependencies at zero unless a discussed change has a concrete reason to add one.

## Add a regression test

1. Make the smallest synthetic XML reports that reproduce the issue. Never commit private CI logs, test names, credentials, or system output.
2. Assert the exact behavior affected by the change: comparison category, rendered output, or process exit status.
3. Run the test against the old implementation to confirm it fails, then run the full suite with the fix.
4. Update the README if you change a CLI flag, an exit code, or output meant for users. Treat changes to the versioned JSON format as changes to a public interface.

No report should become a quiet pass because it could not be read or because it was empty. Keep missing tests separate from resolved failures, and keep mixed retry outcomes visible without claiming that a test is flaky.

Pull requests should be easy to review. Avoid unrelated refactors and list the checks you actually ran.
