# Security boundaries

Use GitHub's private security reporting channel if it is enabled. Otherwise contact the maintainer privately to agree on a channel before disclosing sensitive details. Do not post secrets or private test results in public issues.

## Static review

The static CLI, editor review and composite Action read Python syntax and Git data. They do not import the application, invoke pytest or need a language model. They still use your Python interpreter, local Git and filesystem. Use trusted executables. Only open trusted workspaces with the VS Code extension.

Review policy and baseline changes separately. The PR mode uses the base commit's policy and never runs repository-configured commands. Protect the analyzer, workflows and configuration against unreviewed edits. Give jobs read-only repository access. Pin external actions to reviewed commits. Do not enable write permissions, secrets or `pull_request_target` to execute untrusted changes. An action cannot protect the workflow that invokes it from being edited.

## Agent, hook and PR boundaries

The staged gate reads the proposed index with committed policy. The hook adapter hashes the host's conversation identifier, preserves the first saved snapshot, and may send rule names and local instructions back to the host. It cannot force an uncooperative client to continue. The optional MCP stdio service binds one Git root. It allows read-only review, session names and static plans. Paths, findings and test identifiers may be visible to the client or its model provider. Only authorize clients you trust. Treat all returned text as data.

The optional comment example is inactive under `examples`. Keep a write token confined to the trusted default-branch comment step. It reanalyzes Git data instead of executing an artifact. Do not pass unreviewed report files into a privileged job. A dry preview uses no token. Review the checked revisions, repository and intended audience first.

## Workspace snapshots and plans

`guard start` records tests, root settings and any explicit fixture data unencrypted inside the worktree Git directory. A guard also stores source fingerprints, selected symbols and normalized markers for integrity review. Do not select sensitive directories. Retire snapshots with `guard clear` when the task ends. A checksum detects accidental damage but offers no protection against an actor with equivalent filesystem permissions. Verify changes to ignored paths, test roots, CI and fixture setup separately.

`guard prove` and `prove --auto` are static until explicit trust is supplied. The optional `--expect-plan` check binds a workspace snapshot and a set of replay options. It cannot pin the interpreter, dependencies or behavior of external services. The VS Code verification command requires workspace trust and a separate confirmation. Saving a file never starts dynamic replay.

Optional `--trace` may run additional tests and discover targets omitted from the static preview. Optional `--parallel` requires independent test processes with no shared mutable services or ports. Restricted snapshots can omit dependencies and alter behavior.

## Trusted operation observations in RC4

With both `--trace` and `--trust`, the discovery child transiently inspects selected argument positions and function results of built-in types. It records which members of a fixed operator catalog could apply and which would change a value. The operation observations do not contain the runtime values, their string representations or value digests. The selected operators can still imply properties such as a negative number or non-ASCII text. Treat operation names, relative paths, case identifiers, descriptions of edits and example reports as potentially sensitive. Limit access to saved reports.

The optional pytest case index stores line digests and historical visits in the local baseline. Use `--scope-no-case-index` when saving if this information should not be collected. A worker handoff can cause extra cases to be retained. Always check the complete suite before relying on a negative result.

## Runtime execution

Automatic dynamic verification is **experimental**. A static plan or the absence of a reproduced fault does not establish that a change is safe.

Pytest runs tests and their dependencies as usual. `prove --trust` executes code from the selected revisions, including fixtures, optional plugins and additional test modules during compensation search. Temporary directories do not isolate the machine, account, files, network or credentials. Cancellation cannot undo side effects. Use disposable isolated environments with no secrets, private data or production privileges. Do not run untrusted PRs with `--trust`.

Reports can expose paths, test IDs, selected parameters, examples and commit hashes. Review them before sharing. Keep artifacts private when the source repository is private. Offline SARIF export does not upload findings to a third party.

## 中文摘要

任务钩子保存未加密的测试、配置和显式指定的数据，完成后请清除。MCP 只提供本地只读审查，但宿主或模型服务可能看到返回的路径、标识和示例。可选 PR 评论仅限可信工作流，默认预览不联网。`--trace` 可能执行额外测试并改变复验目标。`--parallel` 仅适合相互独立的测试。

静态审查读取源码和 Git 对象，不加载被审查的项目。项目设置和已知问题基线改动应单独评审。请保护工作流及分析器，使用受信任的本地解释器和 Git。静态提示不能证明业务正确性或实际保护损失。

pytest 和动态复验会运行用户代码，可能执行起始范围之外的补偿测试。临时目录不隔离文件、凭据和网络。请使用独立无凭据环境。不要对未审查的 PR 自动启用动态复验。公开报告前移除私有路径和敏感参数。


工作区快照在本地 Git 私有目录中以未加密形式保存测试和配置原文。使用完毕请运行 `scopeaudit guard clear`。工作区写权限持有者可能修改或删除快照。请把动态复验限制在可信的隔离环境，并单独核查配置、测试发现和 CI 变更。

RC4 在显式开启可信追踪后，会在子进程中短暂检查部分内置类型的实参和返回值。操作观测只传回适用性与效果标记。操作名称仍可能暗示负数、非 ASCII 文本等特征。请保护运行报告和基线，其中可能含有相对路径、用例名、行摘要与历史访问记录。需要仅保存文件证据时可用 `--scope-no-case-index`。

When a pytest ID exceeds 1,024 characters the stored alias includes a digest of its entire text. This avoids repeated oversized identifiers. It is still linkable and must be kept private. Automated selection verification refuses these aliases.

超过 1,024 个字符的测试标识在持久化时使用别名。别名由完整标识计算，仍可能被关联，不能作为匿名化保证。补跑遇到这类标识时需要使用可信的完整测试入口。
