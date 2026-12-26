# ScopeAudit 1.0

**测试仍然全绿，这个 PR 还抓得住原来的错误吗？**

ScopeAudit 在本地比较两版 Python 测试。例如，辅助函数把 `cost <= 80` 改为 `cost <= 120`，即便测试调用一字未改，也可以在定义处提示复核，并给出 `81` 这个条件反例。静态判断只说明检查可能放宽。对可信项目，还能让新旧测试面对同一个人工故障，复跑确认后再寻找其他能抓住它的用例。

[配置和已知问题](docs/项目设置.md) · [GitHub PR 审查](docs/PR审查.md) · [1.0 实测](docs/validation.md) · [RC 历史实验](docs/验证RC1.md) · [VS Code](vscode/README.md) · [安全边界](SECURITY.md) · [发布准备](docs/发布清单.md) · [English](README.md)

## 一分钟看懂报告

解压后在目录中运行下列命令。只需要 Git 和 Python 3.11 以上版本，无需网络、账号或安装依赖。

```bash
python -I -S tools/try_pr.py --lang zh --out demo-pr
```

打开 `demo-pr/review.html`。示例在临时 Git 仓库里模拟一次改动，应该看到 2 项新增、1 项已知、1 项已忽略。示例故意触发方向审查，演示脚本成功时返回 0。它不修改你的项目。重复演示请换一个输出目录。

![本地演示生成的中文报告](docs/review-zh.png)

## 接入仓库

在独立环境里从源码安装 `python -m pip install -e .`。进入目标 Git 仓库后，可先运行下面四条命令。静态分析不导入项目、不运行测试、不调用远端模型。

```bash
scopeaudit init
scopeaudit config --json
scopeaudit diff --snapshot --head HEAD --out reports
scopeaudit diff --staged --witness --out reports
```

先检查快照中的老问题。确认可以接受后，用 `scopeaudit baseline create` 记录当前 HEAD，再把 `scopeaudit.toml` 和 `scopeaudit-baseline.json` 纳入代码审查。`scopeaudit baseline check` 可复查，`scopeaudit diff --no-baseline` 可显示当前差异中的全部未忽略提示。

- `scopeaudit diff` 比较 HEAD 与工作区，`--file tests/test_example.py` 收窄到单文件。提交前再完整检查跨文件变化。
- `scopeaudit diff --base main --head HEAD --merge-base` 检查本分支改动。使用 `scopeaudit pr --base origin/main --head HEAD --out review-pr --lang zh` 可与 GitHub Action 一样按目标分支的设置检查已提交的修改，自动核对相应基线。
- 项目默认仅提示。`--fail-on directional` 对放宽候选和未被更强证据排除的高优先级问题返回 1，输入错误或不完整扫描返回 2。建议先看真实误报和漏报再启用合并门槛。

## 在可信项目里复验

以下命令执行真实测试。使用干净、隔离、无凭据的环境，先审查提交、测试、依赖和故障定义。在安装后的环境运行下方示例。示例程序的 `10-compensation.html` 展示主测试放过边界故障、其他模块仍能发现它的情况。

```bash
python examples/demo.py
python -m pytest tests --scope-save=unit-main
python -m pytest tests --scope-check=unit-main --scope-html
scopeaudit prove --base HEAD~1 --head HEAD --target grade.py:2 --select tests/test_grade.py --compensate --search-limit 3 --trust --out reports
```

最后一条需换成实际的文件、变异行和测试范围。`--trust` 允许在本机执行项目代码，也可能运行原选择范围外的候选测试。不要把它放进不受信任的 PR 工作流。pytest 执行清单与静态问题基线分开保存。

| 动态结果 | 含义 |
|---|---|
| `LOSS` | 在给定故障和选定范围内，旧测试能抓住而新测试放过。即使找到补偿，原始差异仍保留 |
| `NO_LOSS_OBSERVED` | 本次没有观察到该差异，未证明两个版本等价 |
| `INCONCLUSIVE` | 运行、清单或证据不充分，不能据此放行 |

## 1.0 相比 RC1

1.0 主要改善中英文使用、GitHub 本地复现、安装体验和历史证据复查。先在两批共 58 个新项目、278 个真实提交中发现了两处回归，修复后再复测。最终两版都找到 45/47 条放宽，明确非弱化的 160 条里均有 2 条误报。71 条暂时无法确定，未计入这些分母。标注由单个 AI 完成，尚无独立人工仲裁。更早的 293 条旧样本已用于开发，其中 3 条原漏报得到修复。详见[实验设计与局限](docs/validation.md)。

## 语言和使用方式

默认英文。单次运行可用 `--lang zh`，静态项目配置可写 `lang = "zh"`，pytest 清单报告使用 `--scope-lang zh`。`scopeaudit rules` 列出所有规则，`scopeaudit rules generator_assert --lang zh` 解释指定提示。`scopeaudit demo --lang zh --out local-demo` 不需要上传项目。

已在 [Faker](https://github.com/joke2k/faker/pull/2651) 提出生成器断言修复。另在 [msgspec](https://github.com/msgspec/msgspec/blob/9cda16ed7147b43a64a53aafd9920ef39dec64e8/tests/unit/test_msgpack.py#L264-L269) 找到遗漏比较和预期值类型错误。这里只能说明测试有缺口，无法据此断言生产实现有问题。

项目采用 [MIT 许可证](LICENSE)。安装可在源码目录执行 `python -m pip install .`。只需静态命令时可在独立环境使用 `python -m pip install --no-deps .`。工作流、实验证据和扩展分别见[接入说明](docs/PR审查.md)、[评测记录](docs/evidence.md)和[扩展指南](vscode/README.md)。
