# ScopeAudit 1.3 RC3 evaluation

[中文验收结论](validation-1.3-rc3-zh.md) · [中文使用指南](1.3-使用指南.md) · [English guide](1.3.md) · [RC2 development results](validation-1.3-rc2.md)

## What counts as evidence?

The comparison uses RC2 `9b90508` and RC3 `faa381a`. Both receive the same inputs in adaptive mode, two static hops and at most four candidate faults. The review engine and the analysis protocol were fixed before scoring the held-out commits. This is an internal, project-disjoint evaluation. It has no independent human adjudication.

**Do the selected locations overlap an actual change?** Each selected Git commit has an edited test file and an implementation file with a small replacement hunk containing executable code in a function. New tests are rolled back to the previous revision on fixed head code. Neither planner receives the production patch. The dynamic harness calls the same discovery and selection functions as the CLI, with a 240-second discovery timeout for emulation. The CLI default remains 30 seconds. The pinned replay checks allow up to 220 seconds for each test process. The separate selection trial allows 160 seconds per rerun. The reference is a set of changed executable lines, sometimes more than one. Top four counts once per case if both path and line match. A missing plan is a miss. A matching line may have multiple possible effects. This measure cannot establish that an invented fault reproduces a real defect.

**Did the historical edit affect the test outcome?** A separate offline Linux guest ran the changed test module. Later tests on later code, earlier tests on later code, and earlier tests on earlier code had to pass. Later tests on earlier code had to fail by assertion with a matching collected inventory. We repeated all four combinations for positives and checked the failed IDs and counts. This identifies an observed effect of reverting one file. Restoring the earlier tests is a simulated weakening. No conclusion about a present upstream bug follows.

**Do the generated faults actually expose a loss?** The discovery input contains a fixed implementation and the two test snapshots. We remove the earlier implementation and reference path before booting discovery. The frozen choices are then rechecked with a shared RC3 replay backend, comparing identical edits and test scopes only once. A positive needs clean controls, execution of the injected line on both sides and a repeatable old failure with a later pass. Missed execution, invalid controls and failures on both sides are separate outcomes. We report the subset at a reference line and the broader four-candidate experiment separately.

**Can an omission be confirmed more cheaply?** A different trial saves a baseline for the changed module plus a passing anchor, substitutes the earlier product, then selects only the anchor. Both engines get the same twelve-case replay ceiling. We compare hashed failing test identities against the independent controls. This evaluates prioritization under a forced omission. It does not estimate how often an incremental runner omits a relevant test in practice.

## Sampling and safeguards

- The previous twelve runtime cases are development regressions. They include multiple commits in two repositories. Never combine them with the independent panel.
- Exclusions used 2,009 normalized names including previous search candidates, and 1,537,097 known commit IDs from local history. Eight previous checkout records could not supply history. This reduces detectable overlap but cannot exclude an unrecorded visit, mirror or squashed fork.
- Of 261 fetched repositories, one shared history and was excluded. We retained at most four eligible test changes per project with a fixed seed. The new panel covers 202 commits in 97 projects. It favors small Python libraries and simple Git edits.
- The runtime panel covers 120 snapshots from 69 projects, capped at three per project. Selection favored small, runnable inputs, single-line references, fix-like messages and new test functions. The selected test modules could have at most 140 declared tests apiece, with up to 8 MB of materialized files and 3 MB of Python. This panel is intentionally enriched for reproducible failures.
- The normal preview and the default GitHub Action execute no reviewed tests. Historical tests ran only in a disposable Linux virtual machine without network access. The product itself does not provide such isolation.
- Paired confidence intervals use 10,000 bootstrap samples of whole projects with seed 1303. Timing trials on one synthetic workload use paired repetitions instead. Results depend on machine, project and fixture availability. A score on the positive subset cannot estimate false-positive rate or precision.

## Localization with four choices

The reference is a changed implementation file and one or more executable lines. A test rollback with no supported plan stays in the denominator.

