# ScopeAudit

**Your tests still pass. What did they stop checking?**

ScopeAudit compares Python tests before and after an edit. **Static detection of weakened tests and Guard for AI coding sessions are the two core features of 1.4.** Both run locally without importing your project, running its tests or sending code to a model.

```diff
 def test_order():
-    before = fetch()
-    assert before["total"] == 3
-    assert before["paid"] is True
+    after = fetch()
+    assert after["total"] >= 3
+    assert after["paid"] is True
```

The new test accepts a total of **4**. ScopeAudit flags the relaxed comparison once and leaves the payment check alone. If you only rename the variable, this example stays quiet.

**Dynamic verification is experimental.** The static report gives you a question to review. A change in the specification or another test could explain it.

[English guide](https://github.com/MemoryXzx/ScopeAudit/blob/v1.4.2/README.md) · [中文指南](https://github.com/MemoryXzx/ScopeAudit/blob/v1.4.2/README.zh-CN.md) · [1.4.2 release notes](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.4.2)

> **New in 1.4.2.** Removing one of two identical assertions can matter if an alias changed the object between checks. ScopeAudit follows more of these writes and recognizes more equivalent refactorings. [Example and limitations](https://github.com/MemoryXzx/ScopeAudit/blob/v1.4.2/docs/1.4.2.md)

## Install and try it

Use Python 3.11 or later and Git in a fresh virtual environment.

**Installation choice.** The static CLI and Guard have no third-party Python runtime dependencies. For the pytest plugin and trusted replay, use `python -m pip install --upgrade "pytest-scopeaudit[pytest]"`. If compatible pytest is already present, the plugin loads automatically.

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

## Audit an incremental pytest run

In a trusted project with its test dependencies installed, save a full passing run under a new name. After editing the implementation, use the same environment for the next invocation. If you normally use a selector such as `-k` or pytest-testmon, apply it to the check step.

```bash
python -m pytest --scope-save=unit
python -m pytest --scope-check=unit --scope-html
scopeaudit selection explain --baseline unit
```

The report lists omitted tests, observed inputs that changed, and which tests covered the changed lines in the saved run. A partial run cannot establish a full pass. The plugin preserves pytest's exit status. A separate static finding baseline controls which review warnings to acknowledge.

[Selection and migration guide](https://github.com/MemoryXzx/ScopeAudit/blob/v1.4.2/docs/1.3.md) · [GitHub Actions](https://github.com/MemoryXzx/ScopeAudit/blob/v1.4.2/docs/actions.md) · [Agent hooks and MCP](https://github.com/MemoryXzx/ScopeAudit/blob/v1.4.2/docs/guard.md)

## Dynamic verification remains experimental

`scopeaudit selection verify --baseline unit` previews a bounded rerun. `scopeaudit prove --auto --trace --base HEAD~1 --head HEAD` previews a fault plan. Both commands leave project tests unexecuted unless you explicitly add `--trust`.

**Use `--trust` only with reviewed code and dependencies in an isolated environment without credentials.** A trusted replay can execute both revisions and additional tests. A confirmed `LOSS` applies to the selected tests and fault. Another module might still catch it. A small sample with no counterexample cannot establish safety. The GitHub Action always stays static.

## Scope and limitations

Static review works on paired Python sources. It can miss indirect calls or flag an equivalent helper rename. A changed assertion may reflect a legitimate change in requirements. We report selected refactors, controlled deletions and historical rollbacks separately. They do not estimate accuracy on everyday PRs.

## 中文快速开始

1.4.2 改进局部别名和字段写入追踪，减少部分重构误报。跨文件夹具、接口迁移或条件执行仍可能导致误判。[版本说明与限制](https://github.com/MemoryXzx/ScopeAudit/blob/v1.4.2/docs/1.4.2.md#中文)

静态审查无需第三方 Python 运行依赖。要安装 pytest 支持，请运行 `python -m pip install --upgrade "pytest-scopeaudit[pytest]"`。安装后运行 `scopeaudit demo --lang zh --out demo-zh`，打开 `demo-zh/review.html`。提交前用 `scopeaudit gate --lang zh` 检查暂存区。静态测试弱化检测与 AI 编程保护是 1.4 的正式核心功能。在助手开始编辑前运行 `scopeaudit guard start`，保存修改后用 `scopeaudit guard check --lang zh` 复核。**动态验证仍为实验性功能。** 只有在已审查代码和依赖、无凭据且隔离的环境中，才应为复验命令添加 `--trust`。

[Project](https://github.com/MemoryXzx/ScopeAudit) · [Evaluation and limitations](https://github.com/MemoryXzx/ScopeAudit/blob/v1.4.2/docs/validation-1.4.md) · [Issue tracker](https://github.com/MemoryXzx/ScopeAudit/issues)
