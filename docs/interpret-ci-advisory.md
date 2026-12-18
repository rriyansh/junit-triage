# Read the CI failure advisory

The advisory answers a narrow question: what did the same test do in a
comparable baseline run? It compares XML already on the runner. It does not
download logs, change branch protection, or decide whether to merge.

| Result | What you can conclude | What to check next |
| --- | --- | --- |
| **New failure** | The matching test passed in the baseline and failed in the candidate. | Inspect the candidate failure. Rerun if it might be intermittent; a comparison does not prove the PR caused the failure. |
| **Already failing** | The test failed in both reports and the available normalized failure evidence matched. | Check whether the baseline failure is already tracked. This is not a waiver of CI rules. |
| **Unknown** | The tool could not establish a comparable observation. | Obtain a suitable baseline or investigate missing, skipped, ambiguous or changed failure evidence. Do not interpret unknown as passing. |

For example, a run might report **2 new, 8 already failing, 1 unknown**.
Investigate the two new failures first, then resolve the unknown result. The
eight baseline failures still matter and can still block CI.

## Make the baseline comparable

Use reports generated for the intended base and candidate revisions. Compare
the same job configuration: runner OS and architecture, runtime or toolchain
version, test configuration, and expected shards. Set both context labels from
the jobs that generated the reports, rather than copying a label onto an old
baseline after the fact. The tool checks label equality; it cannot verify the
environment itself or tell whether an artifact was archived under the right
revision.

For sharded jobs, pass the first report from each run as the two positional
arguments and repeat `--base-shard` or `--head-shard` for the remaining reports:

```sh
junit-triage compare base-1.xml head-1.xml \
  --base-shard base-2.xml --head-shard head-2.xml \
  --base-context linux-py312 --head-context linux-py312
```

List every expected artifact, including a missing shard's expected path. A
missing input or a shard reused on both sides makes the advisory uncertain.
Duplicate test identities across shards stay ambiguous.

Keep the normal test and merge rules in place. The GitHub Action's advisory mode
writes a summary from the local reports, not raw failure messages or stack
traces. For fork submissions, use a read-only token and don't expose secrets to
untrusted code.
