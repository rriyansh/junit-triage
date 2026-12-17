# JUnit Triage

**A green CI run can still be missing tests.** JUnit Triage compares baseline and current JUnit XML to distinguish new regressions from known failures and fixes. Give it an independent list of expected tests and it can also fail a run when an expected identity is absent from every shard, even if all reported tests passed.

Run it as a dependency-free Python CLI or GitHub Action. XML stays in your environment; no credentials or report uploads are required.

Read the [JUnit Triage case study](https://iamreyansh.online/projects/junit-triage) for a worked regression example, or find more tools on [Reyansh Dixit’s GitHub profile](https://github.com/rriyansh).

[![CI](https://github.com/rriyansh/junit-triage/actions/workflows/ci.yml/badge.svg)](https://github.com/rriyansh/junit-triage/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/rriyansh/junit-triage)](https://github.com/rriyansh/junit-triage/releases)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![MIT License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

![Actual fixture results: one new failure, one known failure, one resolved failure and one missing test.](docs/result-preview.svg)

## Quickstart & Run Commands

Python 3.10+.

None. No `.env.example` or required runtime variables.

```bash
git clone --branch main https://github.com/rriyansh/junit-triage.git && cd junit-triage
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/junit-triage --base examples/baseline.xml --head examples/current.xml --format html --output triage.html --exit-zero
```

Open `triage.html` in a browser. The checked-in XML intentionally contains a new failure: remove `--exit-zero` to use the default CI gate and expect exit 1 for this fixture. This is a CLI, not a web service.

## See a real comparison first

[Download the example report](https://raw.githubusercontent.com/rriyansh/junit-triage/main/docs/try.html)
and open it in a browser. Expand categories to see why a test was classified as
new, known, resolved, or missing. The example is generated from this repo’s
checked-in XML using the same comparison engine as the CLI and GitHub Action.

Generate an offline report for your own files using the current source checkout (the v2.1.0 tag predates HTML export):

```bash
python -m pip install .
junit-triage --base baseline.xml --head current.xml --format html --output triage.html
```

Open `triage.html` in your browser. It has no scripts, external assets, or
failure traces. It still contains test names, so review before sharing. The
CLI retains its usual gate exit codes: `1` means the selected gate found a
blocking result, even though it saved the report. Add `--summary-only` to omit
case names; use `--exit-zero` only when you explicitly want to disable the gate.

## 30-second quickstart

Requires **Python 3.10+**. Install the tagged source release in your active environment:

```bash
python -m pip install 'https://github.com/rriyansh/junit-triage/archive/refs/tags/v2.1.0.tar.gz'
junit-triage --base baseline.xml --head current.xml
```

Use reports from equivalent test commands and CI jobs on your base and head commits. For a runnable example, from a checkout of this repository:

```bash
python -m pip install .
junit-triage --base examples/baseline.xml --head examples/current.xml
```

The checked-in fixtures intentionally exit **1**: there is one new failure, one known failure, one resolved failure, one missing case, and one case with mixed outcomes. The cases exercise the same comparison used in CI; they are not production metrics.

<details>
<summary>See the baseline/current fixture breakdown</summary>

| Fixture case | Baseline | Current | Meaning |
| --- | --- | --- | --- |
| `rejects_expired_coupon` | Pass | Pass and failure | New failure; the passing retry does not hide it |
| `handles_timeout` | Failure | Failure | Known failure; no detailed signature in either fixture |
| `restores_cart` | Failure | Pass | Resolved failure |
| `exports_receipt` | Pass | Absent | Missing from the current report, not a fix |
| `validates_currency` | Absent | Pass | New passing case |

</details>

<details>
<summary>See the actual terminal output</summary>

```text
JUnit Triage
CI gate: failed
New failures: 1 | Known: 1 | Resolved: 1 | Missing: 1 | Added: 1 | Previously failing now skipped: 0
Blocking results: New failures (1)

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

[See the same run in rendered GitHub Markdown](docs/markdown-preview.md).

### Reject incomplete sharded runs

A well-formed shard can still omit tests. Pass an independently collected manifest
to require specific test identities across the union of the current XML reports:

```bash
# Create the manifest from a known-complete reference run, not the run under test.
junit-triage manifest --report complete.xml --output expected-tests.json
junit-triage --base baseline.xml --head shard-a.xml --head shard-b.xml \
  --expected-tests expected-tests.json
```

Repeat `--report` to include explicit reference shards, or let the tool discover them:
`junit-triage manifest --report-glob 'artifacts/reference/*/junit.xml' --output expected-tests.json`.
Literal paths and quoted globs can be mixed; empty matches, duplicates and recursive `**`
are rejected, just as in the comparison command. The command on current source writes a
sorted, deduplicated manifest without failure messages or traces; it records
identities, not whether the tests passed. Review the test names before sharing.

Keep the reviewed manifest as a versioned CI input. Generating it from the current
shards in the same job would make missing tests disappear from the expectation
as well. Refresh it from a separately verified complete run when test identities
are intentionally renamed or deleted.

The manifest is a nonempty JSON array of `{"source":"class","scope":["Checkout"],"name":"test_total"}`
identities. Use the report's exact identities, including parameterized names. For
a case with no named suite, use an empty scope array rather than a blank scope
component; blank components are invalid input (exit 2). Cases
absent from every head shard are reported as `expected_missing` and block the
gate even if all reported tests pass. A skipped test has a reported verdict, so
it counts as present. Additional tests are allowed; intentional deletions from
the baseline are only gated when independently requested by `--fail-on-missing`.
`--exit-zero` disables result gates but still rejects invalid manifests.
In the GitHub Action on current main, pass `expected-tests: expected-tests.json`;
the step exposes `expected-missing-tests` when a manifest is supplied.

### Compare sharded runs and save JSON

Repeat literal input flags or discover shards with quoted `--base-glob` and `--head-glob`. A pattern like `artifacts/base/*/junit.xml` matches one shard directory per `*`. Recursive `**` is not supported. Each pattern must match, and selecting a report twice is an input error. Wildcards passed to `--base` or `--head` remain literal.

```bash
junit-triage \
  --base-glob 'artifacts/base/*/junit.xml' \
  --head-glob 'artifacts/head/*/junit.xml' \
  --fail-on-missing --format json --output triage.json
```

JSON keeps `schema_version: 1` and adds normalized fingerprint IDs and their comparability status, without raw diagnostics. The CLI's `gate_reasons` array contains only the categories that blocked the run (or is empty when the gate passed or was disabled). `--summary-only` omits the `cases` array. A completed comparison still writes the report when it exits `1`. Preserve the output on job failure if your CI consumes it. A test identity is `classname` plus the original `name`, including any parameterized suffix, or the named suite path plus `name` when there is no class. Compare each platform separately when it emits the same test identities.

For [Maven Surefire/Failsafe retries](https://maven.apache.org/surefire/maven-surefire-plugin/examples/rerun-failing-tests.html), diagnostics from `rerunFailure` and `rerunError` on persistently failing test cases also contribute to signature comparison. Nested retry stdout/stderr is ignored, and these diagnostic elements don’t add separate case observations. A successful retry reported as a `flakyFailure` or `flakyError` stays a pass.

[GoogleTest](https://github.com/google/googletest/blob/main/docs/advanced.md#generating-an-xml-report) cases with `status="notrun"` count as skipped even without a `<skipped/>` element. If a previously failing case is now disabled, the report lists it as not run, not resolved; `--fail-on-not-run` can block CI on that result.

Node.js ESM stack frames with local `file:///` URLs retain the filename and function in failure fingerprints, but ignore line and column shifts. Raw diagnostics keep the original coordinates. Reports from the [Node.js JUnit reporter](https://nodejs.org/api/test.html#test-reporters) can mix top-level tests and named suites. Generate the XML with `node --test --test-reporter=junit --test-reporter-destination=report.xml`, then pass the baseline and candidate reports to the comparison above.

## Why use a CI test failure triage CLI?

| | JUnit Triage | Manual CI log digging | Hosted test dashboards |
| --- | --- | --- | --- |
| Input | Two sets of JUnit XML files | Logs you review manually | Depends on the service; often an integration or uploader |
| Output | Deterministic new, known, resolved and missing results | Whatever you capture during diagnosis | Often includes history, charts and team workflows |
| Setup | Install locally, or use the composite Action | None | Typically needs an account and setup |
| Best fit | Review what changed in a PR or pipeline | Investigate the full context of an individual failure | Track trends across teams and many runs |

If you are looking for a **flaky test comparison tool**, this handles one part of the job: it flags cases that both passed and failed in the supplied records. Two reports are not enough to establish flakiness, and the tool doesn't rerun anything.

### How failure signatures work

For a case that failed in both reports, JUnit Triage compares normalized evidence when both sides contain useful details. A new signature can make an already failing test a **new failure**. The fingerprint ignores timestamps, memory addresses and recognized source line-number changes while keeping distinctions such as exception types and assertion values. If either report lacks comparable details, a case failing in both stays known rather than being called new by guesswork.

Try the checked-in signature pair. The changed timestamp, address and line number stay known; the changed assertion value is flagged as new.

```bash
junit-triage --base examples/signatures-base.xml --head examples/signatures-head.xml
```

## Detect new test failures in GitHub Actions

Add this step **after** you have produced or downloaded base and head JUnit files. For pull requests from forks, keep the workflow token read-only and do not give untrusted code access to secrets.

```yaml
- name: Compare JUnit XML reports
  if: ${{ always() }}
  id: triage
  uses: rriyansh/junit-triage@v2.1.0
  with:
    base: |
      artifacts/base-unit.xml
      artifacts/base-integration.xml
    head: |
      artifacts/head-unit.xml
      artifacts/head-integration.xml
    gate: new
    post-summary: 'true'
    summary-only: 'false'
```

| Action input | Required | Default | Meaning |
| --- | --- | --- | --- |
| `base` | Without `base-glob` | None | Baseline local path, or one literal path per line |
| `head` | Without `head-glob` | None | Current local path, or one literal path per line |
| `base-glob` | Without `base` | None | One baseline glob per line, e.g. `artifacts/base/*/junit.xml` (current source) |
| `head-glob` | Without `head` | None | One current glob per line, e.g. `artifacts/head/*/junit.xml` (current source) |
| `gate` | No | Unset | Choose `new` for new failures, `any` for any current failure, or `off` for report-only. An explicit policy overrides `fail-on-new`. |
| `fail-on-new` | No | `true` | Legacy switch used only when `gate` is unset. `false` does not suppress invalid inputs. |
| `fail-on-not-run` | No | `false` | Additionally fail when a previously failing case has only skipped observations in the head reports, unless the result gate is off. |
| `fail-on-missing` | No | `false` | Additionally fail if a baseline test is missing, unless the result gate is off. |
| `format` | No | `text` | The primary report format: `text`, `markdown`, `json`, or `html`. Does not change the GitHub job summary. |
| `output` | No | Unset | Atomically save the primary report to a file instead of standard output. The directory must already exist. |
| `post-summary` | No | `true` | Append trace-free Markdown to the job summary; does not post a PR comment. |
| `summary-only` | No | `false` | Show counts without test identities in the primary report and job summary. Gate and outputs are unchanged. |

The Docker-free Action uses a pinned Python setup action and runs the checked-out source without installing dependencies. Literal path inputs and dedicated glob inputs are never interpreted as shell commands. The glob inputs are available in this source revision, not at `v2.1.0`.

The Action exposes `new-failures`, `known-failures`, `missing-tests`, `not-run-tests`, `gate-failed`, and `gate-reasons` in later workflow steps (for example `${{ steps.triage.outputs['missing-tests'] }}`). `gate-reasons` is an empty string unless a policy blocked; otherwise it lists the applicable category IDs in this order: `new_failure`, `known_failure`, `missing`, `not_run`. Report names and diagnostics are never written to step outputs. Counts are set on valid comparisons even when the gate blocks; use `if: always()` for follow-up steps that must run after a failed gate. Invalid inputs fail without publishing result outputs.

### Was main already red? (advisory)

Use this mode when you want a job summary, not a CI gate. Provide one local
XML file per side and label the test environments. Use the same label only
when OS, language runtime, test selection and configuration are comparable.
Include relevant runtime and dependency versions in the label; a matching
string records your assertion and does not verify CI provenance.

```yaml
- name: Check whether main was already red
  uses: rriyansh/junit-triage@<reviewed-commit-sha>
  with:
    mode: advisory
    base: artifacts/base-junit.xml
    head: artifacts/head-junit.xml
    base-context: ubuntu-24.04-python-3.12-unit-default
    head-context: ubuntu-24.04-python-3.12-unit-default
```

Replace the placeholder with a reviewed commit that includes advisory mode.
Use `uses: ./` when testing from a checkout of this repository. If either
label is blank or the labels differ, do not assume the failures are
comparable. A missing or unobserved test is not proof it passed on main.
Advisory writes trace-free Markdown to the current Actions job summary,
not a PR comment or artifact. It never posts raw diagnostics, needs no API
token or upload, and does not provide a merge recommendation. It leaves the
regular Action's gate outputs unset. Invalid options or unreadable input
still fail the step; an ordinary New, Existing, or Unknown result does not.
See [how to interpret the advisory](docs/interpret-ci-advisory.md) before
using the summary in review.

Use a single literal path per side, and leave the gate, shard and custom
output options unset in advisory mode. The default `mode: gate` is unchanged.
To save a machine-readable advisory report locally instead, use the CLI:

```sh
junit-triage compare artifacts/base-junit.xml artifacts/head-junit.xml \
  --base-context ubuntu-24.04-python-3.12-unit-default \
  --head-context ubuntu-24.04-python-3.12-unit-default --format json
```

### Keep a report artifact when the gate fails

On current source, add `format: json` and `output: triage.json` under the triage step's
`with:` inputs. Use `format: html` and `output: triage.html` for a report that can be
opened offline. The Action writes the file before returning a gate failure; run
your artifact step with `if: ${{ always() }}` and pass it the same path. Keep
`post-summary: 'true'` if you also want the short Markdown summary in GitHub.
A full report can contain test names; use `summary-only: 'true'` for counts only.

### Upgrade from v0.2.0

Change the Action or package pin to `v2.1.0`. Existing CLI flags, Action inputs, JSON schema version, and exit codes are unchanged. You can leave `fail-on-new` in place or replace it with `gate: new` or `gate: 'off'`. Intentional behavior change: two hard links to the same report on one side now raise an input error instead of inflating the attempt count. Distinct files with identical content still count separately.

### Save GitHub PR comment Markdown

```bash
junit-triage --base baseline.xml --head current.xml \
  --format pr-comment --output triage-comment.md --exit-zero
```

This **writes a file only**. Review it before sharing. PR-comment mode deliberately opts into bounded, collapsible failure details, which can contain sensitive content from your reports. Use ordinary `markdown` or `--summary-only` when you need an output without stack trace text. Normal Markdown can be appended directly with `--step-summary` inside GitHub Actions.

## Other CI recipes

Every recipe assumes the generating/downloading steps have made matching base and head files available in the same workspace. Replace the paths if your producer names them differently.

### GitLab CI

```yaml
junit-triage:
  image: python:3.12-slim
  script:
    - python -m pip install 'https://github.com/rriyansh/junit-triage/archive/refs/tags/v2.1.0.tar.gz'
    - junit-triage --base artifacts/base.xml --head artifacts/head.xml --format markdown --output triage.md
  artifacts:
    when: always
    paths:
      - triage.md
    reports:
      junit: artifacts/head.xml
```

Add a `needs` dependency on the producer with artifact downloads enabled if those reports are generated in a separate job. See [GitLab unit test reports](https://docs.gitlab.com/ci/testing/unit_test_reports/).

### Jenkins Pipeline

On a shell agent with Python installed, add this stage after retrieving the two XML files:

```groovy
stage('JUnit comparison') {
  steps {
    sh '''
      python3 -m venv .triage-venv
      .triage-venv/bin/python -m pip install 'https://github.com/rriyansh/junit-triage/archive/refs/tags/v2.1.0.tar.gz'
      .triage-venv/bin/junit-triage --base artifacts/base.xml --head artifacts/head.xml --format markdown --output triage.md
    '''
  }
  post {
    always {
      archiveArtifacts artifacts: 'triage.md', allowEmptyArchive: true
    }
  }
}
```

If you also publish raw JUnit with Jenkins' [`junit` step](https://www.jenkins.io/doc/pipeline/steps/junit/), decide separately whether all failures should affect Jenkins' build status.

### CircleCI

For a Docker executor with Python 3.10+, add these steps after the producing steps or after `attach_workspace` has restored the reports:

```yaml
- run:
    name: Compare JUnit test results
    shell: /bin/bash -eo pipefail
    command: |
      python -m pip install 'https://github.com/rriyansh/junit-triage/archive/refs/tags/v2.1.0.tar.gz'
      junit-triage --base artifacts/base.xml --head artifacts/current/head.xml --format markdown --output triage.md
- store_artifacts:
    path: triage.md
- store_test_results:
    path: artifacts/current
```

Keep only the current run's native XML under `artifacts/current` for CircleCI's test UI. See [CircleCI test report setup](https://circleci.com/docs/reference/junit-xml-by-test-runner/).

## CLI reference

| Flag | Behavior |
| --- | --- |
| `--base PATH`, `--head PATH` | Repeat for literal report paths. Each side needs at least one path or glob. |
| `--base-glob PATTERN`, `--head-glob PATTERN` | Repeat for shard patterns. Quote each nonrecursive pattern so the CLI can expand it. Zero matching files are an input error; matching directories are ignored. |
| `--expected-tests MANIFEST` | Require each identity from a known-complete reference manifest to appear in the head. See `junit-triage manifest --help` to generate it. `--exit-zero` disables this gate, not manifest validation. |
| `--fail-on-new` | Default: gate on new failures. |
| `--fail-on-any` | Gate on any current failure, including known failures. |
| `--exit-zero` | Suppress result gates, including missing cases. Input and output errors still exit `2`. |
| `--fail-on-not-run` | Also gate when a previously failing case has only skipped observations in the head reports, unless `--exit-zero` is used. A recorded pass on any shard is still a pass. |
| `--fail-on-missing` | Also gate when a baseline case is absent from the current reports, unless `--exit-zero` is used. |
| `--format text\|markdown\|json\|pr-comment\|html` | Select output. Default: `text`. PR-comment mode is the only format that includes stack trace text. |
| `--summary-only` | Include counts and result status without per-test rows, including in JSON. |
| `--color`, `--no-color` | Override automatic terminal coloring for text output. Automatic coloring respects `NO_COLOR`. |
| `--step-summary` | Append trace-free Markdown to `$GITHUB_STEP_SUMMARY`. Missing or unwritable summary paths are input/output errors. |
| `--output PATH` | Write to a file instead of stdout. |
| `--version`, `--help` | Print package version or usage. |

The three gate switches are mutually exclusive, as are the two color switches.

## Reading a CI result

When a gate fails, the report and GitHub job summary list the blocking categories and counts in `Blocking results`. Categories that did not block this run still appear in the overall counts.

| You see | What to do next |
| --- | --- |
| Exit `0` | The comparison completed without a gated result, or gating was disabled. Known failures may still be present. |
| Exit `1` | The comparison ran and a gate failed. Open the saved output to distinguish new failures, missing cases, or another policy threshold. |
| Exit `2` | Check the CLI error, report paths, XML, and output destination before retrying. |

Keep reports from the same test selection, shard set, and environment. A missing case usually means the test did not appear in the head report, not that it passed. If you use the count-only action output in public CI, keep the original XML in your normal access-controlled artifact storage for diagnosis.

## Architecture

```mermaid
flowchart LR
  B[Baseline XML shards] --> P[Bounded streaming parser]
  H[Current XML shards] --> P
  P --> I[Stable case identities and signatures]
  I --> D[Compare and classify]
  D --> O[Text, Markdown, JSON or PR draft]
  D --> G[Decide CI gate]
  O --> S[Optional GitHub job summary]
```

The parser streams local reports without loading an XML tree, rejects DTDs, and enforces limits on file size, nesting and observations. Unique cases and bounded failure observations are kept in memory for matching, so memory is not constant as test count grows. Reports and logs are not sent to a service. Ordinary outputs exclude raw failure details; test names in any format can still be sensitive.

Reproduce a large two-report benchmark from a checkout. The script generates the fixture data locally:

```bash
PYTHONPATH=src python scripts/benchmark.py --cases 200000 --repeats 3
```

On one Linux x86-64 machine with Python 3.12.16, comparing two synthetic 200,000-case reports (22.3 MB total) took a **4.102 s median** over three untraced runs. A separate `tracemalloc` run recorded **221.82 MiB** of peak Python allocations, not total process RSS. This is a reproducible workload, not a throughput promise for arbitrary reports.

### Distinguish an absent test from a skipped test

A baseline case with no matching identity in any head shard is **missing**. If a
previously failing case is present but all of its head observations are skipped,
it is **not run**, not fixed. One passing observation is different from either
case: check whether the report also contains failure observations before drawing
a conclusion about inconsistent reruns.

In CI, use `--fail-on-missing` when the baseline and head are meant to execute the
same test selection. Add `--fail-on-not-run` when a previously failing case
must not disappear behind skips. Use an independently generated
`--expected-tests` manifest when the head is required to include specific tests,
even if the chosen baseline did not record them. Diagnose identity mismatches
by comparing the names and class names as emitted by the two XML reporters.

## Troubleshooting

- **The example exits 1.** That's intentional. Try comparing the same baseline file against itself to see an exit of `0`.
- **A case shows up as missing, not fixed.** Check the test selectors, shard lists, and runner platform. A case must actually pass to resolve a failure.
- **A fixture is valid XML but rejected.** Check that it has a `testsuite` or `testsuites` root, named test cases, and no DTD. A blank file, a truncated upload, a shard that declares results but has no test cases, and a side made up entirely of empty reports are errors. Well-formed zero-test shards are accepted alongside populated reports on the same side.
- **A failure isn't detected as a new signature.** Check that both XML reporters emitted comparable failure text. A count alone cannot describe what changed.
- **A GitHub summary didn't appear.** Run inside GitHub Actions or set `GITHUB_STEP_SUMMARY` to a writable path for local testing. The flag only writes the summary; it does not post a PR comment.
- **There are more files than the parser accepts.** Compare meaningful groups separately rather than concatenating unrelated suites. The parser accepts up to 64 files, 128 MiB and 250,000 test observations per side, with a 32 MiB cap per file.

Start development with [CONTRIBUTING.md](CONTRIBUTING.md), review release changes in [CHANGELOG.md](CHANGELOG.md), and report vulnerabilities using [SECURITY.md](SECURITY.md).

### Background

[Developers discussing CI reruns on Hacker News](https://news.ycombinator.com/item?id=47352331) illustrate the diagnosis problem. [Test Summary](https://github.com/test-summary/action) presents results from a workflow, and [FlakeTriage](https://github.com/AleksandrJelohhin/flaketriage) uses history. JUnit Triage is for the narrower case where you already have two reports and need a direct, repeatable comparison.

[MIT License](LICENSE)
