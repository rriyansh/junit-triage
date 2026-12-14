# Changelog

## Unreleased

- Discover sharded JUnit reports with opt-in CLI and Action glob inputs; unmatched or overlapping inputs fail the gate with an input error.

- Skip case ordering for counts-only comparisons while keeping counts, outputs, and gate decisions unchanged.

- Generate expected-test manifests directly from complete JUnit reference reports.

- Detect missing expected test identities in otherwise valid sharded reports.

- Ignore line and column shifts in Node.js ESM stack frames with local file URLs; keep raw diagnostic coordinates.

- Accept top-level Node.js JUnit test cases alongside nested suites.

- Treat disabled GoogleTest XML cases as skipped rather than falsely resolving baseline failures.

- Explain which categories blocked the gate in human-readable reports and GitHub job summaries.

- Ignore volatile goroutine IDs and frame addresses in Go panic traces so the same failure does not block CI again.

- Save an optional JSON or offline HTML report directly from the composite Action without re-running the comparison.

## 2.2.0 (source; not tagged)

- Compare diagnostics from persistent Maven Surefire/Failsafe retries without including embedded retry logs or treating a recovered retry as a failure.

- Expose blocking category IDs in CLI JSON and Action output, with separate Action counts for missing and previously failing, now-skipped tests.

- Add an opt-in CLI and Action gate for previously failing tests that were only skipped in the head reports.

- Ignore Node.js stack line and column shifts in absolute checkout paths with spaces.
- Add a ten-case JUnit XML example that verifies normalized failures, real regressions, and gate behavior in the CLI and composite action.
- Treat passing and skipped shards as an observed pass when no failures occurred, preserving both attempt counts.

## 2.1.0

- Add the optional `summary-only` composite Action input. It omits test identities from both the log and the job summary while keeping gate behavior and step outputs unchanged.

## 2.0.0

### Added

- Choose native composite Action `gate: new`, `any`, or `off` without wrapping the CLI. `fail-on-missing` also works in the Action; the legacy `fail-on-new` input remains valid when `gate` is unset.
- Verify the strict known-failure policy against the real GitHub Actions composite, and stream a generated 20,000-case report in cross-platform tests.
- Install the exact release wheel in CI and verify its package version and CLI entry point.

### Fixed

- Reject hard-linked duplicate reports supplied on the same side when the filesystem reports file identity. Independently written files with identical contents still count separately.

### Migrate from 0.2.0

- Update the source or Action pin to `v2.0.0`. This release keeps existing flags, JSON schema version 1, and exit codes 0/1/2. The Action's legacy boolean remains supported. Duplicate hard links are the stricter input check.

### Included from changes after 0.2.0

- Expose new and known failure counts and the selected gate result as GitHub Action step outputs, including when a regression fails the step.

- Accept well-formed zero-test shards alongside populated reports while rejecting entirely empty report groups and shards that declare results without case records.

## 0.2.0

### Added

- Failure-signature comparison for already failing tests with useful evidence on both sides. Normalization discounts common timestamps, memory addresses and source line changes while keeping assertion values and error types.
- Selectable CI policies: `--fail-on-new`, `--fail-on-any` and `--exit-zero`. Missing-case gating remains available with `--fail-on-missing`.
- Summary-only output, terminal color controls, GitHub step summaries, and explicit PR-comment Markdown with bounded collapsible diagnostic details. The tool does not automatically post PR comments.
- A dependency-free, Docker-free GitHub composite Action and recipes for GitHub Actions, GitLab CI, Jenkins, and CircleCI.
- Streaming-parser regressions and benchmark tooling, expanded CI, and contribution and security reporting templates.

### Compatibility notes

- Default gating still targets new failures. An already failing case can now count as new if it has a new comparable failure signature. Cases without comparable details remain known failures.
- `--exit-zero` only suppresses result gates, never invalid input or output errors.
- Raw traces are excluded from ordinary output; choosing `pr-comment` explicitly requests bounded detail. Review that output before sharing it.

## 0.1.0

- Initial source release: compare two sets of JUnit XML files in a dependency-free Python CLI.
- Distinguish new, known and resolved failures plus missing tests and mixed outcomes across repeated rows.
- Added text, Markdown and JSON reports, shard inputs, and basic GitHub Actions CI.
