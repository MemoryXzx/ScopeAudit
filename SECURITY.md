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

## Runtime execution

Automatic dynamic verification is **experimental**. A static plan or the absence of a reproduced fault does not establish that a change is safe.

Pytest runs tests and their dependencies as usual. `prove --trust` executes code from the selected revisions, including fixtures, optional plugins and additional test modules during compensation search. Temporary directories do not isolate the machine, account, files, network or credentials. Cancellation cannot undo side effects. Use disposable isolated environments with no secrets, private data or production privileges. Do not run untrusted PRs with `--trust`.

Reports can expose paths, test IDs, selected parameters, examples and commit hashes. Review them before sharing. Keep artifacts private when the source repository is private. Offline SARIF export does not upload findings to a third party.

## 中文摘要

任务钩子保存未加密的测试、配置和显式指定的数据，完成后请清除。MCP 只提供本地只读审查，但宿主或模型服务可能看到返回的路径、标识和示例。可选 PR 评论仅限可信工作流，默认预览不联网。`--trace` 可能执行额外测试并改变复验目标。`--parallel` 仅适合相互独立的测试。

静态审查读取源码和 Git 对象，不加载被审查的项目。项目设置和已知问题基线改动应单独评审。请保护工作流及分析器，使用受信任的本地解释器和 Git。静态提示不能证明业务正确性或实际保护损失。

pytest 和动态复验会运行用户代码，可能执行起始范围之外的补偿测试。临时目录不隔离文件、凭据和网络。请使用独立无凭据环境。不要对未审查的 PR 自动启用动态复验。公开报告前移除私有路径和敏感参数。


工作区快照在本地 Git 私有目录中以未加密形式保存测试和配置原文。使用完毕请运行 `scopeaudit guard clear`。工作区写权限持有者可能修改或删除快照。请把动态复验限制在可信的隔离环境，并单独核查配置、测试发现和 CI 变更。
