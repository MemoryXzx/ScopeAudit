# ScopeAudit

**一条测试被删了，别的测试还抓得住同一个错误吗？**

ScopeAudit 0.9.0 是一个本地 Python 测试审查工具。它能核对 pytest 的执行范围，分析 Git 中的断言变更，并用相同的人工故障比较两版测试。确认局部损失后，可以自动查找其他能抓住该错误的用例。

[0.9 使用与实测](docs/实验0.9.md) · [0.9 看板](docs/实测0.9.html) · [0.8 历史对照](docs/实验0.8.md) · [English](README.en.md) · [快速上手](docs/使用指南0.7.md) · [GitHub Actions](docs/持续集成0.7.md) · [VS Code](vscode/README.md) · [实测报告](docs/实验0.7.md) · [演示与面试](docs/项目展示0.7.md) · [安全说明](SECURITY.md)

## 0.9 常用操作

- `python -m scopeaudit diff` 默认显示方向判断，包括带共同项的数值偏移、时间单位、空白归一化和字段存在性替换。加 `--witness` 可以进一步搜索有限取值反例。需要按方向设置退出码时用 `diff --fail-on-directional`。
- `python -m scopeaudit diff --file tests/test_example.py` 只审查当前文件，适合反复保存调试。合并前去掉 `--file`，复查跨文件迁移和其他改动。路径从 Git 根目录算起。非标准测试目录可加 `--test-root qa`。
- VS Code 中可搜索全部提示、切换优先项、在修改文件上打开新旧差异。静态分析进程空闲 45 秒后退出，内容相同的测试文件可以复用内存中的检查摘要。动态复验仍须明确授权。
- `python -m scopeaudit diff --snapshot --head HEAD --out reports` 可对单个提交检查非空元组、生成器断言、未使用的比较以及部分忘记调用的 mock 断言。只读 Git 对象，不运行上游代码。快照模式用于寻找需要人工检查的现有问题，不判断某次修改造成了退化。
- `REVIEW`、原始高优先级提示、方向优先级含义不同。方向优先级聚焦断言放宽，保留替换、收紧和不确定的原始线索供复查。支持的局部模型不推断完整业务语义。

## 三分钟体验

需要 Git 和 Python 3.11–3.14。源码安装使用 `python -m pip install -e .`，完整离线包也可直接在 Windows 上双击 `demo.cmd`。演示使用独立临时仓库，保留用户项目不变。

```bash
python examples/demo.py
```

打开生成目录中的 `10-compensation.html`。及格线从大于等于 60 变成严格大于 60 时，改用 61 分的主测试放过了错误。奖学金模块仍测试 60 分，ScopeAudit 会单独复跑该用例，再扩大范围核实。

## 用在你的项目里

```bash
python -m scopeaudit diff --base HEAD --witness --out reports
python -m scopeaudit diff --staged --witness
python -m pytest tests --scope-save=unit-main
python -m pytest tests --scope-check=unit-main --scope-html
```

静态审查不会导入被检查的项目。pytest 命令会照常执行测试。请选择你已审查的代码。

```bash
python -m scopeaudit prove --base HEAD~1 --head HEAD --target grade.py:2 --select tests/test_grade.py --compensate --search-limit 3 --trust --out reports
```

最后一条假设目标文件有对应的可变异表达式。**仅对可信提交、测试、依赖及故障说明使用 --trust**。实际执行包括起始范围外的候选测试，拥有当前账户权限。不要用未审查的 PR 做动态运行。可以用 `--search-root tests/unit` 限制候选，或直接去掉 `--compensate`。

## 如何读结果

| 结果 | 含义 |
|---|---|
| `REVIEW` | 静态线索值得人工审查 |
| `LOSS` | 在指定范围中，旧测试连续发现同一故障，新测试连续放过 |
| `COMPENSATED` | 独立候选可发现故障，扩大后的两侧均可重复发现故障 |
| `NO_WITNESS_IN_BUDGET` | 预算用完，尚未找到通过复核的候选 |
| `INCONCLUSIVE` | 执行、清单或证据有问题，不能据此放行 |

局部 LOSS 仍返回退出码 1，补偿解释另列。发现其他检查不表示删除安全，也不能推断原行为一定符合规格。未找到补偿不等于全项目失去保护。选测与历史复用只作加速，重要结论可加 `--audit-full` 做额外完整复核。

## 接入方式

- [仓库根目录 Action](action.yml) 只读 Git，对 PR 输出注释、任务摘要和离线报告。可按高优先级或方向规则设置退出策略。
- VS Code 提供工作区、暂存区和分支审查、旧代码跳转与经确认的动态复验。静态模式不需要安装 pytest。
- [补偿搜索实现](src/scopeaudit/compensation.py) 结合反向导入、测试体与名字相似度、目标符号和变更信息排序，单独重放候选后再核实扩大范围。
- 项目仍处于预览阶段。建议先以提示模式试用，核对误报、漏报、运行开销和平台差异后再设置团队门槛。
