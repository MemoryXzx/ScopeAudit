# 已知阳性与范围变化的定向复查

沿用 [跨工具主实验](../external/README.md) 的解释器、依赖、代码和测量口径。使用 [field_a](../field_a/cases.json) 的两个历史提交对、[field_c](../field_c/cases.json) 的两个测试范围。未修改提交中的测试。每个目标都比较完整方法、pytest-testmon、coverage.py 的动态上下文加行覆盖选择，以及 ScopeAudit adaptive。对同一个故障使用同样的新产品与旧新测试。完整与自适应会重复确认差异，两种外部选择器仅作初筛。

| 场景 | 变异位置 | 完整参照 |
|---|---|---|
| guid-limits | boltons，标准边界变异 | 同一行两个变体，一个旧杀新活，一个均存活 |
| scan-optimization | python-pathspec，定向关闭逆向扫描 | 旧杀新活 |
| stable-merge | python-sortedcontainers，改变稳定合并顺序 | 单模块旧杀新活 |
| wider-merge | 同一合并变体，加上第二个测试模块 | 两侧均发现 |

共三个项目，四个唯一故障，五个故障与测试范围组合。每个组合只比较一轮。对照组是在得知结果后有意选择，不能用于估计一般召回率。尤其 stable-merge 的候选保护差异，随着范围扩大就消失了。它只能按所选模块解释，不代表项目级弱化。

在主实验的相同虚拟环境、项目根目录下复现。repos 目录内应有 boltons、python-pathspec 与 python-sortedcontainers 完整本地 Git 仓库，也可把多个仓库父目录依次列在 --repos 后。只在审查上游版本及依赖后使用 --trust。

```powershell
python -I -B benchmarks/external_extra/compare_positive.py --repos repos --out check-extra --trust
python -I -B benchmarks/external_extra/verify_positive.py --results check-extra --save check-extra-summary.json
```

仅核对随包数据可以直接执行 `python benchmarks/external_extra/verify_positive.py`。输出列依次为方法名、与全量相符的组合数、找回的保护差异数、失败用例摘要完全相同的保护差异数及执行记录数。[汇总表](summary.json) 和 results 下每个运行的原始记录保留初始对照与总耗时。各目标并行运行且验证成本不同，避免仅按秒数排名。

## 结果

四种方法在 5 个组合上的分类完全一致，3 个局部阳性的旧测试失败标识摘要也一致。下表各格为执行记录数和总秒数，包含首次两套正常对照。外部初筛没有运行额外的独立确认。

| 项目用例 | 完整 | testmon | coverage 行选测 | adaptive |
|---|---:|---:|---:|---:|
| guid-limits | 505 / 12.70s | 111 / 8.72s | 303 / 6.87s | 505 / 11.06s |
| scan-optimization | 2772 / 25.55s | 828 / 14.24s | 828 / 13.88s | 2772 / 20.82s |
| stable-merge | 444 / 14.25s | 208 / 12.31s | 122 / 7.74s | 444 / 14.56s |
| wider-merge | 498 / 8.92s | 470 / 19.44s | 278 / 12.59s | 498 / 8.81s |
