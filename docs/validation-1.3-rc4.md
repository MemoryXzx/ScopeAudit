# ScopeAudit 1.3.0rc4 evaluation

[中文报告](validation-1.3-rc4-zh.md) · [Usage](1.3.md) · [RC3 measurements](validation-1.3-rc3.md)

## Question and comparison

When a Python test changes, can four proposed product faults expose protection that was lost? First locate possible faults. Then try them. Finally, check whether the same tests fail as when restoring actual historical code. This is an internal evaluation using real Git history, simulated test rollbacks and executable labels. No independent human adjudication was involved.

RC3 `e8caf10` is the comparison build. RC4 `b956d6a` includes the post-RC3 child-subtest and worker-handoff fixes and changes to candidate generation, preview retention and line indexing. Scoring uses the frozen engine files. The two subsequent compatibility corrections and separate validation runs are identified below. A separate development panel contains the 24 confirmed examples from the RC3 study. They were used for design and must not be added to the unseen sample.

## Constructing the independent panel

1. We excluded 2,271 normalized project names and checked 1,588,064 locally available historical commit IDs. Eight older checkouts provided no usable history. This reduces detectable overlaps. It cannot rule out every unrecorded visit, renamed mirror or squashed fork.
2. Among 515 preselected public Python repositories, three shared available history and were excluded. We inspected up to 600 default-branch commits per repository. A candidate needed an edited test module, one edited implementation module, a small replacement hunk with one to five non-comment added lines, an executable line in a function and a newly added check. Test blob pairs were deduplicated. Seeded ordering and a cap of four per project yielded 420 changes from 184 projects. There are 247 with one reference line.
3. The execution panel includes 190 changes in 106 projects, at most three per repository. The snapshots were capped at 8 MB of regular files, 3 MB of Python and 140 declared test functions in the changed module. We favored available dependencies, single reference lines, fix-like messages, newly added test functions and smaller modules. The sample favors small, runnable Python projects.
4. An offline disposable Linux guest ran the touched module on four combinations of code and tests. Later tests on later code, earlier tests on later code, and earlier tests on earlier code all had to pass. Later tests on the earlier product file had to fail by assertion with a matching collection. We repeated all four cells for positives and checked identical inventories, failure IDs and counts. We leave control failures in the ledger.
5. The independent model comparison uses 41 confirmed cases in 30 projects, with 53 failing test IDs. The candidate engine was frozen before the new outcomes were opened. Every strategy saw only the fixed product and two test snapshots. The discovery image omits the prior product file and reference metadata. Candidate locations, full edits, selectors and rankings were sealed before joining to the references.

## Outcome definitions

- **Location** checks whether one of up to four candidates matches both the implementation file and a changed executable line. Some commits have several reference lines. A match does not imply a faithful reproduction.
- **Local loss** requires clean controls and a repeatable failure of the earlier, stronger tests and a passing later, weaker suite with the same injected line exercised on both sides. We counted each commit at most once per strategy. A failed control, missing plan, unexecuted line or inconclusive outcome cannot earn a hit.
- **Historical witness** is an additional, stricter check. In a second harness we run each confirmed mutation against both test versions twice. The stronger suite must fail by assertion only, the weaker one must pass, both must load the intended module, and at least one failure ID must match the historical regression. Exact failure-set matches are reported separately. A matching test may be sensitive to more than one cause. AST equivalence to the earlier product is a separate diagnostic.
- **Independent omission replay** uses the later product and tests for a baseline. We run only an unrelated passing anchor, then restore the earlier product file and run the anchor again. Each planner can send up to 12 missing tests to independent verification. A failure ID is credited only if it matches the historical control. These simulations cannot estimate the prevalence of missed tests in ordinary CI.

## Controls and limits

Both engines use adaptive ordering, static depth two and a maximum of four faults per case. Dynamic discovery uses the same functions as the CLI. The clean control and replay timeout was extended to 240 seconds for emulation. The standard CLI defaults to 30 seconds. The verifier files match byte for byte across engines. We verified pinned edits with the common replay backend. Identical edits on the same product, case and test scope were tried once across strategies. Mutations sharing a product and selector set share the clean controls. Actual budgets and replay counts remain separate.

