# ScopeAudit 1.2 evaluation

[Usage](1.2.md) · [中文指南](1.2-使用指南.md) · [1.1 evidence](validation-1.1.md) · [Reproduction](evidence.md)

**At the same four-pair budget, 1.2 reached more edited checks. Static recall stayed the same on new projects.** This page reports experiments on 1.2.0rc1, preserved under their original version. The 1.2.0 release retains that analysis engine. A proposed fault, an exact target match and a repeated loss of protection answer different questions.

## Held-out changes

The study sampled 514 distinct historical commits in 121 repositories. The collection excluded earlier local project names, observed overlaps in Git history and previous sampled head IDs. Repository histories were capped at 1,500 commits. Full projects were drawn in a deterministic hash order until at least 512 edits were present. Neither public histories nor short names can guarantee independence across all forks.

One AI annotator judged anonymized checks without explicit project names or detector results. We fixed the protocol, samples, source hashes and then labels locally before prediction. This was an internal holdout with no independent human adjudication or external preregistration. Both versions inspected the same pre-change and post-change files. Only findings at the reference test and edit were scored.

| Target-level measure | 1.1 | 1.2 RC1 |
|---|---:|---:|
| Recall | 73/79 (92.41%) | 73/79 (92.41%) |
| Recall excluding direct deletions | 40/45 (88.89%) | 40/45 (88.89%) |
| Precision | 73/76 (96.05%) | 73/76 (96.05%) |
| False-positive rate | 3/282 (1.06%) | 3/282 (1.06%) |
| Uncertain labels, excluded | 153/514 | 153/514 |
| Alerts among uncertain edits | 5 | 5 |
| Recall with previous and repeated text removed | 72/78 | 72/78 |

The six misses and three false alerts remain. Uncertain labels refer to insufficient evidence in an anonymized pair. They are not measured detector failures. The earlier 125/484 figure had the same meaning. No classifier accuracy or coverage for CI, general production changes or agent authorship is inferred here.

Subsequent fixes used controlled examples and a development case. A final full-file replay preserved all 514 decisions and non-timing fields. Across 2,569 earlier panel entries, including development samples, two target outcomes changed. One pexpect false positive was removed and one s3fs widening involving a qualified exception was recovered. Older panels may overlap.

## What did the planner actually find?

At most four fault/scope pairs per commit. A tied plan has evidence at the labeled test and old or new line. It can still select an unrelated fault, miss the executed branch, fail to import the package or lack an essential fixture. A broader “any plan” count includes proposals for other changes in the same commit.

| Set | Any plan 1.1 → 1.2 | Tied 1.1 → 1.2 | Tied with no known full-snapshot blocker in 1.2 | Additional ties clearing a Python-only preflight |
|---|---:|---:|---:|---:|
| Prior 104 selected commits | 37 → 59 | 26 → 43 | 33 | 6 |
| Prior 75 labeled widenings | 21 → 44 | 15 → 37 | 23 | 7 |
| New 514 commits | 202 → 288 | 127 → 178 | 143 | 23 |
| New 79 labeled widenings | 25 → 38 | 19 → 28 | 24 | 3 |

Each positive subset overlaps its larger study. The older 104 and 75 panels share eight commits. The combined totals must not be added. The new 79 are a subset of 514. For the new positives, tied coverage went from 24.05% to 35.44% (+11.39 percentage points). Without known full-snapshot obstacles, 24/79 remained, compared with 19/79 on the prior full planner. The restricted comparison required identical selected proposals. It drops undeclared data and cannot establish that tests would behave equivalently.

The number of refused previews on the 514 fell from 122 to 3. Large or special trees can now be indexed without becoming executable snapshots. One of the 143 full-preflight ties had a truncated search. An older 59-case panel with seeded mutation locations provides a stricter check. The correct file was selected in 15 → 17 cases and the exact file and line in only 3 → 4 cases. Automatic targeting remains experimental.

## Two actual Git histories