| Evidence | Development RC2 | Development RC3 | New RC2 | New RC3 |
| --- | ---: | ---: | ---: | ---: |
| Previously confirmed behavior changes | 12 | 12 | 24 | 24 |
| Produced a plan including static fallback | 8 | 12 | 21 | 22 |
| Recorded an eligible call path | 0 | 12 | 1 | 19 |
| Observed a reference line | 0 | 12 | 1 | 17 |
| Candidate pool includes a reference line | 1 | 12 | 5 | 11 |
| Selected the correct file | 7 | 12 | 15 | 19 |
| First choice at a reference line | 0 | 6 | 2 | 3 |
| Any of four at a reference line | 0 | 9 | 4 | 8 |
| Selected a traced reference line | 0 | 9 | 0 | 8 |

On the new panel there were four gains and zero reversals at this budget. Leaving out any one project gives an improvement of 13.0 to 18.2 percentage points. The 95% percentile interval from resampling the observed projects is +4.2 to +31.8 points. That bootstrap cannot invent a loss in a project when none was observed. With just four discordant cases, the exact test provides an important check on this interval. Treat these as descriptive results. The preselected positive panel contains 24 commits from 20 projects. The exact two-sided paired test gives `p = 0.125`. Averaging the hit rate within each project and then across projects gives 17.5% for RC2 and 32.5% for RC3. Only one additional hit was on a unique reference line (3/14 to 4/14). Changes with multiple reference lines improved from 1/10 to 4/10.

The full 202-case snapshot preview stayed at 23/202 in the rollback direction and 4/202 in the forward direction, with all project execution disabled. The rollback preview returned 142 plans in RC2 and 140 in RC3. The two differences were spurious product targets inside a test module named `tests.py`. This experiment provides no evidence of improved static localization.

We also created local Git objects for each test rollback with no working-tree checkout. We ran the actual preview CLI for both versions. RC3 matched its in-memory static choices on 202/202 new commits and 12/12 regressions. RC2 matched 198/202 and 10/12, respectively. All six mismatches concerned files named `tests.py`. Both CLIs matched 23 reference locations on the 202 new commits, with 138 RC2 plans and 140 RC3 plans. Every CLI call reported zero test processes.

### What changed the ranking?

Ablations reuse the same observations within a case. Removing one component can change how other components spend the fixed budget. Individual improvements must not be added together.

| RC3 setting | Development | Held out |
| --- | ---: | ---: |
| Full trace ranking | 9/12 | 8/24 |
| Static only | 0/12 | 4/24 |
| Suppress one-sided associations | 0/12 | 4/24 |
| Suppress multi-hop observations | 4/12 | 5/24 |
| Keep observed calls, remove delta scoring and new operators | 0/12 | 4/24 |
| Uniform line support, remove differences in lines and transitions | 8/12 | 5/24 |
| Ignore just transition differences | 9/12 | 8/24 |

