# ScopeAudit 1.1 evaluation

The general holdout showed **no change in directional recall or false-positive rate**. The largest practical improvements were workspace protection before a commit, better handling of mock histories, and the option to stop after a repeatable counterexample.

[Reproduction](evidence.md) · [1.0 results](validation.md) · [Automatic replay](automatic.md)

## Two distinct static questions

| Full-file test edits | 1.0 | Frozen 1.1 |
|---|---:|---:|
| Newly sampled projects | 104 | 104 |
| Distinct edited commits | 484 | 484 |
| True positives / eligible weakenings | 73 / 75 | 73 / 75 |
| Recall | 97.33% | 97.33% |
| Recall excluding direct deletions | 43 / 45 (95.56%) | 43 / 45 (95.56%) |
| Precision | 73 / 79 (92.41%) | 73 / 79 (92.41%) |
| False alerts / labeled negatives | 6 / 284 (2.11%) | 6 / 284 (2.11%) |
| Unresolved edits | 125 | 125 |
| Alerts among unresolved edits | 5 | 5 |

We excluded previously used local project names, sampled commit IDs and overlaps found in the available Git histories. This check cannot exclude all shared code or project lineage. The miner and stratified sampling procedure are inherited from the prior release. Broad or syntax-specific changes outside the miner are not represented. Files are complete Git blobs, but the prediction is measured at the labeled assertion site. This is not a clean-PR rate, a global accuracy rate or a measure of AI authorship.

One AI annotator labeled minimized pairs after the engines, input order and rubric were fixed, without seeing explicit project names or predictions. We locked the labels before comparing predictions. No independent human adjudication was performed. Local predicate widening assumes ordinary types and a common observation. Changed observations or unresolved types and exception relations can stay unknown. The general panel has 359 scored edits and 125 unknowns. After excluding exact text duplicates and historical text matches, 479 remain. Recall remains 73/75. A paired repository bootstrap over 5,000 draws places 1.1 recall at roughly 91.30%–100% and precision at 85.45%–97.65%. Both versions flagged the same target sites, so there is no observed paired gain.

Six false alerts concerned Boolean or match-object semantics. Two missed widenings concerned an exception tuple containing a qualified type and a bytes prefix in a larger rewrite. Those errors remain in the evidence. On the historical development pool of 1,953 edits, the number of labeled misses fell from 5 to 3 and false alerts from 2 to 0, with one additional alert of uncertain direction. These are regression results.

### Additional mock-call panel

The original miner excludes standalone mock call methods. After seeing the general result, we ran a separate, enriched holdout using the same frozen detectors. Of 132 edits in 41 other repositories, 4 were labeled wider, 99 non-wider and 29 unresolved. Version 1.0 missed all four. The frozen 1.1 flagged all four with no labeled false alerts. Three initially appeared as removed assertions. Subsequent work made the call-order or count explanation explicit. Replaying the finished build preserved all directional decisions on both panels.

The four positives occur in only three projects. This is evidence for specific supported changes, not a general 100% detection rate. The panels are never pooled to claim a general improvement.

## Open-source controls

