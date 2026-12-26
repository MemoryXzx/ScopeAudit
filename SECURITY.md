# Security boundaries

Use GitHub's private security reporting channel if it is enabled. Otherwise contact the maintainer privately to agree on a channel before disclosing sensitive details. Do not post secrets or private test results in public issues.

## Static review

The static CLI, editor review and composite Action read Python syntax and Git data. They do not import the application, invoke pytest or need a language model. They still use your Python interpreter, local Git and filesystem. Use trusted executables. Only open trusted workspaces with the VS Code extension.

Review policy and baseline changes separately. The PR mode uses the base commit's policy and never runs repository-configured commands. Protect the analyzer, workflows and configuration against unreviewed edits. Give jobs read-only repository access. Pin external actions to reviewed commits. Do not enable write permissions, secrets or `pull_request_target` to execute untrusted changes. An action cannot protect the workflow that invokes it from being edited.

## Runtime execution

Pytest runs tests and their dependencies as usual. `prove --trust` executes code from the selected revisions, including fixtures, optional plugins and additional test modules during compensation search. Temporary directories do not isolate the machine, account, files, network or credentials. Cancellation cannot undo side effects. Use disposable isolated environments with no secrets, private data or production privileges. Do not run untrusted PRs with `--trust`.

Reports can expose paths, test IDs, selected parameters, examples and commit hashes. Review them before sharing. Keep artifacts private when the source repository is private. Offline SARIF export does not upload findings to a third party.

## 中文摘要

静态审查读取源码和 Git 对象，不加载被审查的项目。项目设置和已知问题基线改动应单独评审。请保护工作流及分析器，使用受信任的本地解释器和 Git。静态提示不能证明业务正确性或实际保护损失。

pytest 和动态复验会运行用户代码，可能执行起始范围之外的补偿测试。临时目录不隔离文件、凭据和网络。请使用独立无凭据环境。不要对未审查的 PR 自动启用动态复验。公开报告前移除私有路径和敏感参数。
