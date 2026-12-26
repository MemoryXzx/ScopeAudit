# 1.0 release validation

Two panels cover 278 edits in 58 Python repositories. ScopeAudit was run on both complete original files first. Evaluation then checked the labelled target. A single AI annotator saw only assertion pairs without detector decisions. No independent human votes have been collected. The findings below do not imply that any particular upstream change was mistaken.

| Panel | Repositories | All edits | Unresolved | Labelled wider | RC1 hits | First candidate hits | Final replay hits |
|---|---:|---:|---:|---:|---:|---:|---:|
| A | 34 | 180 | 47 | 35 | 33 | 32 | 33 |
| B | 24 | 98 | 24 | 12 | 12 | 11 | 12 |

Panel A exposed a regression in the distinction between unittest rounding and pytest tolerances. After that fix we sampled a separate panel B, which exposed a repeated-import issue. The first scores were retained. The two first candidates differ, so they do not form one benchmark for a single model. **Both final rows are regression replays** because fixes followed inspection.

Of 207 targets with resolved labels, both RC1 and the final replay found 45 of 47 widenings and flagged 2 of 160 other changes. Excluding direct deletions leaves 26 of 28. Two of the 71 unresolved cases also received directional flags. There was no net improvement on these new panels. In the earlier 293-edit RC1 set used for development, three previously missed changes are now detected. The revised analysis handles a counter moving from an exact increment to a bound, a pair of increased tolerances, and enabling NaN equality.

## Where lint helps

On seven selected existing test lines from Faker, msgspec and django-import-export, Ruff 0.17.8 flagged six unused comparisons through B015 in isolated default runs. The ScopeAudit snapshot also flagged the bare generator assertion in Faker. These examples were selected from ScopeAudit findings and are not a fair random benchmark. Use a linter alongside review.

As an overlap diagnostic on the 278 edits, we also checked six Ruff rules on the original and proposed files with isolated settings. The codes were B011, B015, B017, F631, PLW0129 and PT015. We counted new rule codes at an edited target, excluding pure deletions. The rules produced one new alert, B017 on a broader exception. Ruff checks one file at a time. It does not claim to measure changes in predicate direction, so these counts are not a head-to-head accuracy comparison.

[Reproduction notes](evidence.md) · [Current project](../README.md)

## Limits that matter in use

- The changed helper analysis follows a direct call to a simple single-statement helper in the same file. Dynamic dispatch, complex decorators and fixture injection can be unresolved.
- A static example is conditional on the same observation and built-in semantics. It does not establish business reachability, developer intent or a production defect.
- Remaining misses in the final replay involve comparison to zero by identity and a first-element check replaced by membership. The two false positives involve reversed comparison operands and a nonnegative mock call count. Review an alert before using it as a merge gate.
- The two panels contain 71 unresolved targets. Two still triggered directional warnings. Real files can contain additional alerts on unlabelled lines. Target-level precision is not the probability that a whole pull request is problematic.

## Editor timings

Eight alternating rounds on the same Windows machine with Python 3.14.7 and six saved historical file pairs. Medians are in milliseconds and include Git and process communication. The repeat reads fresh Git references and reapplies the current policy. Cache hits were checked for every round.

| Operation | RC1 | 1.0 |
|---|---:|---:|
| First editor review | 912.7 | 926.5 |
| Repeat without edits | 171.1 | 150.0 |
| Edit one of six files | 403.1 | 367.4 |
| Separate CLI process with witnesses | 804.4 | 800.1 |

A slower pre-optimization build took 1,234.1 / 303.1 / 750.0 / 1,025.6 ms respectively. Its paired RC1 run took 1,010.3 / 211.8 / 556.6 / 1,067.4 ms. Absolute timings varied across sessions. The released build defers the pytest import audit until it encounters a relevant call and overlaps independent Git reads for local editor scans. These timings are not a latency guarantee.

## Verification materials

`ScopeAudit-1.0.0-validation.zip` is a separate experimental artifact. It keeps the locked first passes, the repaired replays, the interop check and the performance measurements. Use `python -B verify.py` in its extracted root to recompute the target metrics offline. The earlier RC1 archive is separate.

The local Action test exercised the actual shell step with synthetic and real Git revisions. Running it locally does not verify GitHub-hosted annotations, fork permissions or marketplace availability. See [the consumer guide](actions.md).