The ablations operate on the same observed runs. Removing generation disables the additional fault operators. Removing reservation sets the static quota to zero. Removing operation masks retains the structural and control-flow operators. The static arm selects without discovery but still undergoes the same independent replay. The combined ablation retains RC4's support for nested functions and additional call sites, so it need not reproduce RC3. The differences are not additive.

We use paired case counts, exact two-sided tests of discordant pairs and 10,000 bootstrap repetitions of whole projects with seed 1304. For one synthetic workload, repetitions are the sampling unit. Multiple comparisons and the small number of independent projects limit inference. General precision and false-positive rates cannot be inferred from the positive panel. A simulated rollback does not imply a current upstream defect.

## Measured outcomes

| Outcome | Prior 24 RC3 | Prior 24 RC4 | New 41 RC3 | New 41 RC4 |
| --- | ---: | ---: | ---: | ---: |
| Proposed a fault | 22/24 | 23/24 | 40/41 | 40/41 |
| Anchor in candidate pool | 11/24 | 16/24 | 22/41 | 23/41 |
| Selected correct file | 19/24 | 19/24 | 35/41 | 36/41 |
| First location | 3/24 | 4/24 | 8/41 | 12/41 |
| Location in first four | 8/24 | 12/24 | 13/41 | 13/41 |
| Repeatable local loss | 1/24 | 15/24 | 3/41 | 16/41 |
| Assertion-only corroboration | 1/24 | 13/24 | 3/41 | 14/41 |
| Also matches a historical test ID | 1/24 | 13/24 | 2/41 | 12/41 |
| Same edit at anchor and matched test | 0/24 | 8/24 | 1/41 | 5/41 |
| Exact historical failure set | 1/24 | 13/24 | 1/41 | 11/41 |

**Local loss.** On new projects, 13 new hits and 0 losses give a net +31.71 percentage points. With equal project weight the difference is +32.78 points. The 95% cluster bootstrap interval is +17.95 to +47.22 points. Two-sided exact paired p = 0.0002441.

**Historical witnesses.** On new projects, 11 new hits and 1 losses give a net +24.39 percentage points. With equal project weight the difference is +24.44 points. The 95% cluster bootstrap interval is +9.30 to +40.54 points. Two-sided exact paired p = 0.006348.

Across all 420 new commits, the unexecuted static plan matched 28 historical positions in both versions on rollback and five in both versions going forward. The executed panel has 27 cases with only one reference line. RC3 and RC4 both selected that line in six cases. The four-choice location total hides one gain and one reversal.

Development used 198 unique fault/scope pairs, of which 190 reached actual mutation trials. The shared backend performed 574 launches including controls and confirmations. Independent witness checks added 112 attempts. The historical failure IDs matched by the complete strategies numbered 1 for RC3 and 14 for RC4 out of 27.

Holdout used 298 unique fault/scope pairs, of which 286 reached actual mutation trials. The shared backend performed 828 launches including controls and confirmations. Independent witness checks added 88 attempts. The historical failure IDs matched by the complete strategies numbered 2 for RC3 and 16 for RC4 out of 53.

## What the ablations change

| Fixed budget | Development loss | Development witness | Held-out location | Held-out loss | Held-out witness |
| --- | ---: | ---: | ---: | ---: | ---: |
| RC3 | 1 | 1 | 13 | 3 | 2 |
| Complete RC4 | 15 | 13 | 13 | 16 | 12 |
| No new fault operators | 2 | 2 | 13 | 4 | 3 |
| No operation masks | 12 | 11 | 13 | 13 | 10 |
| No static reservation | 15 | 12 | 13 | 16 | 12 |
| Neither new operators nor reservation | 2 | 2 | 13 | 4 | 3 |
| Choose statically, replay normally | 1 | 1 | 6 | 2 | 2 |

The static quota retained a preview candidate in 27/27 new cases with an eligible choice. It intervened 17 times. Natural overlap also counts toward the quota. The reservation does not guarantee that a retained edit causes a failure.

Ablations use identical controls and unmodified four-choice budgets. On the holdout the new operators contribute more than reservation. Disabling the new operators drops matching cases from 12 to 3. Removing observation masks alone leaves 10. Removing the static reservation leaves 12. On development cases, by contrast, reservation restores one matching case. At xlsx2csv it recovers the lost version-check edit. This is evidence for a safeguard, without a demonstrated aggregate improvement on the new sample.

