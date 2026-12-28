# Evidence checks in 1.3.0rc1

[Usage](1.3.md) · [中文使用指南](1.3-使用指南.md) · [Previous evaluation](validation-1.2.md)

These local experiments answer different questions. The examples overlap and should not be pooled into an accuracy estimate.

## Did the final files differ from those used for the tests?

Ten controlled layouts each contained ten affected tests and ten controls. Each test ran against the original inputs, then wrote a replacement with the original modification time restored. The controls changed unrelated files. Layouts covered direct and chained calls, imports inside tests, relative imports, package initialization, conftest, literal data paths, a literal dynamic import, cyclic imports and the test file itself.

A fresh full pytest process failed on the 100 affected cases and passed on the 100 controls. Version 1.2 reported VERIFIED for all ten inventories and did not expose input drift. Version 1.3 reported INCOMPLETE for each affected run and attributed the changes to the expected 100 cases with no extra cases. The unit of attribution was intentionally easy to isolate, with distinct files. Shared test modules can produce wider recommendations.

A separate run saved a complete baseline, applied the same edits, selected a passing anchor alone and then replayed candidates. All 100 failing tests were identified on both replay attempts. The 100 passing controls were not reported as failures. This is a controlled selection experiment. The omitted tests were deliberately excluded.

## Can an independent audit recover a missed failure?

A networkless Alpine Linux VM used Python 3.12.16, pytest 9.2.0 and pytest-testmon at [415aa3d](https://github.com/tarpas/pytest-testmon/commit/415aa3dd74e3d1774fe0533922a62795d7e2342c). Each fixture used a real library module, a small controlled assertion and a seeded early return inserted after the original call. In three projects an additional unrelated test passed. The other three selected no tests. These project names were excluded from the earlier 514-commit panel. They had already been downloaded locally. This is a separate experiment, not an independent blind estimate of naturally occurring bugs.

| Library | Function | Revision | Repeat failure and full-suite agreement |
| --- | --- | --- | --- |
| parsy | line_info_at | ee84a75 | yes |
| ordered-set | OrderedSet.__len__ | 9dfc91c | yes |
| python-json-pointer | escape | ab55f92 | yes |
| immutabledict | immutabledict.__getitem__ | 3c53abc | yes |
| python-lunardate | year_info_to_year_day | cab769b | yes |
| cfgv | validate | 4cf2047 | yes |

The projects' original test suites were not run. These injections are not upstream defects. In a Windows check using the implementation from [pytest-testmon #298](https://github.com/tarpas/pytest-testmon/pull/298), the selector itself selected the failure. ScopeAudit reported FAILED without proposing it as an omission.

## Did automatic fault localization improve?

The same earlier samples and four-pair budget were reused for static previews. No repository code ran during planning.

| Measure | 1.2 | 1.3 RC1 |
|---|---:|---:|
| Any plan in the original 514 commits | 288 | 295 |
| Plan tied to the labeled check | 178 | 183 |
| Tied and no known full snapshot blocker | 143 | 147 |
| Tied on the 79 labeled positive edits | 28 | 28 |
| Tied positives with no known snapshot blocker | 24 | 24 |
| Correct product file in 59 historical cases | 17 | 18 |
| Exact seeded fault line in the same 59 | 4 | 4 |

The previous study used one AI annotator and excluded 153 uncertain edits from precision and recall. The 1.3 comparison measures localization only. The extra five ties do not imply five new confirmed protection losses. In both the two-hop and five-hop diagnostic runs, the candidate pool contained the exact line for only 7 cases. Ranking alone cannot close that gap. The target of 15 exact locations was missed. Automatic mutation replay remains experimental.

## Runtime

Two final Windows rounds each used 12 alternating pairs of fresh Python 3.14 processes. Each version already had its own full baseline and ran 400 unchanged tests across 40 modules with the pytest plugin enabled. Across 24 pairs, the median of the per-pair wall time changes was +6.58%. The two rounds separately yielded +1.28% and +8.30%. The nearest-rank 95th percentile of paired changes was +50.56%. Individual runs were noisy. The 5% median overhead goal was missed. These timings do not cover tracing, replay or large production repositories.

## 中文结论

本轮新增的是文件版本证据和漏选补验。每次测试运行的证据与断言强度分开报告。100 个改写项和 100 个对照来自 10 种模板，6 个真实库也使用了人工注入，不能推算真实项目的检出率。历史弱化正例的候选覆盖仍是 28/79。精确故障定位和稳定性能仍需改进。