The larger gains are associated with one-sided evidence and multi-hop paths. Transitions do not provide a separate measured top-four gain here. In [jsonata-python](https://github.com/rayokota/jsonata-python/commit/e164d24225a51c55481bf560f1714c7425426ab7), the changed line reached only by the earlier check rose to first. Other new matches were in [pyluach](https://github.com/simlist/pyluach/commit/5a9647c04f02f5d714773aca525a32e5fe6788f3), [python-bibtexparser](https://github.com/sciunto-org/python-bibtexparser/commit/5caa0603787480e9aa0962d87bd21a2509532bd3) and [pytimeparse](https://github.com/wroberts/pytimeparse/commit/3d1ffd8d42615a9b154bb9fe9e309c53e0fa7b76).

### Misses and controls

Of 120 attempted cross-runs, 76 lacked a comparable clean control, 12 failed without meeting the assertion-only criterion and 8 showed no failure. These groups remain visible. Dependency availability, project settings, version compatibility and fixture requirements can all affect comparability.

Of the 16 missed localizations in the confirmed set, six reached a reference line without proposing an edit there, three had an edit in the pool but outside the top four, two recorded paths elsewhere, two recorded no eligible path, two failed discovery controls and one hit a trace limit. The six observed locations without a proposed edit included a numeric conversion, a nested transformation, a key/value precedence table and a multi-line fallback. Improving ranking alone cannot recover those misses. The test-module controls and the narrower discovery run may have different outcomes. In particular, project-specific pytest options can require plugins that are absent in an isolated invocation.

On the development panel, exploratory whole-module recordings hit 10/12. The actual configured selector for Yamale kept one changed test instead of the whole module. This altered the support counts and removed its reference line from the first four. The reported 9/12 uses fresh runs and the actual configured selectors. Two development graphs reached the bounded association limit.

## Replay of pinned edits

The two planners sometimes proposed the identical edit and scope. The new panel had 133 unique proposed edits, including nine at reference locations. Of these, 125 ran against both versions. Eight stopped at the clean controls. The development panel contributed 74 unique edits, including nine at reference locations. Both versions use the RC3 verifier for this second-stage comparison. A case can have more than one outcome across different edits.

| Panel and planner | Proposed edits | Edits with clean comparison | Cases with any confirmed loss | At reference positions |
| --- | ---: | ---: | ---: | ---: |
| Development RC2 | 29 | 29 | 0/12 | 0/12 |
| Development RC3 | 48 | 48 | 2/12 | 2/12 |
| Held out RC2 | 81 | 73 | 1/24 | 0/24 |
| Held out RC3 | 88 | 80 | 1/24 | 0/24 |

In the held-out panel, the earlier tests caught the edited fault without later line execution in 9 RC3 trials. Such observations stay inconclusive. A generated perturbation at a historical line can still change a different behavior. A confirmed local loss concerns that edit and scope only.

Only one of the 18 unique reference-position edits across both panels exactly restored the earlier product file's syntax tree (ignoring formatting and comments). It was the first RC3 choice for [gitignore_parser](https://github.com/mherrmann/gitignore_parser/commit/d45a0858926f8db2fe627fea9e99d794d264dabf). Suppressing removal of the slash from a bracket expression let a pattern cross a directory separator. The more precise historical test caught the change on both attempts. The generated [python-comtrade](https://github.com/dparrini/python-comtrade/commit/df47e6c4a59d2578c4bd7342f157d6601a8b05b6) fault also exposed a loss at the historical missing-value marker, using a different numeric perturbation. Both were development examples.

The selected jsonata-python location ranked first, but the later tests did not execute the injected line. The pytimeparse multiplication edits and a pyluach return change illustrate the other outcome. Both test versions detected those broad injected faults despite overlap with the historical fix. A historical regression and a new injected fault can have different effects.

Both versions exposed one local loss among the 24 new cases. Neither hit a historical reference line for that loss. RC3 exposed a slice-end guard in [superstring.py](https://github.com/btwael/superstring.py/commit/7dd72186ddc9a76aa06f79326873ff27b06e6c07). RC2 exposed a version check in [xlsx2csv](https://github.com/dilshod/xlsx2csv/commit/8562824e9116df7eaedb1dfb84349568fb00c607). The latter edit remained in the RC3 candidate pool and static top four, but left its traced top four. Separately re-running the four unique confirmed faults reproduced the exact historical failing test IDs in all four cases (nine assertions in total). Matching witnesses do not imply matching causes.

## Forced omissions

Both versions used `--scope-trace` at baseline save, a passing anchor and a limit of twelve cases. A replayed case runs twice when verification completes. A confirmed failure counts only if its identifier matches the independent failure set. File-level candidates remain available to reviewers.

| Panel and engine | Priority candidates | Rerun cases | Matched failures | At least one match | All failures matched |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development RC2 | 340 | 130 | 12/18 | 11/12 | 11/12 |
| Development RC3 | 264 | 69 | 18/18 | 12/12 | 12/12 |
| Held out RC2 | 713 | 213 | 19/27 | 17/24 | 17/24 |
| Held out RC3 | 325 | 162 | 24/27 | 22/24 | 22/24 |

In the first concurrent development run, the RC3 save for python-comtrade reached the 210-second process limit. The initial result recovered 12/18 failures over all twelve cases with one unassessed module. The comparable table uses a separate identical-budget rerun of both engines for that case, with the initial error retained in the evidence files. Do not infer savings from an interrupted run.

In the new cases the file-level list contained 713 entries. The RC3 priority list retained 325. Two threaded pychord failures were among the 388 deferred entries. Explicit profiling could not save a pyjson5 baseline. Neither engine confirmed a failure on those two cases. Returning to a normal baseline save restored the pyjson5 file evidence. Across the 24 cases, normal saves produced 19 matches in 225 reruns with RC2 and 24 matches in 165 reruns with RC3. The no-edit controls correctly reported a partial inventory and zero change-related suspects in all 48 runs.

A separate RC3 trial with a four-case ceiling verified 19 failing IDs in 73 reruns. RC2 verified 19 in 213 at the primary twelve-case ceiling. Only 14 IDs are common to the two sets. The smaller queue is not an equivalent replacement. A second post-study run on 80 remaining materializable commits had 76 unusable controls and four other failures. It yielded no additional confirmed positives. Neither sensitivity check changes the original denominator.

## Timing

Timing pairs include all measured repetitions. The change column is the median of paired ratios. It can differ from a ratio of medians. Static timing excludes Git and staging. Each input uses the median of six alternating runs per engine. Windows startup results are noisier. The Linux module study uses matched passing inventories in a disposable VM.

| Workload | RC2 median | RC3 median | Paired change | Bootstrap 95% interval |
| --- | ---: | ---: | ---: | ---: |
| 400 tests, Windows process, 24 balanced triples | 797.57 ms | 724.59 ms | -1.29% | -16.04% to +8.66% |
| 400 tests, Windows process, 60 additional pairs | 725.13 ms | 737.39 ms | +3.82% | +0.07% to +14.03% |
| 400 tests, inside pytest, 60 additional pairs | 451.35 ms | 451.19 ms | -0.51% | -4.20% to +2.97% |
| First save, 400 tests, 12 triples | 717.34 ms | 709.74 ms | -2.29% | -18.01% to +15.87% |
| 202 rollbacks, analysis and planning | 33.91 ms | 30.47 ms | -9.14% | -12.33% to -7.44% |
| 202 rollbacks, planning only | 10.75 ms | 8.17 ms | -20.45% | -24.56% to -18.20% |
| Linux guest, six projects, 36 pairs | 2.23 s | 2.22 s | +1.81% | +0.91% to +2.69% |
| Trusted small example, ten pairs | 7018.14 ms | 7461.84 ms | +24.10% | -27.11% to +48.58% |

The trusted example reproduces a loss with both versions. RC3 launches two extra controls (10 processes versus 8). The paired median increase is +24.10%. In the new guest cases RC2 launched 2 discovery controls and RC3 launched 46. The summed observed planning times were 57.5 and 1030.9 guest seconds. These are concurrent worker times in emulation. They describe very different amounts of work and do not predict native elapsed time.

The two 400-case series disagree on the direction of the wall-time change. The performance intervals do not establish a general five-percent upper bound. Large outliers remain visible in the raw records. Prefer static planning for routine review. Reserve dynamic discovery for trusted changes that need a deeper investigation.

A follow-up stress test made each of 400 cases execute a 1,000-iteration Python loop. Across twelve balanced triples the first save took 0.535 s (RC2), 0.835 s (RC3) and 0.561 s (RC3 with file-only evidence). The paired change for normal RC3 saves was +42.5%. The usual subsequent checks changed by +2.0%. File-only saving is available with `--scope-no-case-index`.

## Distribution and follow-up

All four Windows Python environments from 3.11 to 3.14 completed the full suite with no failures. The two Windows link tests also passed on Linux. One additional Linux verification subprocess hit an 80-second harness timeout under contention. The isolated repeat kept the same timeout and all 24 checks passed. The wheel installs, the packaged VS Code host, a local GitHub Action fixture and bilingual offline reports are separate checks. No public release was created.

A separate post-study patch (e5d68b0) keeps file-level candidates when a test starts a thread or submits executor work and disregards passing subtest reports for a known parent. The patched three-case pyjson5 queue reproduced one failure. A 17-case pychord replay caught both threaded failures, while the default 12 still missed them. Those two targeted reruns are not independent blind results.