**[pudo/dataset](https://github.com/pudo/dataset/commit/9d7df2b6d2f225ad4635201722727f9c5e99858b).** We selected this case for execution after looking at planner results. This case illustrates feasibility, not a blind dynamic success rate. The test used to require an exact one-element table list. The replacement only requires that `weather` be present. On the same head implementation, use one fault and the same changed test. Version 1.1 resolved no supported target. Version 1.2 followed a pytest fixture and a factory to the `Database.tables` property and duplicated the first table name at line 205.

| Scope on historical head `9d7df2b` | Clean before and after | Fault with old tests | Fault with new tests |
|---|---|---|---|
| Edited case | 1 pass each | 1 failure | 1 pass |
| Whole file | 16 pass each | 15 pass, 1 failure | 16 pass |
| Entire test directory | 59 pass each | 58 pass, 1 failure | 59 pass |

The planner ran the first scope. A second experiment reused the same pinned edit across the file and directory. Each comparison repeated clean and mutated runs. The failure was `test_tables` on both attempts. No other test in that SQLite configuration caught the fault.

We separately checked [a later checkout at db592cc](https://github.com/pudo/dataset/blob/db592cc041014762bba55fd544e982170831f227/test/test_database.py#L23). The test blob matched the default branch when checked. The local patch evaluates the table list once and requires one occurrence of `weather`. Other tables remain legal. Clean runs passed 61 tests with either suite. With duplication at the updated property line 233, all 61 original tests passed. The proposed test failed and the other 60 passed, twice. This is a gain in sampled protection. No faulty library behavior was observed without injection. No PR was submitted. Both checkouts used CPython 3.12.16, pytest 9.2.0, SQLAlchemy 2.0.41, Alembic 1.15.2 and SQLite 3.49.2 in a disposable Linux VM without a network adapter.

**[pexpect/ptyprocess](https://github.com/pexpect/ptyprocess/commit/7bb9ac0357daf7ba44c85396f0e0adc302fce3b3).** This known portability change accepts an arbitrary nonzero exit status instead of exactly 1. With a single pair, 1.1 and untraced 1.2 first chose line 668, which the test did not reach. An early tracing attempt selected the constructor's return and both tests passed. After separating setup from the output producer, two additional clean observations prioritized `PtyProcess.wait` line 651. Substituting 2 for 1 gave a confirmed loss. The fix used this example for development. Version 1.1 could already find the same loss with two pairs. The trade-off may be intentional.

## Controlled checks

Ten predicate templates crossed with ten access patterns produced 100 deterministic tests of a predefined first line **and** operator. 1.1 selected 3/100, the initial candidate 89/100 and the revised candidate 100/100. The initial misses involved a sorted literal and an exception raised by a property. These fixtures were developed alongside the operators and favor the new implementation. Ten direct cases were executed. In 1.2 all ten detected the inserted fault twice. Reusing the identical fault with a second test retaining the original requirement eliminated all ten apparent losses. There is no claim that all 100 were executed.

A controlled panel used 20 previously reviewed open-source functions, controlled test edits and five controls. Each mode had a four-pair budget and stopped after a repeatable loss. In the first two rounds the average total times for 1.1, serial 1.2 and parallel 1.2 were 99.69, 102.66 and 57.90 seconds. A second, four-arm run used the packaged RC engine. The table shows averages for two rounds run in opposite order on one Windows machine with Python 3.14.7 and pytest 9.2.0.

| Mode | Seconds per 25 cases | Processes per round | Reproduced / 20 | Inconclusive controls / 5 |
| --- | ---: | ---: | ---: | ---: |
| 1.1 | 111.97 | 208 | 19 | 1 |
| 1.2 serial | 119.99 | 220 | 20 | 3 |
| 1.2 parallel | 66.67 | 220 | 20 | 3 |
| 1.2 parallel with tracing | 91.56 | 262 | 20 | 1 |

No control was reported as a loss. Serial and parallel 1.2 produced the same decisions and selected fault IDs. Wall time fell by 40.5% in parallel compared with 1.1, while serial 1.2 took 7.2% longer. The versions can choose different faults. Background load varied. These measurements do not predict the speed of other projects.

The separate [pytest-gremlins comparison](https://pytest-gremlins.readthedocs.io/en/stable/architecture/mutation-switching/) used just two identical comparison substitutions and two test suites, four rounds under Python 3.12.16 and pytest 9.2.0. Gremlins 1.19.0 was invoked once per suite. ScopeAudit checked old/new outcomes, repeating differential trials. All identified the same one-sided failure and one shared kill. Median times were 10.13 s for the two Gremlins invocations and 4.09, 3.74 and 1.83 s for the paired 1.1, 1.2 serial and 1.2 parallel arms. The tools answer different questions, startup dominates this miniature case and the numbers cannot predict large-suite speed or establish an advantage over mutation switching.

## 中文结论

- 121 个新项目、514 条历史改动，两个版本静态召回均为 92.41%，精确率均为 96.05%。153 条匿名改动信息不足，未进入分母。单一 AI 标注，有人为抽样和上下文限制。
- 新项目的 79 条正例中，与指定检查位置相关的候选从 19 条增到 28 条。其中 24 条没有已知完整快照障碍。对照历史 75 条正例，关联计划 15 → 37，完整预检通过 23 条。能提出相关试验不能当作找到精确故障或成功执行。
- 真实案例中，`dataset` 的 59 条历史测试仍漏过重复表名。后来版本的 61 条测试也漏过它。本地最小补丁使一条测试稳定拦截故障，正常时仍全部通过。仅验证 SQLite 环境，未证明线上存在缺陷。`ptyprocess` 是用来改进追踪器的开发案例。
- 目前最有价值的能力是把一些静态线索变成可以重复、扩大范围并尝试修复的测试证据。定位到已知故障行仍是主要短板。动态功能只适用于可信且隔离的环境。
