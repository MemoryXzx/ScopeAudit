# ScopeAudit

[![PyPI version](https://img.shields.io/pypi/v/pytest-scopeaudit?label=PyPI)](https://pypi.org/project/pytest-scopeaudit/)
[![Python versions](https://img.shields.io/pypi/pyversions/pytest-scopeaudit)](https://pypi.org/project/pytest-scopeaudit/)
[![Build and test](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/github/license/MemoryXzx/ScopeAudit)](LICENSE)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25903785.svg)](https://doi.org/10.5281/zenodo.25903785)

[English](README.md) · **简体中文** · [AI 编程保护](docs/保护模式.md) · [GitHub Actions](docs/PR审查.md) · [VS Code](vscode/README.md) · [项目配置](docs/项目设置.md)

**测试全绿，哪些错误却已经拦不住了？**

ScopeAudit 对比修改前后的 Python 测试，找出被删除、放宽或失效的检查。**1.4 的两项正式核心功能是静态测试弱化检测和 AI 编程保护。** 两者都在本地完成，不导入被审查的项目，不运行其测试，也不向模型发送代码。

```diff
 def test_order():
-    before = fetch()
-    assert before["total"] == 3
-    assert before["paid"] is True
+    after = fetch()
+    assert after["total"] >= 3
+    assert after["paid"] is True
```

金额为 **4** 的订单现在也能通过。ScopeAudit 只提示金额约束放宽，不会把付款状态的检查误报为删除。如果只改变量名，这个例子不会报警。

**动态验证仍为实验性功能。** 静态报告提供复核线索。需求变更或其他测试的补偿，都可能影响最终判断。

> **1.4.2 更新。** 两条相同断言之间，如果测试通过别名改写了对象，删掉第一条可能让错误通过。本版能追踪更多这类写入，也能识别更多等价重构。[示例与已知局限](docs/1.4.2.md#中文)

## 从 PyPI 安装并体验

准备好 Python 3.11 或更高版本和 Git。[PyPI 包名](https://pypi.org/project/pytest-scopeaudit/1.4.2/)是 `pytest-scopeaudit`，安装后的命令是 `scopeaudit`。建议在独立环境中运行。

**安装选择**　静态审查和 AI Guard 无需第三方 Python 运行依赖。如需 pytest 插件或可信复验，请安装 `python -m pip install --upgrade "pytest-scopeaudit[pytest]"`。已有兼容 pytest 的环境可直接使用插件。

```bash
python -m pip install --upgrade pytest-scopeaudit
scopeaudit --version
scopeaudit demo --lang zh --out demo-pr
```

打开 **`demo-pr/review.html`**，查看辅助函数、调用位置和一条漏掉重复元素的断言。演示使用临时 Git 仓库，刻意触发两条提示。每次运行请选择新的输出目录。

[1.4.2 版本说明](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.4.2) · [离线文档](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.4.2/ScopeAudit-1.4.2-docs.zip) · [VS Code 扩展](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.4.2/ScopeAudit-1.4.2.vsix) · [评测与限制](docs/validation-1.4-zh.md)

## 在 AI 改代码前保护现有测试

即使手头已有未提交的测试修改，也可以用当前已保存的文件作为起点。先保存文件，然后在 Git 根目录执行以下命令。

```bash
scopeaudit guard start --lang zh
# 让助手完成任务，再次保存文件
scopeaudit guard check --out review-task --lang zh
```

打开 `review-task/review.html`。默认策略下，返回 1 表示需要复核，返回 2 表示检查未完成或输入有误。工具保留工作文件和 Git 暂存区。复核结束后，用 `scopeaudit guard clear` 清除保存在本地 Git 目录的未加密测试和配置快照。

详见[保护模式指南](docs/保护模式.md)和[可选的编程助手任务说明](examples/AGENTS.md.example)。额外的[自动化动态验证](docs/automatic.md)属于**实验性功能**。

1.4 能识别部分局部变量改名、Python 与 unittest 之间的等价断言转换，以及同文件的简单辅助函数提取。它还能区分变量重新赋值前后的重复检查，提示只被引用却没有调用的辅助函数。自定义方法、嵌套作用域和测试拆分仍需人工判断。

## 在自己的项目中使用

进入 Git 仓库，按需要选择一条命令。

| 想检查什么 | 命令 |
| --- | --- |
| Python、Git、浅克隆和项目配置 | `scopeaudit doctor --lang zh` |
| 工作区相对 HEAD 的变化，包括未跟踪的测试 | `scopeaudit diff --lang zh` |
| 按已提交策略检查本次提交 | `scopeaudit gate --lang zh` |
| 即将提交的暂存区改动 | `scopeaudit diff --staged --lang zh` |
| 当前提交中已经存在的无效断言 | `scopeaudit diff --snapshot --head HEAD --lang zh` |
| 当前分支已提交的改动 | `scopeaudit pr --base origin/main --out review-pr --lang zh` |
| 为什么生成器断言会被标记 | `scopeaudit rules generator_assert --lang zh` |

使用 `pr` 时，把 `origin/main` 换成实际的目标分支，并确保本地历史足够找到共同祖先。和 GitHub Action 一样，`pr` 读取目标提交中的审查策略。加上 `--repository OWNER/REPO`，即可从报告跳到 GitHub 对应的代码行。

报告目录里有便于阅读的 HTML、便于分享的 Markdown、供脚本读取的 JSON 和供分析工具使用的 SARIF。终端需要机器可读输出时加 `--json`。静态审查默认使用英文，可在项目配置中设置 `lang = "zh"`。

![ScopeAudit 中文报告，显示两条新增提示、一条已知问题和一条已忽略问题，并标出辅助函数、调用位置和反例 81。](docs/review-zh.png)

## 哪些改动值得复核？

| 测试怎么改了 | 可能放过什么 |
| --- | --- |
| `m.assert_called_once_with(7)` 改成 `m.assert_any_call(7)` | 以 7 调用两次，或最后一次传入其他参数 |
| 用 `except AssertionError: pass` 包住断言 | 断言失败却被吞掉，测试仍然通过 |
| `assert items == ["book", "pen"]` 改为 `assert set(items) == {"book", "pen"}` | 多返回一本书，或商品顺序颠倒 |
| `assert all(valid(x) for x in rows)` 改为 `assert (valid(x) for x in rows)` | 行数据无效，断言却只检查生成器对象本身 |
| `assert actual == expected` 改为 `actual == expected` | 返回值错误，比较结果却被直接丢弃 |

可以看看 [Faker 中的生成器断言](https://github.com/joke2k/faker/blob/a96131c9f9cec3be92b137505c0a7fc70bc06fb7/tests/providers/test_lorem.py#L862-L864)和[修复提案 #2651](https://github.com/joke2k/faker/pull/2651)。另一个例子来自 [msgspec 的编解码测试](https://github.com/msgspec/msgspec/blob/9cda16ed7147b43a64a53aafd9920ef39dec64e8/tests/unit/test_msgpack.py#L264-L269)。这个用例除了漏写 `assert`，还把预期的字典写成了集合。直接补上 `assert` 就会暴露预期值本身的问题。

还会提示预期快照更新、新增消音注释、测试命令后接 `|| true`、相等方法和部分访问控制变化。特殊处理可能有合理用途，需结合业务复核。

静态反例只能说明检查条件发生了变化。程序能否产生这个值、需求是否已经调整、其他测试能否抓住同一个错误，还需要进一步确认。

## 接入 GitHub PR 审查

按[中文接入指南](docs/PR审查.md)配置工作流，或直接复制已固定到[1.4.2 的 Action 源码提交](https://github.com/MemoryXzx/ScopeAudit/commit/059f5fb6a46cd8d93503d9164bedfc86377bf3ac)的 [1.4.2 Action 示例](docs/actions.md#install-the-action-in-another-repository)。建议先保留提示模式。摘要会列出新旧行、调用位置及可用的静态复验计划。Action 仅需要读取权限，不运行项目测试。发布评论是单独的可选操作。

| `fail_on` 策略 | 什么情况下返回 1 |
| --- | --- |
| `never`（默认） | 普通提示不拦截 |
| `directional` | 发现可能的约束放宽，或仍需优先复核的高风险改动 |
| `high` | 存在未抵扣的高优先级原始提示 |
| `review` | 报告状态为 `REVIEW`，包括部分无法判断方向的改写 |

完整扫描满足策略时返回 0。即使在提示模式下，输入错误或扫描不完整也会返回 2。启用团队门槛前，可以先在本地试用 `scopeaudit diff --staged --fail-on directional`。

<details>
<summary>老项目已有不少历史问题，如何只关注新增项？</summary>

执行 `scopeaudit init` 创建 `scopeaudit.toml`，或在 `pyproject.toml` 中配置 `[tool.scopeaudit]`。独立配置文件优先。

1. 运行 `scopeaudit diff --snapshot --head HEAD --out reports`，检查已有问题，先修复明显错误并提交。
2. 确认其余问题均可接受后，执行 `scopeaudit baseline create`。审查并提交生成的 `scopeaudit-baseline.json` 和配置文件。
3. 后续提交用 `scopeaudit baseline check` 复查。已接受的快照问题不会抵扣 PR 中新出现的差异。

详见[项目设置与已知问题基线](docs/项目设置.md)。

</details>

## 核对增量选测是否漏跑

一次测试全绿之后，还可以追问两件事。运行时读到的代码与现在磁盘上的版本一致吗？增量选测跳过的用例里，有没有曾经执行到这次改动的那一行？

在**可信项目**中安装好测试依赖。先用新名称保存一次完整通过的测试，再修改实现，在同一环境里核对下一次运行。

```bash
python -m pytest --scope-save=unit
python -m pytest --scope-check=unit --scope-html --scope-lang zh
scopeaudit selection explain --baseline unit --lang zh
```

第二条命令可以加上平时使用的选测参数。插件保留 pytest 的退出码，HTML 报告保存在 `.scopeaudit/reports/`。

| 看到的状态 | 下一步 |
| --- | --- |
| `DRIFT` 或 `STALE` | 观测到的输入在测试期间或结束后发生了变化。用当前文件重跑。 |
| `PARTIAL` 或 `REVIEW` | 查看漏跑的测试和它们曾执行过的行。用 `scopeaudit selection verify --baseline unit --lang zh` 预览补跑队列。 |
| `CURRENT` | 已观测的证据仍然有效。还需要单独复核断言本身。 |

[1.3 使用指南](docs/1.3-使用指南.md)介绍了行级排序、本地 xdist、数据文件、编程助手的证据检查和只读 MCP 工具 `scopeaudit_selection`。升级后建议另存一次完整基线以记录行级证据。这里的运行基线和用于接受已知静态告警的基线分别管理。

用 `scopeaudit selection verify --baseline unit --budget-ms 2000 --lang zh` 预览补跑队列。预算依据历史用例耗时估算，不含进程启动和收集开销。

## 自动化动态验证（实验性功能）

> **动态验证仍为实验性功能。** 日常 PR 审查建议使用静态模式。选测补跑和成对故障复验均需显式信任。GitHub Action 不会运行项目测试。

用 `scopeaudit doctor --replay --lang zh` 诊断依赖。可信复验的总时间预算默认 300 秒，`--project-limit 1` 会在条件允许时请求一次扩大范围验证。

根据场景任选一条命令预览计划。第一条使用任务开始时保存的快照，第二条比较两个提交。

```bash
scopeaudit guard prove --lang zh
scopeaudit prove --auto --trace --base HEAD~1 --head HEAD --lang zh
```

[1.3 指南](docs/1.3-使用指南.md)介绍了测试数据、调用图、两侧覆盖差异和静态候选预留。预览不会运行项目测试。可信执行时，实际调用路径可能改变候选清单。

看到 `PLANNED` 表示已选出候选故障和测试，实际执行次数仍为零。请先查看目标、测试范围和未覆盖的提示。

<details>
<summary>仅在可信项目上运行实验性复验</summary>

加入 `--trust` 会以当前账户权限执行项目代码。请先审查两侧测试、实现和依赖，再在隔离环境中操作。切勿为陌生 PR 自动启用。请阅读[安全说明](SECURITY.md)。

```bash
scopeaudit prove --auto --trace --base HEAD~1 --head HEAD --max-mutants 4 --stop-on-loss --compensate --search-limit 2 --trust --lang zh
```

`LOSS` 表示在同一份实现上，所选故障连续两次被旧测试拦截、新测试放过。仍可能有其他用例提供保护。加上 `--stop-on-loss` 后，确认首条损失就停止寻找其他故障。补偿搜索可能执行额外测试模块。

详见[自动复验算法和真实的跨平台兼容性案例](docs/automatic.md)。

</details>

## 其他验证方式

<details>
<summary>原本应该运行的 pytest 用例，这次都跑了吗？</summary>

PyPI 安装包包含 pytest 插件。先在完整测试通过后保存清单，再用相同范围复查。

```bash
python -m pytest tests --scope-save=unit-main
python -m pytest tests --scope-check=unit-main --scope-html --scope-lang zh
```

这份执行清单与静态问题基线分开保存。

</details>

<details>
<summary>一条测试放过了错误，其他测试还能抓住它吗？</summary>

实验性的 `prove` 命令让新旧测试面对同一版产品代码和同一个人工故障。请将下面的产品文件、行号和测试路径替换成实际目标。

```bash
scopeaudit prove --base HEAD~1 --head HEAD --target grade.py:2 --select tests/test_grade.py --compensate --search-limit 3 --trust --out reports --lang zh
```

补偿搜索可能执行初始范围之外的测试。局部保护损失 `LOSS` 返回 1，即使找到了补偿测试也保留这个结论。`NO_LOSS_OBSERVED` 返回 0，仅表示本次未观察到损失。证据不足 `INCONCLUSIVE` 返回 2。有限搜索不能排除还有其他测试提供保护。

</details>

## 评测与开发

在 [126 对真实测试文件的定向回归对照](docs/1.4.2.md#中文)中，1.4.2 对原标注的 21 个弱化风险文件均有提示，对 5 个等价重构提示了 1 个。另有 69 个方向不确定的文件，后续暂判等价的 6 个仍全部触发提示。这些小样本参与了开发，不能推算日常 PR 的准确率。跨文件夹具、接口迁移和条件执行仍可能引起误报或漏报。

[方法、样本与局限](docs/validation-1.4-zh.md) · [离线复算](docs/evidence.md)

在源码目录中，可用 `python -I -S tools/try_pr.py --lang zh --out demo-pr` 运行仅依赖标准库和 Git 的演示。参与开发时用 `python -m pip install -e ".[pytest]"` 安装，再执行 `python examples/demo.py` 体验受控的实验性动态复验。

遇到误报或漏报？[提交最小复现](https://github.com/MemoryXzx/ScopeAudit/issues/new?template=incorrect-result.md)，请只提供脱敏后的前后测试和命令。

## 引用 ScopeAudit

如果在研究中使用了 ScopeAudit，请引用所用版本。作者和版本信息见 [CITATION.cff](CITATION.cff)。

<!-- scopeaudit-citation:start -->
Xu, Z. (2027). *ScopeAudit* (Version 1.4.2) [Computer software]. Zenodo. [https://doi.org/10.5281/zenodo.25903785](https://doi.org/10.5281/zenodo.25903785)
<!-- scopeaudit-citation:end -->

如果引用整个项目，可使用[全版本 DOI](https://doi.org/10.5281/zenodo.25783891)，它会指向最新归档版本。

[PyPI](https://pypi.org/project/pytest-scopeaudit/) · [GitHub Releases](https://github.com/MemoryXzx/ScopeAudit/releases) · [贡献指南](CONTRIBUTING.md) · [版本记录](CHANGELOG.md) · [MIT 许可证](LICENSE)
