# JUnit Triage

**See what actually broke between two CI runs.** Compare baseline and current JUnit XML in one command to separate new failures from known failures and fixes. Run it locally or in CI without an account, an API key, or a history service.

[![CI](https://github.com/rriyansh/junit-triage/actions/workflows/ci.yml/badge.svg)](https://github.com/rriyansh/junit-triage/actions/workflows/ci.yml)
[![Version 0.1.0](https://img.shields.io/badge/version-0.1.0-067a4b)](pyproject.toml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![MIT License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

## Why this exists

A red CI job tells you that something failed. It doesn't tell you whether your change introduced the failure, carried it forward, or fixed a different test. Instead of searching two sets of logs, compare the test reports directly and gate on new failures.

- **Compare two runs:** See new failures, failures present in both runs, and failures resolved in the current run.
- **Check coverage gaps:** A test missing from the current report is not counted as fixed. Set `--fail-on-missing` when both runs should cover the same tests.
- **See mixed outcomes:** Repeated records with both a pass and a failure or error are shown as mixed. That is an observation, not a diagnosis of flakiness; a passing retry doesn't hide a new failure.
- **Use existing reports:** Pass multiple XML files per run for sharded CI. Get readable text, Markdown for a step summary, or versioned JSON for automation.
- **Fail on bad input:** Malformed, truncated, or empty reports exit with an input error instead of making a broken comparison look green.

## Quickstart

Requires Python **3.10 or later**. From a checkout of this repository, run:

```bash
python -m pip install .
junit-triage --base examples/baseline.xml --head examples/current.xml
```

<details>
<summary>See the example output</summary>

```text
JUnit Triage
CI gate: failed
New failures: 1 | Known: 1 | Resolved: 1 | Missing: 1 | Added: 1 | Previously failing now skipped: 0

New failures (1)
- demo.checkout / rejects_expired_coupon (pass → failure)

Known failures (1)
- demo.checkout / handles_timeout (failure → failure)

Resolved failures (1)
- demo.checkout / restores_cart (failure → pass)

Missing cases (1)
- demo.checkout / exports_receipt (pass → absent)

New non-failing cases (1)
- demo.checkout / validates_currency (absent → pass)

Mixed current outcomes (1)
These cases passed and failed across observed rows; this is not proof of flakiness.
- demo.checkout / rejects_expired_coupon
```

</details>

The example contains an intentional new failure, so exit status `1` is expected. For a real run, replace the example paths with reports from matching test commands on your base and head commits.

Install directly from GitHub without cloning when you already have your reports:

```bash
python -m pip install 'git+https://github.com/rriyansh/junit-triage.git'
```

### Compare sharded CI runs

Repeat the flags once per file. Use comparable jobs, filters, and platforms on both sides; different matrices can naturally produce missing or new tests.

```bash
junit-triage \
  --base artifacts/base/unit.xml --base artifacts/base/integration.xml \
  --head artifacts/head/unit.xml --head artifacts/head/integration.xml \
  --fail-on-missing
```

### Save JSON for automation

```bash
junit-triage --base baseline.xml --head current.xml \
  --format json --output triage.json
```

JSON uses schema version `1`. A completed comparison can still return `1`, so preserve the output file when a regression blocks CI.

### Write a GitHub Actions job summary

After producing or downloading your base and head reports, add this step. It appends the Markdown and propagates the tool's exit status.

```yaml
- name: Compare JUnit reports
  if: ${{ always() }}
  shell: bash
  run: |
    python -m pip install "git+https://github.com/rriyansh/junit-triage.git"
    junit-triage --base artifacts/base.xml --head artifacts/head.xml --format markdown >> "$GITHUB_STEP_SUMMARY"
```

When comparing code from an untrusted fork, keep reports and comparisons in a least-privilege workflow, without access to secrets or write tokens.

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Comparison completed without a gated change. |
| `1` | The current run introduced a failure, or a test is missing and `--fail-on-missing` was set. |
| `2` | Invalid arguments, unavailable inputs, or unreadable, malformed, truncated, or empty reports. |

## Architecture

```mermaid
flowchart LR
    B[Baseline JUnit XML] --> P[Parse and validate]
    H[Current JUnit XML] --> P
    P --> I[Group test records]
    I --> D[Compare baseline and current]
    D --> R[Render text, Markdown or JSON]
    D --> E[Compute exit status]
```

| Module | Responsibility |
| --- | --- |
| `model.py` | Test identities, outcomes, comparison results |
| `parser.py` | Read JUnit XML and preserve repeated records |
| `compare.py` | Classify changes and identify gating outcomes |
| `render.py` | Render text, Markdown, and versioned JSON |
| `cli.py` | Parse options, route output, and report exit status |

JUnit XML producers differ. JUnit Triage compares the test identities present in the supplied files; it doesn't infer renamed tests, retrieve missing artifacts, or determine why a test failed. Use it alongside the original CI logs.

### Identity and input limits

A test is identified by `classname` plus `name`, or by its named suite path plus `name` when no class is present. Compare equivalent CI jobs separately if they emit the same identities across platforms. Repeated rows retain their outcomes; producer-specific nested retry tags are not interpreted as separate attempts. Missing cases are listed, but the tool cannot infer whether an entire shard was omitted or a run completed when that is not evident from the reports.

Inputs are local files, limited to 64 reports, 128 MiB and 250,000 test observations per side, with a 32 MiB cap per file. DTDs are rejected. Test output, stack traces and failure messages are not copied into summaries, but test names themselves may still contain sensitive data.

## Development

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for fixture and regression-test guidance.

## Background

[Hacker News discussion on CI reruns](https://news.ycombinator.com/item?id=47352331) illustrates the diagnosis problem. [Test Summary](https://github.com/test-summary/action) presents results from a run; [FlakeTriage](https://github.com/AleksandrJelohhin/flaketriage) uses test history. JUnit Triage is for the narrower case where you already have two JUnit reports and need a direct, repeatable comparison.

[MIT](LICENSE)
