# ScopeAudit for VS Code

Review Python test changes without executing project code. Select the ScopeAudit view in Explorer, or search for **ScopeAudit** in the command palette. This build is a local VSIX. Its engine and extension versions are both 1.0.0.

## Setup

Use **Extensions → Install from VSIX** and select the supplied file. Open a trusted local Git repository at its root. You need Git and Python 3.11 or later. The bundled static engine uses the standard library, with no separate ScopeAudit install. Set `scopeaudit.pythonPath` in user settings to an absolute interpreter path, or use the system Python on PATH.

- **Review changes**, **Review staged** and **Review branch** inspect saved changes, the index or committed differences from a merge base. These are local reviews, using the saved working-tree policy. For the exact target-branch policy use `scopeaudit pr --base origin/main`.
- **Review current test file** limits the scan to one file. Review the whole change before merging to check for moved tests.
- **Inspect committed tests** scans HEAD for existing ineffective assertions and checks the matching static baseline.
- Search all findings, toggle priority, compare revisions or view the last report. Results include known and ignored counts. Changing the display language does not affect fingerprints.
- `scopeaudit.language` accepts `auto`, `en` or `zh`. The default follows VS Code. Command names follow its display language. `scopeaudit.scanOnSave` is off by default. If enabled, it refreshes the static review when you save Python or policy files.
- A local worker caches file summaries in memory, with a limit of 384 entries or 16 MiB. Git references and settings are re-read on each scan. The worker stops after 45 idle seconds, or when the workspace, language or interpreter changes.

## Runtime verification

**Find compensating test** checks the selected implementation line against the previous and current commits. Enter a test path or node ID. Verify the commit, selector and budget before confirming. The interpreter needs pytest and the project's dependencies. `scopeaudit.searchBudget` defaults to two additional modules. A missing witness does not rule out other protection.

This action **executes code** with your permissions, including tests outside the initial selection. Files, credentials and network access are not isolated. Only use it with trusted commits and dependencies in an isolated environment. It never runs on save.

## 中文快速入门

选择“扩展 → 从 VSIX 安装”，打开可信的本地 Git 仓库根目录。命令面板中搜索 ScopeAudit，先使用“审查工作区变化”。也可以核对暂存区、当前文件或 HEAD 快照。设置 `scopeaudit.language` 为 `zh` 可切换中文结果，命令名称跟随编辑器显示语言。保存时自动审查默认关闭。

静态审查不运行项目测试。动态验证会运行两个提交中的代码，可能额外执行原范围以外的模块。请在独立环境确认提交、依赖和搜索预算，勿对陌生 PR 启用。
