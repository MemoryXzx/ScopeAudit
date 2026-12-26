# C 组　同一个故障的两种测试范围

安装 CPython 3.14.7、pytest 9.2.0、freezegun 1.5.5、python-dateutil 4.0.0、pytz 2026.6 和 humanize 3.13.1。humanize 使用安装版本提供的发行元数据，实际被测模块必须来自父子对的新提交。检查器核验本地目标文件确实被加载且变异行有执行记录。用 [清单](cases.json) 中的 Git 地址准备 python-sortedcontainers 和 humanize 两个完整仓库。审查变体与提交后，在项目根目录运行下列命令。

```bash
python benchmarks/field_c/run.py repos --trust --out new-results
```

每项运行 adaptive 并额外使用完整审计。也可加 `--case drop-reference` 只执行单项。每个 Git 提交的测试文件均保留原文。

- [稳定排序](results/stable-merge.json) 中将新批次前插，排序键相等时会改变相同键的相对顺序。旧版取负排序模块的 56 条中有一条能发现，新版 55 条均放过。
- [扩大范围](results/wider-merge.json) 加入按余数分组的模块，旧侧 125 条、新侧 124 条，两边均能发现。它使用同一个提交和故障，不能重复计入。
- [参照时间](results/drop-reference.json) 中忽略 naturaldelta 的 when 参数。旧侧 263 条里两条能发现，新侧 257 条均放过。上游正在弃用该参数。

以上结论仅限各自测试选择器。排序案例说明了为什么一条局部证据还要扩大范围复核。
