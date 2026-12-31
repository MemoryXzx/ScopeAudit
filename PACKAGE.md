# ScopeAudit

**Which checks got weaker, and which tests never ran?**

> **Local preview 1.4.0rc5** follows local variable renames, equivalent assertions and selected helper refactors in paired reviews. A deleted or relaxed check can still trigger review. Dynamic verification remains experimental. Install the included wheel. Public links point to the stable release.

ScopeAudit reviews changes to Python tests and audits pytest runs. If a helper changes from `cost <= 80` to `cost <= 120`, a test that still says `assert in_budget(total)` may accept 81. ScopeAudit can show the changed helper, the caller and the example value. Static review runs locally, without importing the project, executing its tests or contacting a model.

[English guide](https://github.com/MemoryXzx/ScopeAudit/blob/v1.3.0/README.md) · [中文指南](https://github.com/MemoryXzx/ScopeAudit/blob/v1.3.0/README.zh-CN.md) · [1.3.0 release notes](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.3.0)

## Install and try it

Use Python 3.11 or later and Git in a fresh virtual environment.

```bash
python -m pip install --upgrade pytest-scopeaudit
scopeaudit --version
scopeaudit demo --out demo-pr
```

Open `demo-pr/review.html`. The demo creates a temporary Git repository and includes two deliberate findings. Use a fresh output directory each time.

## Review a change

| Task | Command |
| --- | --- |
| Check staged tests before committing | `scopeaudit gate` |
| Compare saved edits with HEAD | `scopeaudit diff` |
| Review a branch using its target's policy | `scopeaudit pr --base origin/main --out review-pr` |
| Inspect a coding assistant configuration without installing hooks | `scopeaudit agent config --client codex` |

To protect an editing session, run `scopeaudit guard start` before the edits, then `scopeaudit guard check --out review-task` after saving them. Keep secrets out of the local, unencrypted snapshot. Remove it with `scopeaudit guard clear` when done.

## Audit an incremental pytest run in 1.3

In a trusted project with its test dependencies installed, save a full passing run under a new name. After editing the implementation, use the same environment for the next invocation. If you normally use a selector such as `-k` or pytest-testmon, apply it to the check step.

```bash
python -m pytest --scope-save=unit
python -m pytest --scope-check=unit --scope-html
scopeaudit selection explain --baseline unit
```

The report lists omitted tests, observed inputs that changed, and which tests covered the changed lines in the saved run. A partial run cannot establish a full pass. The plugin preserves pytest's exit status. A separate static finding baseline controls which review warnings to acknowledge.

[Selection and migration guide](https://github.com/MemoryXzx/ScopeAudit/blob/v1.3.0/docs/1.3.md) · [GitHub Actions](https://github.com/MemoryXzx/ScopeAudit/blob/v1.3.0/docs/actions.md) · [Agent hooks and MCP](https://github.com/MemoryXzx/ScopeAudit/blob/v1.3.0/docs/guard.md)

## Dynamic verification remains experimental

`scopeaudit selection verify --baseline unit` previews a bounded rerun. `scopeaudit prove --auto --trace --base HEAD~1 --head HEAD` previews a fault plan. Both commands leave project tests unexecuted unless you explicitly add `--trust`.

**Use `--trust` only with reviewed code and dependencies in an isolated environment without credentials.** A trusted replay can execute both revisions and additional tests. A confirmed `LOSS` applies to the selected tests and fault. Another module might still catch it. A small sample with no counterexample cannot establish safety. The GitHub Action always stays static.

## 中文快速开始

安装后运行 `scopeaudit demo --lang zh --out demo-zh`，打开 `demo-zh/review.html`。提交前用 `scopeaudit gate --lang zh` 检查暂存区。1.3 还能对照完整测试基线，解释哪些漏跑用例曾经执行过变更行。**动态验证仍为实验性功能。** 只有在已审查代码和依赖、无凭据且隔离的环境中，才应为复验命令添加 `--trust`。

[Project](https://github.com/MemoryXzx/ScopeAudit) · [Evaluation and limitations](https://github.com/MemoryXzx/ScopeAudit/blob/v1.3.0/docs/validation-1.3-rc4.md) · [Issue tracker](https://github.com/MemoryXzx/ScopeAudit/issues)
