# Example GitHub Markdown summary

This is the output of `junit-triage --base examples/baseline.xml --head examples/current.xml --format markdown`. These fixtures intentionally report a regression (exit code 1).

## JUnit Triage

CI gate: failed
New failures: 1 | Known: 1 | Resolved: 1 | Missing: 1 | Added: 1 | Previously failing now skipped: 0

Blocking results: New failures (1)

### New failures (1)
- demo.checkout / rejects\_expired\_coupon (pass → failure)

### Known failures (1)
- demo.checkout / handles\_timeout (failure → failure)

### Resolved failures (1)
- demo.checkout / restores\_cart (failure → pass)

### Missing cases (1)
- demo.checkout / exports\_receipt (pass → absent)

### New non-failing cases (1)
- demo.checkout / validates\_currency (absent → pass)

### Mixed current outcomes (1)
These cases passed and failed across observed rows; this is not proof of flakiness.
- demo.checkout / rejects\_expired\_coupon
