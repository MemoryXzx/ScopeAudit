# GitHub PR 审查接入

先在源码目录运行 `python -I -S tools/try_pr.py --out demo-pr`。打开 `demo-pr/review.html`，核对定位、建议和归档。这个示例不会登录 GitHub。加入 `--lang zh` 可生成中文报告。

在自己仓库里用 `scopeaudit pr --base origin/main --head HEAD --out review-pr --lang zh` 复查一组已提交修改。该命令与复合 Action 共享相同的策略来源和报告生成逻辑。参数 `--repository OWNER/REPO` 可让报告包含 GitHub 源码链接。

## 将本地复合 Action 放进项目

- 在 ScopeAudit 源码仓库自身使用 [内置工作流](../.github/workflows/scopeaudit.yml)。该工作流从目标提交检出 `control`，从待审提交检出带完整历史的 `source`。两个路径分开。
- 在你自己的另一个仓库预演时，把本仓库中的 `action.yml`、`tools/ci_review.py` 和 `src/scopeaudit/` 原样放入 `tools/scopeaudit/`，保留相互路径。把[工作流示例](工作流示例.yml)复制到目标仓库的 `.github/workflows/scopeaudit.yml`。示例使用 `./control/tools/scopeaudit`。用已审核的独立提交将它们和配置放进目标分支，再用后续 PR 验证。复制时请保留 [MIT 版权与许可声明](../LICENSE)。
- [远程 Action 示例](actions.md#install-the-action-in-another-repository)使用 [v1.4.2](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.4.2)，可直接复制到 `.github/workflows/test-review.yml`。示例已固定到[1.4.2 的 Action 源码提交](https://github.com/MemoryXzx/ScopeAudit/commit/059f5fb6a46cd8d93503d9164bedfc86377bf3ac)，升级前请审核新的提交。维护者还应保护工作流、分析器、基线和配置文件本身。

## 读取报告

1. 默认权限为 `contents: read`。在 Actions 对应任务的 Summary 中查看新增、已知、忽略数量以及最终策略。正常差异与共同祖先比较。配置与基线按目标分支的准确提交读取。修改策略的 PR 会得到醒目提示，拟议策略不会为它自己免审。
2. 可定位的新行会生成运行器注释。删除内容从摘要里的旧版本链接查阅。GitHub 对差异范围外的行、注释个数及显示位置有自身限制。不会向 PR 留下机器人评论。
3. 在附件打开 `review.html`，查看复核建议、局部反例以及可展开的归档。`review.md` 便于整理评审，`review.json` 保存机器可读记录，`review.sarif` 为 SARIF 2.1.0。工作流本身不上传到 Code Scanning。示例附件保留 7 天。
4. 查看 `gate` 与 `status`。0 表示满足当前门槛，1 表示需要复核，2 表示检查不完整或输入错误。运行器或 Git 在生成报告前失败时可能没有附件。仅提示模式也会把不完整扫描标为失败。

## 输入与输出

- `base` 为目标提交，`head` 默认当前 HEAD，`path` 为工作区内的 Git 根目录。`merge-base` 默认开启。请获取足够的提交历史。
- `mode: pr` 默认检查差异。如果存在可信快照基线，就额外检查新提交快照，并按文件、用例、位置和规则合并重复项。快照已知项不能抵扣新差异。指定 `diff` 或 `snapshot` 则只执行对应视图。额外快照会增加大型仓库的耗时。
- `test-roots` 每行一个附加路径。`max-annotations` 与 `fail-on` 留空时使用项目配置。返回 `status`、`new`、`known`、`ignored`、`high`、`findings`、`priority`、`gate` 和 `report-path`。`findings` 含信息级记录，可能大于 `new`。
- 本地 `scopeaudit diff --base main --head HEAD --out reports` 使用当前工作区配置。要还原 CI 的策略来源，请用 `tools/check_action.py` 在可信的本地仓库副本上运行复合 Action，提供 `--base`、`--head`、`--mode pr`、`--out`。需要 PyYAML 和 POSIX sh。该工具轮流检查四种失败策略。

## 审查顺序

先看摘要中导致拦截的条目，再看其他可能放宽约束的提示。表格最多列出 50 条。旧行、新行和辅助函数调用点链接到固定提交，已删除的检查不会错误地挂到另一行新代码。行内预算只影响展示，JSON 和 SARIF 保留完整的活动提示。

新增输出 `blocking` 表示触发当前策略或扫描不完整的条目数，`directional` 表示优先复核的条数，`omitted` 表示超出行内提示预算的条数。最终状态以 `gate` 为准。JSON 的 `triage.review_first` 给出优先查看的前十个问题编号。

**自动化动态验证为实验性功能。** 对支持的已提交改动，摘要会给出固定提交的本地静态复验计划命令。先获取两个提交，安装已审核的 1.4 版本。手动指定附加测试目录时，请同时传入 `--test-root`。此命令不会执行测试。切勿在审查陌生 PR 的任务里加入 `--trust`。

## 首次上线验收

先让配置维持 `fail_on = "never"`。在自己控制的仓库中创建正常、明显放宽、只改配置和语法错误四种 PR，分别核对行号、摘要、附件和退出码。检查 Fork 贡献者的只读权限以及分支规则，记录误报后再决定是否配置必需检查。不要将不受信任的 PR 接入 `prove --trust`。

这次验证涵盖本地真实 Git 对象、复合 Action 的原始 shell 步骤、命令文件和工作流静态检查。托管运行器、实际 Fork 的权限、网页上的注释显示、并发取消和制品上传需在发布前实测。参阅 [GitHub 工作流命令](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands) 与[安全使用指南](https://docs.github.com/en/actions/reference/security/secure-use)。

[项目设置](项目设置.md) · [返回首页](../README.md)

## 可选的 PR 评论

[独立 Action 包](../distribution/action.md)可以从可信基点部署。评论预览工具位于完整的 ScopeAudit 源码目录。用本地审查生成的 `review.json` 尝试以下命令，填入对应仓库、PR 编号和完整的 head 提交。

```sh
python -I -S -B tools/pr_comment.py --review pr-review/review.json --repo owner/project --pr 42 --head FULL_HEAD_SHA
```

省略 `--publish` 时只输出 Markdown，不联网。预览展示新旧行、必要时的调用点、只读复验计划和可供核对的编号。若选择接受某一项，请在目标分支单独审查[带截止日期的理由](项目设置.md)。

[可选工作流](../examples/scopeaudit-comment.yml)位于 examples，默认不运行。它要求与本仓库相同的可信目录结构和名为 `ScopeAudit PR review` 的上游工作流。它在默认分支重新分析 Git 对象，跳过 fork 或缺失 PR 关联信息的运行，不读取外部报告，不执行 PR 代码。只有明确启用写评论步骤并提供 `SCOPEAUDIT_GITHUB_TOKEN` 时才访问 GitHub.com。写入前核对远端 PR 是否仍开启、base 和 head 是否一致。只维护唯一的一条机器人评论，结果相同则跳过，重复标记则停止。网络失败后需核实实际状态。不要把写入权限交给待审分支。