We also ran [TestSeal 1.0.1](https://pypi.org/project/testseal/1.0.1/) and [tampercheck 0.1.1](https://pypi.org/project/tampercheck/0.1.1/) on full per-file changes and separately on isolated edits. We used their published analysis entry points without custom rule weights. The latter panel creates one small test per edit so file-level alerts do not reflect unrelated edits.

For the general full-file panel, TestSeal reported four parse warnings. Both ScopeAudit versions marked the same four files partial when rerun in the same network-disabled Linux appliance with Python 3.12.16. The main 3.14.7 panel parsed them successfully. Among 480 jointly considered files there were 75 labeled weakenings, 282 labeled negatives and 123 unknowns. ScopeAudit flagged 73 positive sites and 6 negative sites. TestSeal flagged 57 positive sites and 27 negative sites, using the new line or TestSeal's own surviving-line mapping for a deletion. Allowing either mapped or current lines gave the same totals. Different tools target different kinds of integrity signals. This result concerns the selected sites and the stated mapping only. Neither tool was optimized for the other's rules. See the offline artifact for platform and parser checks.

On the reduced general panel, ScopeAudit flagged 74 of 75 positives with 6 labeled false alerts, TestSeal flagged 57 with 27 labeled false alerts, and tampercheck emitted no findings. The default tampercheck file-level assertion census requires a net removal of at least two assertion lines, which one-for-one edits cannot meet. It did produce file-level alerts on 47 complete changes. We do not assign these to individual sites. A narrow supplementary Ruff 0.17.8 run looked only for new lint messages from six named rules. It is a coverage-overlap check. It does not estimate weakening recall.

## How far can automatic planning reach?

Before analyzing outcomes, we chose one commit per project in fixed input order. Of 104 commits, 37 received a plan, 39 had no eligible signal or supported target, and 28 were blocked before planning. The latter included 14 special trees, 10 root configuration changes, two oversize snapshots and two incomplete scans. Only **26 of 104** had a proposed trial tied to the exact mined edit. Other changes elsewhere in a commit can generate legitimate plans of their own.

Among all 75 positive-labeled commits, 21 had some candidate and 15 had a candidate tied to the labeled change. None of those numbers proves fault detection. On 59 previous curated loss cases, the default budget reached the historical target file in 15 and its original line in just 3. A line match does not establish that the same fault was generated. Explicit targets and edits remain important for specialized faults.

## Paired execution on real functions with controlled edits

We extracted manually reviewed, stand-alone functions from pinned upstream Git blobs and authored paired tests. The implementation and inputs are fixed. Each positive candidate changes exact equality to a non-null check. Additional controls retain an exact check alongside the relaxed one. Every third subject calls through a helper. Every fourth has a compensating test outside the local selector. **These are controlled edits, not naturally occurring upstream bugs.**

### Development panel A

26 projects provided 26 positive candidates and 7 redundant-check controls. Under a one-fault budget, an initial heuristic emphasized comparisons too strongly and confirmed 15 cases, versus 20 for 1.0 with the exact implementation module and selector provided. Under a four-fault cap it confirmed 25 versus 26. We removed the automatic premium for an unrelated boundary. The follow-up run on these now-known cases recovered 20 in the first position and 26 under the cap. These numbers informed development and are not held-out gains. Retuned runs overlapped other machine work, so their wall times are not a controlled speed comparison.

### Follow-up panel B

Another 20 projects contributed neither static examples nor panel A functions. We froze new function slices, test inputs and test pairs before running the new ranking. The 1.0 arm again received the exact product module and test. The two 1.1 arms received only the Git revisions, the four-fault ceiling and execution permission.

| Twenty candidates and five controls | 1.0 manual | 1.1 auto | 1.1 auto + stop on loss |
|---|---:|---:|---:|
| Local losses | 19 | 19 | 19 |
| Tested fault and scope pairs | 71 | 71 | 41 |
| pytest processes | 348 | 348 | 208 |
| First serial run, seconds | 196.00 | 200.53 | 130.78 |

The remaining candidate had no observed loss under the entire available catalogue. Four controls had no observed loss, and one was inconclusive in all arms. No control was classified as a loss. Five separate compensation trials found the intended backup. A planning ablation removing extra hops could schedule 18/25 pairs, compared with 25/25 using the bounded graph.

Stopping at the first repeatable local loss saved 40.23% of processes and 42.25% of fault trials in panel B. Its first serial run used 33.27% less time than the 1.0 arm. Executing the full 1.1 allocation took 2.31% more time. The benefit concerns the question “is there any local counterexample?” Early exit yields fewer individual fault records and is optional. Across both panels, 550 trial outcomes including repeated arms were cross-checked against 251 reference fault and scope pairs by mutation ID, outcome and failure digests. These repeated observations are not 550 independent cases.

### Repeating the comparison with installed wheels

We repeated the 25 cases twice using the actual 1.0.0 and 1.1.0 wheels under Windows, CPython 3.14.7 and pytest 9.2.0. Each round executed all three methods in a single lane. We reversed both the arm order and fixture order on the second round. We checked the result, process count, mutation IDs and failure digests for every replay against the first B run. All 150 trial records agreed with their references.

| Total seconds for 25 cases | 1.0 manual | 1.1 automatic | 1.1 automatic + stop |
|---|---:|---:|---:|
| Round one | 216.76 | 227.01 | 139.84 |
| Reverse order | 213.68 | 220.65 | 133.81 |
| Mean | 215.22 | 223.83 | 136.83 |

With an existing installation and no human time charged for manual selection, the early-exit arm saved 36.43% against 1.0 and 38.87% against full 1.1. Full automatic execution took 4.00% more time than manual execution. We timed library calls including planning, materialization, test execution and repeat controls, excluding interpreter startup. Other validation jobs ran on the machine. The ordering helps with drift but cannot eliminate hardware and load effects. A 5,000-draw paired project bootstrap for early-exit savings gave 25.56%–46.26%, conditional on this deliberately constructed panel. The most portable comparison here is the reduction from 348 to 208 pytest processes with the same 19 local loss decisions.

## A natural upstream test edit

In [ptyprocess 7bb9ac0](https://github.com/pexpect/ptyprocess/commit/7bb9ac0357daf7ba44c85396f0e0adc302fce3b3) the authors changed an exit status check from exactly 1 to any nonzero value after observing 255 on Solaris. This post-study case helped develop the integer return operator. It is not blind evidence.

The first proposed return site was not exercised. The second changed the integer 1 to 2 at the earlier return in `PtyProcess.wait`. Under Linux the old and new unmodified suites passed 13 tests each. The injected fault failed one old test and passed all 13 new tests, twice. The same result held at the individual test, file and full directory scopes. The default 1.0 prefix on the specified function did not reproduce this loss in two attempts. A manually supplied exact fault did. The contribution here is automating the choice of site and fault. The experiment documents the consequence of a valid portability decision.

## Static timing

We alternated the order of the two engines over four rounds in one Python 3.14.7 environment. The median total analysis time over 484 preloaded full-file pairs changed from 33.02 to 33.51 seconds, about 1.49% slower. Reading and rendering ten committed PR comparisons changed from 9.10 to 6.97 seconds, about 23.39% faster. A separate count of Git invocations fell from 152 to 106 across those same ten PRs. The first Windows audit-hook counter returned no executable names. A separate pass over the actual subprocess argument arrays supplied the verified counts. The PR benchmark includes Git reads and four report formats. It excludes network and interpreter startup. These small same-host timings are descriptive and hardware-dependent. They do not support a general speedup claim.
