# ScopeAudit 1.0 RC1

**测试仍然全绿，这个 PR 还抓得住原来的错误吗？**

ScopeAudit 在本地比较两版 Python 测试。例如，辅助函数把 `cost <= 80` 改为 `cost <= 120`，即便测试调用一字未改，也可以在定义处提示复核，并给出 `81` 这个条件反例。静态判断只说明检查可能放宽。对可信项目，还能让新旧测试面对同一个人工故障，复跑确认后再寻找其他能抓住它的用例。

[配置和已知问题](docs/项目设置.md) · [GitHub PR 审查](docs/PR审查.md) · [RC 实测与限制](docs/验证RC1.md) · [VS Code](vscode/README.md) · [安全边界](SECURITY.md) · [发布准备](docs/发布清单.md) · [English](README.en.md)

## 一分钟看懂报告

解压后在目录中运行下列命令。只需要 Git 和 Python 3.11 以上版本，无需网络、账号或安装依赖。

```bash
python -I -S tools/try_pr.py --out demo-pr
```

打开 `demo-pr/review.html`。示例在临时 Git 仓库里模拟一次改动，应该看到 2 项新增、1 项已知、1 项已忽略。示例故意触发方向审查，演示脚本成功时返回 0。它不修改你的项目。重复演示请换一个输出目录。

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
- `scopeaudit diff --base main --head HEAD --merge-base` 检查本分支改动。只有 GitHub Action 的 PR 模式会自动同时核对目标分支里的快照基线。CLI 逐次选择快照或差异视图。
- 项目默认仅提示。`--fail-on directional` 对放宽候选和未被更强证据排除的高优先级问题返回 1，输入错误或不完整扫描返回 2。建议先看真实误报和漏报再启用合并门槛。

## 在可信项目里复验

以下命令执行真实测试。使用干净、隔离、无凭据的环境，先审查提交、测试、依赖和故障定义。在完整离线包中，也可以双击 `demo.cmd` 查看独立示例。示例程序的 `10-compensation.html` 展示主测试放过边界故障、其他模块仍能发现它的情况。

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

## 发布状态

这是本地候选版，引擎版本 `1.0.0rc1`，VS Code 预览包版本 `0.99.1`。尚未发布到软件仓库，也尚未选定开源许可证。请先阅读[许可选择说明](docs/许可选择.md)。归档实验材料与待公开源码分开打包。

[0.9 对照](docs/实验0.9.md) · [0.8 历史实验](docs/实验0.8.md) · [0.7 使用说明](docs/使用指南0.7.md) · [贡献指南](CONTRIBUTING.md)
