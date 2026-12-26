# 真实提交的定向变异复验 A 组

[阳性记录索引](cases.json)　·　[对照及不确定记录](supplemental.json)　·　[复跑脚本](replay.py)　·　[离线核验](verify.py)

从真实提交中人工挑选疑似取消某项保护的改动，再针对消失的行为设计小故障。没有改写上游测试。用 HEAD 的产品及环境，分别装入父提交和 HEAD 的测试。只取实际执行了变异位置、正常对照有效、变异前后清单一致、旧组失败而新组不失败且两轮失败标识一致的案例。每次在新的临时目录和 pytest 进程中运行。均未使用缓存或选测。

这组有目的地搜寻反例，包含开发时看过的项目。不能据此估计真实发生率、盲测准确率或上游真实缺陷数量。曾先用单个测试类探索，再扩大范围时只保留较大范围记录。对照组保留扩大后消失的反例、在同一改动上换用其他故障的阴性结果和未完成的尝试。这里没有把所有阅读过、因不可比而跳过的历史提交算进样本。

| 样本 | 项目 | 范围 | 旧通过 → 新通过 | 命中的限制 |
|---|---|---|---:|---|
| guid-limits | boltons | test_iterutils.py | 51 → 50 | 合法长度下界 20 |
| parameter-exit | click | 5 个参数来源测试 | 5 → 5 | 非独立调用时的退出处理，仅局部成立 |
| uuid-type | click | test_basic.py | 37 → 47 | UUID 返回对象的精确类型 |
| throw-stop | more-itertools | test_more.py | 481 → 480 | 外部抛入 StopIteration 的行为 |
| generator-size | more-itertools | test_more.py | 528 → 526 | 默认排列长度与没有 len 的迭代器 |
| match-history | python-pathspec | tests | 328 → 327 | 多次命中的模式历史 |
| scan-optimization | python-pathspec | tests | 329 → 328 | 反向提前停止的内部调用次数 |
| bytes-ending | python-pathspec | tests | 289 → 287 | 字节模式尾部 CR、空格和换行的顺序 |
| empty-separators | python-pathspec | tests | 299 → 298 | Windows 上空分隔符序列的含义 |

表中只计通过用例。四个 python-pathspec 快照在当前平台另有每侧 17 或 18 项跳过，详见每份 JSON。scan-optimization 约束执行方式，尚不能说明输出变化。parameter-exit 的扩大实验 [parameter-module](negative/parameter-module.json) 中，完整 test_context.py 每侧 18 条，保留的 test_exit_not_standalone 仍发现同一故障。所以报告 9 条范围内保护差异时，必须同时注明只有 8 条达到整个模块或 tests 目录的范围。

## 重现

在本目录执行 `python verify.py` 只读随附 JSON。重跑需要先按项目名准备本地 Git 仓库，保留索引所列完整提交及父提交，安装对应版本的 pytest。只在确认两个提交、测试环境和依赖都可信后使用 --trust。测试进程拥有当前账户权限。每个输出目录请使用新路径。

```bash
python replay.py REPOS --out fresh --case guid-limits --trust
python replay.py REPOS --out second --case bytes-ending --trust
python replay.py REPOS --out comparison --manifest supplemental.json --case parameter-module --trust
```

REPOS 下目录名为 boltons、click、more-itertools 和 python-pathspec。其他案例按 name 替换 --case。各记录给出目标行、完整提交、GitHub 链接、选择器、变异类型、原始文件及报告摘要。主要环境为 Windows、CPython 3.14.7、pytest 9.2.0。uuid-type 的历史测试在这个环境会因弃用警告升级为错误而无法收集，改用 CPython 3.11.18 和 pytest 8.2.2 才成功，失败记录也已保留。

guid-limits 和 parameter-exit 可直接用标准 boundary、condition 算子复跑。guid-limits 同一行的另一个边界变体双方均放过。其他七项使用 v0.6 的显式产品编辑接口，精确替换规则可见 edits 目录。切换 --strategy adaptive --audit-full 可另作选测与完整复核对照。由于单一测试选择器并非整个仓库，所有结果只在各自的测试范围内成立。