All seven arms together proposed 48 distinct edit and scope pairs at reference positions across both panels, representing 46 unique source edits. Four reproduced the earlier implementation AST exactly. All four were RC4 development cases, in parsec.py, pyluach, csv2md and pytest-codeblocks. None exactly reproduced the earlier full-file AST on the new projects. A matching test speaks to protection, not the identity of an implementation defect.

One strict witness regressed in cron-descriptor. At line 147 both engines found local losses. RC3 inverted the predicate and matched the original failing test. RC4 pinned a branch and triggered a different assertion. pyconll and lingua-franca failed outside the assertion-only criterion. The dynamic-yaml assertion did not match the original failing ID. These four cases explain the difference between 16 local losses and 12 strict cases.

Input transformations are inserted immediately before the first executable statement. The location metric uses the statement's line as the anchor. Excluding all input insertions, RC3 and RC4 match 13 and 12 held-out locations respectively. Among non-input edits alone they match 2 and 10 historical witnesses. The latter diagnostic removes the candidates without refilling the budget.

As a post hoc sensitivity check we trimmed each arm to the smaller actually injected count for each case. We did not reorder anything or add trials. The two versions now have 142 injections each and still yield 3 versus 16 cases of local loss. They match 2 versus 12 historical witnesses.

Removing any one held-out project gives a strict gain of 20.5 to 27.5 percentage points. The estimate is conditional on the runnable sample. The 190 attempted controls included 117 unusable comparisons, 23 other failures and nine cases without a failure. Among the remaining 41 positives, four discovery controls failed and one yielded no eligible path. Such cases still count in the denominator.

## Different faults at the same source position

Both versions selected a reference position on 13 commits. The number of commits where a fault at such a position exposed a local loss increased from **2/13 to 7/13**. Requiring a historical witness at the same position gave **1/13 and 5/13**. Seven further RC4 matches occurred on commits with no reference line among the first four. A different location that triggers the same assertion is useful for review but does not locate the historical defect.

We restricted both versions to identical file and line pairs they both selected on a given commit. These 12 commits shared 15 positions. Losses on the shared positions increased from two to six commits, and historical matches from one to four. Keeping just the first shared-position candidate per version and commit produced the same counts. This is a small post hoc subset.

A separate check kept the first instance of each byte-identical modified source file within a case, regardless of selector, without refilling vacancies. Both engines proposed 154 distinct changes and exercised 142 of them. Local losses still numbered 3 and 16. Historical matches still numbered 2 and 12. The main study already counts each case at most once.

Of the 25 cases without an observed RC4 loss, 19 yielded at least one fault killed or survived by both suites. Three had no valid replay controls, two produced only inconclusive runs, and one lacked a candidate. Better faults that distinguish the two suites remain a promising direction.

