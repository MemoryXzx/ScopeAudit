# ScopeAudit for VS Code

Review Python test changes without executing project code. Select the ScopeAudit view in Explorer, or search for **ScopeAudit** in the command palette. This local preview bundles engine 1.3.0rc3. For case-level evidence and experimental paired replay, use the CLI in a trusted project environment. The published [1.2.0 VSIX](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.2.0/ScopeAudit-1.2.0.vsix) bundles the matching ScopeAudit 1.2.0 engine.

## Setup

Use **Extensions → Install from VSIX** and select the supplied file. Open a trusted local Git repository at its root. You need Git and Python 3.11 or later. The bundled static engine uses the standard library, with no separate ScopeAudit install. Set `scopeaudit.pythonPath` in user settings to an absolute interpreter path, or use the system Python on PATH.

- **Review changes**, **Review staged** and **Review branch** inspect saved changes, the index or committed differences from a merge base. These are local reviews, using the saved working-tree policy. For the exact target-branch policy use `scopeaudit pr --base origin/main`.
- **Review current test file** limits the scan to one file. Review the whole change before merging to check for moved tests.
- **Inspect committed tests** scans HEAD for existing ineffective assertions and checks the matching static baseline.
- Search all findings, toggle priority, compare revisions or view the last report. Results include known and ignored counts. Changing the display language does not affect fingerprints.
- `scopeaudit.language` accepts `auto`, `en` or `zh`. The default follows VS Code. Command names follow its display language. `scopeaudit.scanOnSave` is off by default. If enabled, it refreshes the static review when you save Python or policy files.
- A local worker caches file summaries in memory, with a limit of 384 entries or 16 MiB. Git references and settings are re-read on each scan. The worker stops after 45 idle seconds, or when the workspace, language or interpreter changes.

## Protect an editing task

Save your files. In the command palette use **ScopeAudit** and one of the following actions.

1. **Start Test Protection Before Editing** confirms before storing tests and configuration unencrypted in the local Git directory. This uses the default guard shared with the CLI.
2. **Review Changes Since Guard Start** reads the original saved state even after commits. Compare the current file with the captured version. The editor rejects a stale snapshot after a session is replaced. Helper diagnostics link to their callers. An active guard result stays visible on save until you start another review or clear the results.
3. **Preview Verification Plan Without Running Tests (Experimental)** displays proposed faults, selectors and unresolved items. The static worker does not need pytest.
4. **Verify Protected Tests in a Trusted Workspace (Experimental)…** first shows the plan and requests explicit confirmation. It checks the planned workspace fingerprint and uses up to four fault pairs, stopping on the first reproduced local loss. It may examine up to two additional modules. Only Python files and root test configuration are copied. Project code has normal access to your machine. Use an isolated environment for trusted tests.
5. **Remove Saved Protection Snapshot…** asks for confirmation. Clearing the view alone leaves the snapshot intact. Use the CLI for independent named sessions.

## Runtime verification (experimental)

**Find compensating test** checks the selected implementation line against the previous and current commits. Enter a test path or node ID. Verify the commit, selector and budget before confirming. The interpreter needs pytest and the project's dependencies. `scopeaudit.searchBudget` defaults to two additional modules. A missing witness does not rule out other protection.

This action **executes code** with your permissions, including tests outside the initial selection. Files, credentials and network access are not isolated. Only use it with trusted commits and dependencies in an isolated environment. It never runs on save.

## 中文快速入门

选择“扩展 → 从 VSIX 安装”，打开可信的本地 Git 仓库根目录。命令面板中搜索 ScopeAudit，先使用“审查工作区变化”。也可以核对暂存区、当前文件或 HEAD 快照。设置 `scopeaudit.language` 为 `zh` 可切换中文结果，命令名称跟随编辑器显示语言。保存时自动审查默认关闭。

静态审查不运行项目测试。自动化动态验证为实验性功能。动态验证会运行两个提交中的代码，可能额外执行原范围以外的模块。请在独立环境确认提交、依赖和搜索预算，勿对陌生 PR 启用。


开始任务前保存文件，运行“编辑前启动测试保护”。完成后选择“审查启动保护后的改动”或“预览复验计划（实验性，不运行测试）”。确认信任代码、两版测试及依赖后，才使用“在可信工作区复验受保护的测试（实验性）”。默认快照与命令行共享，测试和配置原文未加密。用“清除已保存的保护快照”明确删除。仅清空视图不会删除快照。

## Test data and experimental replay settings

- `scopeaudit.fixtureRoots` accepts test-data directories such as `tests/data`. The default is empty. Only supported file extensions are copied. These files are stored unencrypted inside the local Git directory along with the guard. Use an explicit project root and remove the snapshot after review.
- `scopeaudit.traceCalls` enables two extra clean discovery runs after trusted confirmation. The discovered lines can change the order shown in the static plan. An observation is not proof of a protection loss.
- `scopeaudit.parallelReplay` runs old and new processes concurrently. Leave this off if your tests share a database, a port, or any other external resource.

Settings are user-level and off by default. Neither enabling a setting nor saving a file authorizes code execution. Install the local VSIX from GitHub Releases. Dynamic verification remains experimental and requires separate confirmation.

在用户设置里可以用 `scopeaudit.fixtureRoots` 显式选择测试数据目录。文件以未加密形式保存，复核完成后请清除快照。`scopeaudit.traceCalls` 会在用户确认后额外运行两份测试来定位调用。`scopeaudit.parallelReplay` 仅适合彼此独立的测试。若两组测试共用端口或数据库，请保持关闭。自动化动态验证仍为实验性功能。
