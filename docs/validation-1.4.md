# ScopeAudit 1.4 · Evaluation and limits

[1.4.2 regression results and limitations](1.4.2.md) · The study below covers 1.4.0.

[中文](validation-1.4-zh.md) · [Offline recount](evidence.md) · [Release](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.4.0)

We asked whether a test review could ignore a harmless rename while still flagging a removed check. The unit of analysis is one complete test-file pair. **These results do not establish accuracy, precision or recall on ordinary pull requests.** Natural PRs may combine several changes and require a judgment about the specification. The separate human review of 22 PRs is incomplete and contributes no scores here.

## What the tool can infer

Static review compares Python syntax trees, local assignments and selected helper calls. A one-to-one rename with a matching producer can align two observations. When a local is repeatedly assigned, the rename shortcut requires a full body match. Reassigning `ok` between two `assert ok` statements may make each check necessary. Removing one can deserve review.

The analyzer handles a subset of Python and standard unittest assertions under ordinary enabled assertions. Overridden methods, reflection, nested scopes, fixture dispatch and tests split across files can defeat alignment. Keeping an alert for an unclear rewrite is sometimes safer than silently accepting it. An accepted value such as `4` for `total >= 3` is an example of the predicate change. It may be unreachable in the application. A clean report cannot guarantee equivalent behavior.

## Equivalent refactors from Git history

We selected changes independently of detector output using full-file syntax comparisons, restricted transformations, exclusions for ambiguous bindings and checks on the direct parent, Git blobs and file hashes. A negative means the test constraints appear equivalent under those rules with the same fixtures and implementation. It does not label the entire commit. We did not run these repositories or obtain two independent human labels for these negatives.

Both engines compared the same bytes through `compare_contents` with witnesses enabled and no project-specific overrides. Count one alert per file pair if the `review` policy requests review, regardless of finding count. This is the usual Guard policy. The GitHub Action defaults to advisory reporting. Incomplete results remain separate. There were none in these panels.

| Panel | Pairs | 1.4 RC4 | 1.4 RC5 |
| --- | ---: | ---: | ---: |
| Initial freeze across 122 repositories | 142 | 60 | 12 |
| Same pairs after follow-up changes | 142 | 60 | 0 |
| Additional 44 repositories, review policy | 49 | 39 | 5 |
| Same additional pairs, directional policy | 49 | 13 | 2 |

The first screen covered 5,602 local clones. Its 75 development and 67 held-out pairs became regression data once we inspected the results. The additional screen used 462 other clones, excluded earlier project names from these panels and removed duplicate changes. Of 26,890 candidate file pairs, 58 passed the preliminary filters. We excluded four duplicates, four with skip markers or project directives and one unresolved inherited method. This is a targeted sample. We cannot exclude forks or earlier exposure to a repository in unrelated studies.

On the additional set, **34 alerts cleared and none appeared**. The change in alert rate was −69.39 percentage points. A paired repository bootstrap with 5,000 draws gave a descriptive 95% interval of −82 to −56 points. This quantifies variation within this sample only. The following five alerts remained.

| Family | RC4 → RC5 | Examples still flagged |
| --- | ---: | --- |
| Local renames, 27 pairs | 27 → 0 | None in this panel |
| Assertion conversions, 19 pairs | 10 → 3 | [iminuit](https://github.com/scikit-hep/iminuit/commit/fc0242ef7394eaf8bbae28ef01e00d8d6e9f0b08), [NiBabel](https://github.com/nipy/nibabel/commit/2539bcd0dd1227497d0ecf6443dc56e43c3ae938), [Pylint](https://github.com/PyCQA/pylint/commit/1d78b5d5bbf74045799ce5ab2601824639df6ed9) |
| Class helper renames, 3 pairs | 2 → 2 | [MongoEngine](https://github.com/mongoengine/mongoengine/commit/c32b30873049192ca03f8b7993e069497e11b264), [IPython](https://github.com/ipython/ipython/commit/5c2f9e08da0a3c0f3e81ff40933133991bcc77d4) |

These links illustrate limits of the analyzer. They do not identify defects in those projects. The three method renames give little evidence about helper extraction. In a later check, median paired static time on the 49 files rose about 15%. Two passes per engine used reversed order and excluded loading and imports. Background load varied.

## Controlled losses and regression checks

- In 120 eligible real file pairs, we removed one distinct direct check. Both versions flagged all 120 combined changes. Only 62 warnings in each version identified the deleted assertion line. A test move can trigger a report about the whole test. With the refactor removed, the deletion alone triggered 119 and 120 reviews respectively. These are seeded edits, with no guarantee of runtime impact.
- In 81 constructed pairs, each with an equivalent edit and a weakening on a finite input domain, review flagged 79 and 81 weakenings. Both decisions were correct in 35 and 53 pairs. The equivalent edits included 77 distinct inputs, 28 of which still triggered RC5. We used these challenges during development.
- On 124 **previously known** test rollbacks from 95 repositories, review flagged 124 with each version and directional review flagged 122 with each. A signal anywhere in a file counts. This criterion is weaker than attribution to the right line.

## Experimental dynamic verification

The historical cases simulate replacing a later test file with its parent while holding the later implementation fixed. For admission we ran the four earlier/later implementation and test combinations twice. Both matched pairs and the later implementation with earlier tests had to pass. The earlier implementation with later tests had to fail by assertion with stable failing test identities.

In disposable offline Linux guests we alternated RC4 and RC5 order per case, using Python 3.12.16, pytest 9.2.0, the same dependencies within each panel and at most four proposals. The planner received neither the historical product edit nor the failing test IDs. The study used `prove --auto --trace --timeout 240 --max-mutants 4` with explicit trust in that isolated setup. **Never enable trusted execution on an unreviewed PR.** Preview without `--trust` runs no tests.

| Endpoint | RC4 | RC5 |
| --- | ---: | ---: |
| Repeated local loss | 57/124 | 57/124 |
| Also matched a historical failing test in independent assertion-only replay | 50/124 | 50/124 |
| Inconclusive primary run | 21/124 | 21/124 |
| Broader default discovery still showed loss among 57 prior local hits | 29/57 | 29/57 |

A strict match identifies a failing test, not necessarily the original bug. We replayed the union of loss-producing edits in separate processes twice per side. The broader study used an adaptive order, up to three candidates, 30 seconds per invocation and 90 seconds total per case and version. Seven cases only had narrower evidence and one hit the total budget in each arm. The remaining cases cannot all be called compensation. Default discovery in the snapshot can differ from upstream CI.

## Revision history and reproduction

The baseline was [d0acb08](https://github.com/MemoryXzx/ScopeAudit/commit/d0acb085af01540889382af133bee4cf889c592f). The initial RC5 comparison used `674894b`. Follow-up work at `317af7f` and `f7d6aee` addressed repeated writes and helper handling. We opened the additional 49 cases at `f7d6aee`. The literal check at `4e11ef8` changed one synthetic priority and left all additional file decisions unchanged. The final RC5 change at `3eb4e16` handled Windows cleanup. We repeated the 124 primary CLI runs and checked the proposals and outcomes against the original record. Independent fault replay and the 57 broader comparisons belong to the initial paired run. The release promotes this engine with version and documentation changes.

The [validation archive](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.4.0/ScopeAudit-1.4.0-validation.zip) includes case identifiers, selection rules, paired observations and a standard-library recount. It excludes third-party source trees. Recounting observations is different from executing the historical projects, which requires separate dependencies and isolation.