For example, both versions selected line 173 of `nose2/session.py` in [this nose2 revision](https://github.com/nose-devs/nose2/commit/858761f567043055a6febc23277555b01a2b31ac). Inverting the predicate broke both suites. Forcing the append path after evaluating the condition can register an always-on plugin twice. Only the version with the duplicate check failed. The fault exposed the historical test without recreating the entire historical source.

## What happened with more tests?

A separate follow-up covers each unique confirmed edit and test-scope pair in either full arm. There were 20 such pairs in the new sample (19 distinct source changes) and 24 on development cases. For each fixed edit, invoke pytest's default collection on both snapshots. Both unmodified suites must pass, and must include the local test IDs in the same passing and skipped groups. Check coverage and inventory for the injected runs and repeat controls and faults for differential or joint failures. Only a repeated failure involving the original local test counts here. The test sets are considered genuinely wider only if **both** sides add passing cases.

| Commits | Development RC3 | Development RC4 | New RC3 | New RC4 |
| --- | ---: | ---: | ---: | ---: |
| Local loss | 1 | 15 | 3 | 16 |
| Usable project controls | 1 | 10 | 1 | 8 |
| Default collection retained local loss | 1 | 10 | 1 | 7 |
| Both inventories grew | 0 | 9 | 1 | 8 |
| Wider and still observed | 0 | 9 | 1 | 7 |
| Also matches original historical witness | 0 | 8 | 0 | 4 |
| Other tests intercepted at least one edit | 0 | 2 | 0 | 1 |
| No valid project controls | 0 | 5 | 2 | 8 |

Only eight of the 16 new RC4 cases afforded a valid broader comparison. Seven retained the local loss. The other eight local losses lacked comparable default controls, for example because of collection errors or pre-existing failures. Do not extrapolate 7/8 to the full set. Results refer to available snapshots and installed guest dependencies. The default run may omit optional modules or entire platform-specific suites. Matching means the original assertion-level witness ID was seen again, without classifying exceptions a second time at wider scope.

On [one bytechomp revision](https://github.com/AndrewSpittlemeister/bytechomp/commit/5118a36111c0561cde9d45d8114eb9c08fda2e61), one and the same source edit had escaped both a single-test and a single-module scope. Other tests caught it in the wider run. A [different revision](https://github.com/AndrewSpittlemeister/bytechomp/commit/95c6269e6a5bf2cce207d8ddc0fc3361a775af62) retained a local loss even with two additional tests per side. A case may contain multiple faults and the rows need not sum.

### Independent witness search

Separately, the delivery build rechecked all 20 local edit and scope pairs from the two full arms on new projects. Each pair had its own budget of three additional module attempts. The procedure requires a failed module probe, an isolated test and repeated expanded checks. The 19 RC4 pairs led to 47 module attempts. The 2 confirmed alternative witnesses concerned a single source edit in bytechomp, with different test scopes. They appeared in `tests/reader/test_reader_features.py` and `tests/reader/test_reader_api.py`. Seven pairs were inconclusive and ten exhausted the candidate list or budget without a witness. An empty budgeted search leaves other tests unexamined.

## Forced omission verification

| Metric | Prior RC3 | Prior RC4 | New RC3 | New RC4 |
| --- | ---: | ---: | ---: | ---: |
| Priority candidates | 328 | 330 | 1300 | 1300 |
| Tests rerun | 165 | 165 | 264 | 264 |
| Historical failures recovered | 24 | 27 | 41 | 41 |
| Cases with at least one match | 22 | 24 | 33 | 33 |
| All failures recovered | 22 | 24 | 32 | 32 |
| Unchanged controls assessed | 24 | 24 | 41 | 41 |
| Unchanged controls with candidates | 0 | 0 | 0 | 0 |

Development recorded identical line visits on 24/24 comparable baselines. Unavailable or interrupted records remain in the recall denominator.

Holdout recorded identical line visits on 40/41 comparable baselines. Unavailable or interrupted records remain in the recall denominator.

One diagnostic involved shell-functools. The local test package was below ft/ft. Both versions reported a partial run with no linked candidate when the nested import root was absent. Adding the outer ft directory to PYTHONPATH at save time recovered the missed assertion in both engines. We did not change the main result. The two static CLI exceptions, nestedtext and autojump, involved unsupported links elsewhere in the test tree. Both versions stopped prior to replay.

In the main convtools measurement, RC3 recorded 50,945 case/line pairs and RC4 recorded 50,956. This did not change the candidate lists or matched failures. A concurrent independent monitoring stream on the same execution compared 101,890 records across the two engines. The observed differences between runs are documented in the supplemental ledger. A historical line index only records a particular execution.

All 101,890 observations agreed with the independent stream in the same execution. Across four more ordinary runs, only lines 377 and 378 of a [convtools finalizer](https://github.com/westandskif/convtools/blob/8a586dcc1232cedb9b68d439144b4e5ccf2619a9/src/convtools/_utils.py#L376-L378) differed. With cyclic garbage collection disabled in diagnostic processes only, both versions twice produced identical 50,933-entry maps. This supports an effect of cleanup timing on attribution. Garbage collection stayed enabled in the main study and the product.

## Performance and the index correction

Before a short-workload timing run, the warmup assertion found only 40 of 400 expected visits on one-line functions on CPython 3.14, in both original builds. The timing run stopped. We preserved the first run and reproduced the missing visits without pytest. The first correction preserves monitored entry events on Python 3.13+. The comparison now reports comparable two-line short functions, and tests the original single-line variant separately. Comparing the latter by time alone would reward missing data.

| Workload | RC3 median | RC4 median | Paired change | 95% interval |
| --- | ---: | ---: | ---: | ---: |
| Loop save | 735.46 ms | 539.28 ms | -26.39% | -29.59% ~ -22.99% |
| Loop check | 519.61 ms | 517.28 ms | -0.48% | -4.82% ~ +4.98% |
| Short save | 739.77 ms | 722.45 ms | +0.37% | -4.68% ~ +7.79% |
| Short check | 680.35 ms | 718.05 ms | +2.03% | -1.62% ~ +10.27% |
| Analysis + planning | 29.35 ms | 29.45 ms | +0.17% | +0.08% ~ +0.38% |
| Planning alone | 7.43 ms | 7.51 ms | +0.71% | +0.45% ~ +0.85% |
| Real module checks, guest | 2.79 s | 2.80 s | +0.02% | -0.73% ~ +0.71% |

Both synthetic workloads contain 400 cases. The loop scenario uses 1,000 iterations per case and 18 balanced triples. The short scenario uses 40 modules with ten tests each and 24 triples. File-only saves form the third arm. We required equality of the complete reference maps, not just matching sizes. Static timing reads already materialized snapshots, with six alternating rounds per engine on each of the 420 commits. The real module checks use 36 pairs across six distinct projects. The paired median is computed from individual ratios. It can differ from a ratio of medians.

Replaying every candidate also has a cost. Based on the recorded controls and repeats, running each engine separately on the held-out set would require an estimated 510 vs 592 launches. Stopping at the first local loss would reduce this to 490 vs 464. These are modeled process counts assuming the same outcomes and order, not a paired timing. A separate small trusted demo with one fault used ten alternating pairs and a wall-time change of +7.2%.

## Which build was evaluated?

The first correction, `f0c0760`, addresses the single-line issue. In that commit only `case_index.py` and `_probe.py` changed in the engine. Neither planner, fault generator nor held-out label changed. The condition for preserving entry events is false in the CPython 3.12 evaluation guest. The experiment bundle includes both snapshots, a patch, the original hot-loop series and the final series.

Development reran the full plan on the first corrected build. 24/24 ordered choices matched, and 144/144 case/strategy lists matched across all RC4 variants.

Holdout reran the full plan on the first corrected build. 41/41 ordered choices matched, and 246/246 case/strategy lists matched across all RC4 variants.

### Larger modules and negative controls

The first six runtime modules were small. A separate panel selected the largest six passing candidate modules on distinct projects by test count before timing them. 5 completed all four alternating pairs. Across 20 pairs, the median change in the save step was -18.31% and in the ordinary check it was +0.86%. Recorded line visits matched in 16 pairs. These are within-guest timings. No inference about native Windows latency follows.

Adding a comment only, with unchanged AST, produced 0 and 0 plans in the 420-source control. Direct Git CLI choices matched the recorded previews for 442/444 RC3 and 442/444 RC4 cases.

| Module | Tests passed | Save RC3 → RC4 | Check RC3 → RC4 | Identical maps |
| --- | ---: | ---: | ---: | ---: |
| nicoulaj/rainbow | 737 | 16.86 s → 13.36 s | 11.67 s → 11.85 s | 4/4 |
| Kludex/python-multipart | unpaired | incomplete | — | — |
| osantana/prettyconf | 138 | 3.95 s → 4.01 s | 3.38 s → 3.28 s | 4/4 |
| Salamek/cron-descriptor | 96 | 4.36 s → 4.41 s | 3.44 s → 3.50 s | 4/4 |
| westandskif/convtools | 81 | 15.24 s → 12.45 s | 7.83 s → 7.99 s | 0/4 |
| eliben/pycparser | 61 | 10.33 s → 6.45 s | 3.74 s → 3.75 s | 4/4 |

The project bootstrap 95% interval is -36.32% to +1.63% for saving and +0.14% to +1.37% for checking. Most of the saving gains come from rainbow, convtools and pycparser. These few projects do not establish a general speedup.

### A separate large-ID compatibility fix

In Kludex/python-multipart one pytest ID was 10,000,201 bytes. The original supplemental run exceeded a 10 MiB guest file limit. The timing harness then raised an exception when it found no report. The unpaired trial remains excluded from timing. In a diagnostic run default RC3 timed out. The file-only option on RC3, and both options on RC4, reproduced the storage error.

After raising the file limit to 128 MiB and allowing more time and memory, both engines saved and checked the suite. Their output exceeded the actual 64 MiB read limit in `selection`. Turning off the line index was insufficient.

**Commit `ce0c9a3` followed unblinding.** It bounds stored names with a digest based on the complete identifier, adapts old baseline keys after checksum verification and shares the 1,024-character replay threshold. No change to the fault generator or scoring rules. Two names required aliases. All 158 raw test IDs and their mappings were checked. With the 10 MiB file limit restored and a longer diagnostic timeout, the resulting save, check and selection statuses were `SAVED`, `VERIFIED` and `CURRENT`.

| File | Bytes before and after |
| --- | ---: |
| Baseline | 80,327,944 → 327,255  (-99.59%) |
| Save report | 100,149,135 → 148,250  (-99.85%) |
| Check report | 100,149,289 → 148,404  (-99.85%) |

This targeted check does not enter the blind estimates. As before, unusually long targets require a manual module or full-suite run.

## Fresh Git CLI comparison

The primary replay shared identical edits across seven strategies. To check the actual workflow after both compatibility fixes, we independently recreated two local Git commits per snapshot and per version. The command reads the reduced project snapshots, compares tests, discovers targets and replays the full plans. It receives no reference lines or preselected faults. Run both versions serially within each pair, with four concurrent pairs in a six-vCPU offline guest. Alternate version order by case and reverse it in the early-stop series. Time from fresh interpreter invocation until the CLI returns JSON, including Git reads and child runs but excluding fixture preparation. Allow 240 seconds per pytest subprocess under software emulation. These are post hoc measurements with one pair per case per mode.

| Mode | Version | Complete | Losses | Tests launched | Edits injected | Ordered positions and operators match | Same loss decision |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| All candidates | RC3 | 41/41 | 3 | 510 | 142 | 41/41 | 41/41 |
| All candidates | RC4 | 41/41 | 16 | 592 | 144 | 41/41 | 41/41 |
| Stop on loss | RC3 | 41/41 | 3 | 490 | 135 | 41/41 | 41/41 |
| Stop on loss | RC4 | 41/41 | 16 | 464 | 106 | 41/41 | 41/41 |

**All candidates.** CLI medians were 146.30 and 163.95 seconds. The paired median change was +10.09% with a 95% project bootstrap interval of +2.75% to +20.62%. Summed invocation time changed by +14.95%. The 23 pairs with equal launch counts showed a median change of +2.18%.

**Stop on loss.** CLI medians were 148.80 and 150.48 seconds. The paired median change was +5.79% with a 95% project bootstrap interval of +0.27% to +8.95%. Summed invocation time changed by -1.34%. The 24 pairs with equal launch counts showed a median change of +6.54%.

This comparison measures emulated execution under a fixed level of concurrency. Summed process durations are not the elapsed time of the entire parallel job. More actual differences require more confirmation launches. Stopping early can miss additional evidence, including stricter historical matches on later candidates. The experimental witness metric is evaluated separately and is unavailable to a user without known historical labels.

For RC4 on its own, stopping after the first loss reduced launches from 592 to 464 (21.6% fewer). The local loss decision stayed the same on all 41 cases. Across the two distinct timing series, summed RC4 invocation time changed by -15.45%. This compares modes, not versions. On the older development set, xlsx2csv and superstring.py both needed a later candidate to match the historical failure. Use early stop for triage and the full budget for exploring causes.

Of 23 local-loss trials across the two full arms, 19 CLI failure-ID lists matched the independent harness verbatim. All four differences came from nutree. Its nested `tests/pytest.ini` made pytest print the same test relative to `tests/`, while the independent run used `--rootdir=.`. Reconstructing both names from the module path and the same test method reproduces both identifiers. The original scores were left unchanged. Two further apparent mismatches in the summary concern pyconll and lingua-franca. In these cases the CLI reported the historical test, but the failure was not assertion-only. A matched failure ID alone is insufficient.

## Delivery build checks

After the storage correction we repeated the Windows timing design separately. The original series above stays unchanged. Each row compares the same workload using RC3 and the final RC4. The final column compares RC4 to its own file-only mode, with no case line map.

| Workload | RC3 | Delivery | Paired change | 95% interval | vs file only |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hot loop save | 1394.88 ms | 1032.59 ms | -25.77% | -30.50% ~ -24.47% | +4.32% |
| Hot loop check | 975.25 ms | 957.66 ms | -1.25% | -8.18% ~ +5.47% | +2.47% |
| Short tests save | 1357.39 ms | 1428.25 ms | +13.44% | +4.37% ~ +18.91% | +5.52% |
| Short tests check | 1313.95 ms | 1296.85 ms | +2.26% | -9.16% ~ +11.39% | +6.43% |

Ordinary short tests showed more variation than the loop workload. The shipping comparison recorded +13.44% on saving. Median time before and after the pytest portion, taken together, differed by +13.91% as well. In a follow-up, 36 balanced triples used the same project path, randomized version order within blocks and a fresh Python process. Every build recorded all 400 expected caller relationships on every run.

| Delivery compared with | Whole command wall | Process CPU | pytest wall | pytest CPU |
| --- | ---: | ---: | ---: | ---: |
| RC3 | +0.67% | +1.19% | +0.90% | +1.05% |
| Before bounding names | -0.08% | +0.00% | +0.12% | +0.53% |

These are three separate series. None replaces the others. A faster case index on hot loops is not evidence of a uniform benefit on ordinary tests.

Development had 144/144 identical ordered lists of edits and selectors. The omission repeat recovered 27 historical failure IDs. The candidate lists, confirmed IDs, rerun counts, statuses and unchanged controls matched for 24/24 commits.

Holdout had 246/246 identical ordered lists of edits and selectors. The omission repeat recovered 41 historical failure IDs. The candidate lists, confirmed IDs, rerun counts, statuses and unchanged controls matched for 41/41 commits.

The first additional development-set omission check was interrupted by two guest clock stalls. It logged 8 errors. The complete 24-case check was repeated in a fresh guest without changing the algorithm, test order or cases. Both receipts are included. This affected only the supplementary rerun.

| Environment | Passed | Skipped |
| --- | ---: | ---: |
| Windows · Python 3.11.18 · pytest 8.2.2 | 1052 | 8 |
| Windows · Python 3.12.16 · pytest 9.2.0 | 1058 | 2 |
| Windows · Python 3.13.18 · pytest 8.4.2 | 1054 | 6 |
| Windows · Python 3.14.7 · pytest 9.2.0 | 1058 | 2 |
| Linux targeted tests · Python 3.12.16 · pytest 9.2.0 | 76 | 0 |

Windows skips cover unprivileged symlinks and unsupported interpreter or pytest features. Linux includes the two link checks. Four fresh wheel installs exercised a real xdist controller, partial-run verification and the refund example. The packaged VS Code extension, 14 JavaScript tests and four local GitHub Action policy fixtures were checked. The integration checks did not publish any packages.

## Release assessment

**Ready for a v1.3 cut with dynamic replay explicitly experimental.** Keep static review and test-inventory auditing as the everyday workflows. In a reviewed, isolated environment the experimental replay supplies additional repeatable counterexamples. A negative search cannot justify automatic approval. Never expose credentials to a pull request's code.

- First-choice hits rose from 8 to 12. The first four choices still hit 13 reference positions overall. The measured loss gain depends more on fault operators than static reservation. Avoid broad location claims.
- Of 41 held-out cases, 25 produced no observed local loss and 29 had no historical witness under the stricter definition. Omission verification still missed 12 of the 53 historical failures. Keep the full trusted test run for confirmation.
- Synthetic test rollback on real historical controls is distinct from naturally occurring pull requests judged by independent reviewers. The study cannot establish real-world precision or false-positive rates.
- Refresh the baseline with a full invocation in a stable project environment. Preview review targets and opt into execution only after checking the code and dependencies.

[Usage and migration](1.3.md) · [Case studies in Chinese](rc4-cases-zh.md)
