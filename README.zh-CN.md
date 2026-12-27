# ScopeAudit

[![PyPI version](https://img.shields.io/pypi/v/pytest-scopeaudit)](https://pypi.org/project/pytest-scopeaudit/)
[![Python versions](https://img.shields.io/pypi/pyversions/pytest-scopeaudit)](https://pypi.org/project/pytest-scopeaudit/)
[![Build and test](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/github/license/MemoryXzx/ScopeAudit)](LICENSE)

[English](README.md) · **简体中文** · [AI 编程保护](docs/保护模式.md) · [GitHub Actions](docs/PR审查.md) · [VS Code](vscode/README.md) · [项目配置](docs/项目设置.md)

**测试依然全绿，这次改动却放过了哪些错误？**

ScopeAudit 对比 Git 中两个版本的 Python 测试，找出被删除、放宽或没有真正生效的检查。静态审查在本地完成，无需导入项目、执行测试或调用大模型。

```diff
 def in_budget(cost):
-    return cost <= 80
+    return cost <= 120
```

测试里的 `assert in_budget(total)` 一字未改。ScopeAudit 会指出改动的辅助函数、调用位置，并给出一个反例。**当金额为 81 时，旧检查失败，新检查通过。** 评审者可以据此确认预算上限是否真的变了。

## 从 PyPI 安装，试跑一次

需要 Python 3.11+ 和 Git。建议在新的虚拟环境中执行，无需克隆仓库。

```bash
python -m pip install pytest-scopeaudit
scopeaudit demo --lang zh --out demo-pr
```

打开 **`demo-pr/review.html`**。报告里有两条新增提示，一条是上面的预算上限变化，另一条是列表改用集合比较后放过了重复项。演示使用临时 Git 仓库，不会修改你的项目。示例故意触发了拦截策略，看到报告中的“退出码 1”是预期结果，演示命令本身会成功结束。

> [PyPI 包名](https://pypi.org/project/pytest-scopeaudit/)是 `pytest-scopeaudit`，安装后的命令是 `scopeaudit`。每次运行 `demo` 或导出 PR 报告时，请使用新的输出目录。

## 在 AI 改代码前，先保护已有测试

以下命令需要 1.1。若 PyPI 仍为旧版，请用 `python -m pip install ./pytest_scopeaudit-1.1.0-py3-none-any.whl` 安装本地 wheel，或者在已审查的源码根目录执行 `python -m pip install .`。

```bash
scopeaudit guard start --lang zh
# 让助手完成任务，保存修改后的文件
scopeaudit guard check --out review-task --lang zh
scopeaudit guard prove --lang zh
```

检查的起点包含你已有的未提交改动。第三条命令只生成复验计划，不会运行测试。复核结束后，用 `scopeaudit guard clear` 清除保存在 Git 私有目录的未加密测试和配置快照。详见[操作指南](docs/保护模式.md)和[可选编程助手说明](examples/AGENTS.md.example)。

## 在自己的项目中使用

进入 Git 仓库，按需要选择一条命令。

| 想检查什么 | 命令 |
| --- | --- |
| Python、Git、浅克隆和项目配置 | `scopeaudit doctor --lang zh` |
| 工作区相对 HEAD 的变化，包括未跟踪的测试 | `scopeaudit diff --lang zh` |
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

静态反例只能说明检查条件发生了变化。程序能否产生这个值、需求是否已经调整、其他测试能否抓住同一个错误，还需要进一步确认。

## 接入 GitHub PR 审查

按照 [GitHub Actions 接入指南](docs/PR审查.md)配置工作流。建议先保留默认的提示模式。摘要优先列出触发门禁的条目，可跳转到旧行、新行和辅助函数调用点。适用时还会提供固定提交的静态复验计划命令。Action 无需写权限，不执行项目测试。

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

## 验证测试是否真的失去保护

先用 `scopeaudit prove --auto --base HEAD~1 --lang zh` 预览候选故障和测试范围。它沿有限调用链寻找实现，部分整数断言还会直接生成新旧约束可以区分的返回值。[真实案例和算法说明](docs/automatic.md)展示了为什么主动放宽退出码约束也可能合理。

**以下操作会以当前账户权限执行项目代码。请先阅读[安全说明](SECURITY.md)，只在隔离环境中运行已审查的可信代码。** 不要对陌生 PR 自动执行 `prove --trust`。

```bash
scopeaudit prove --auto --base HEAD~1 --max-mutants 4 --stop-on-loss --compensate --search-limit 2 --trust --lang zh
```

确认第一条局部损失后停止寻找其他故障。需要列举预算内的全部故障时去掉 `--stop-on-loss`。补偿搜索和重复对照会额外启动测试进程。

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

在未参与前期评测的 104 个项目、484 条真实改动上，1.0 和 1.1 均发现 75 条放宽中的 73 条，对 284 条明确非放宽的改动误报 6 条。单个 AI 标注者另有 125 条无法确定。来自另外 41 个项目的 mock 专项新增 4 条命中，但只有 4 条正例。两组分开报告，详见 [1.1 评测](docs/validation-1.1.md)、[1.0 评测](docs/validation.md)和[复现说明](docs/evidence.md)。

在源码目录中，可用 `python -I -S tools/try_pr.py --lang zh --out demo-pr` 运行仅依赖标准库和 Git 的演示。参与开发时用 `python -m pip install -e .` 安装，再执行 `python examples/demo.py` 体验受控动态复验。

[PyPI](https://pypi.org/project/pytest-scopeaudit/) · [GitHub Releases](https://github.com/MemoryXzx/ScopeAudit/releases) · [贡献指南](CONTRIBUTING.md) · [版本记录](CHANGELOG.md) · [MIT 许可证](LICENSE)
