# Changelog

## Unreleased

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
