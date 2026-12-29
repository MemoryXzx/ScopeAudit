# ScopeAudit

**1.3.0rc3 is a local preview.** Was a test removed? The experimental replay can now follow its calls to production code and show which paths vanished. Did an incremental run skip a relevant test? Save a full baseline with `python -m pytest --scope-save=unit`, check the next run with `python -m pytest --scope-check=unit --scope-html`, then run `scopeaudit selection explain` to see which cases reached the edited lines. Dynamic verification requires explicit trust and remains experimental.

**Your Python tests still pass. What did they stop checking?**

ScopeAudit compares tests across Git revisions or a saved editing session. It highlights removed checks, relaxed assertions and changes in how CI handles failures. Static review reads local files and Git objects. It does not run your application, execute its tests or contact a language model.

[English guide](https://github.com/MemoryXzx/ScopeAudit/blob/v1.2.0/README.md) · [中文指南](https://github.com/MemoryXzx/ScopeAudit/blob/v1.2.0/README.zh-CN.md) · [Release notes](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.2.0)

## Install and try it

Use Python 3.11 or later and Git in a fresh virtual environment.

```bash
python -m pip install --upgrade pytest-scopeaudit
scopeaudit --version
scopeaudit demo --out demo-pr
```

Open `demo-pr/review.html`. An unchanged test calls a helper whose upper bound moved from 80 to 120. The report links both locations and shows that **81 fails the old check and passes the new one**. Use a fresh report directory for each run.

## Review your own project

| When | Command |
| --- | --- |
| Before committing | `scopeaudit gate` |
| Compare saved changes with HEAD | `scopeaudit diff` |
| Review committed changes against a target branch | `scopeaudit pr --base origin/main --out review-pr` |
| Preview a coding assistant hook | `scopeaudit agent config --client codex` |

For an editing session, run `scopeaudit guard start` before editing and `scopeaudit guard check --out review-task` after saving. Optionally add `--fixture-root tests/data` when starting. The local Git directory holds unencrypted tests, settings and selected data. Exclude sensitive fixtures and remove the snapshot with `scopeaudit guard clear` when finished.

Version 1.2 includes a [pre-commit hook, Codex, Claude Code and Cursor adapters, and five read-only MCP tools](https://github.com/MemoryXzx/ScopeAudit/blob/v1.2.0/docs/1.2.md). No hooks are installed automatically. The [GitHub Action](https://github.com/MemoryXzx/ScopeAudit/blob/v1.2.0/docs/actions.md) uses the target branch policy and only runs static checks.

## Dynamic verification is experimental

`scopeaudit guard prove` and `scopeaudit prove --auto --base HEAD~1` preview a fault and test plan without running project tests. Inspect the selectors, target lines, skipped findings and data dependencies. A plan alone does not demonstrate a loss of protection.

**Use `--trust` only after reviewing the code and dependencies in an isolated environment without credentials.** This runs code with your account permissions. Optional `--trace` adds discovery runs and can change which functions are selected. Only use `--parallel` for independent tests. A repeated loss applies to the injected fault and selected tests. A clean sample cannot prove that a change is safe.

## 中文快速开始

ScopeAudit 帮你复核 Python 测试在提交或 AI 编辑后放过了哪些错误。安装后运行 `scopeaudit demo --lang zh --out demo-zh`，打开 `demo-zh/review.html`。在自己的仓库中用 `scopeaudit gate --lang zh` 检查暂存的改动。**动态验证仍为实验性功能**，请仅在可信、隔离且无凭据的环境中显式启用。

[Project](https://github.com/MemoryXzx/ScopeAudit) · [Evaluation and limitations](https://github.com/MemoryXzx/ScopeAudit/blob/v1.2.0/docs/validation-1.2.md) · [Issue tracker](https://github.com/MemoryXzx/ScopeAudit/issues)
