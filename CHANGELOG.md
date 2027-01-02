# Changelog

## 1.4.2 · 2027-01-02 (UTC)

- Distinguish a removed check from a redundant copy when the observed object changes. Follow supported local aliases, field writes and returned references through up to three levels of same-file helpers. An opaque action can still merit review.
- Align single-use temporaries, selected temporary-file contexts, literal membership checks and consistent method-to-property changes. Recognize a retained case in some pytest parameter expansions. Isolated missing calls and changes to the original expectation still need attention.
- Improve the direction assigned to supported literal comparisons. A broader check can accept results that the original rejected.
- Static review and Guard remain the core workflows. Dynamic verification remains **experimental** and requires explicit trust to execute. No new runtime dependency, CLI command or configuration is required.
- Cross-file fixtures, runtime dispatch, aliases through external helpers and conditional execution can still cause false alerts or missed changes. [Evaluation and limitations](docs/1.4.2.md)

## 1.4.1 · 2026-12-31 (UTC)

- Each trusted omission replay reads source using its own temporary bytecode prefix. Equal file size and modification time can no longer cause it to reuse an old timestamp cache from the working tree or a shared prefix. Ordinary pytest runs keep their normal caching behavior.
- Follow supported local renames around comprehensions and simple extracted helpers with literal defaults. Show integer examples in both directions for supported two-variable inequalities. A narrowly matched code and test deletion retains a review finding.
- Experimental replay can use the changed numeric boundary when proposing a fault on a returned field. It still requires explicit trust.
- **Installation change**. The distribution name remains `pytest-scopeaudit`. Install the `[pytest]` extra to add the runner and plugin dependencies to a fresh environment. Existing installations of pytest are unaffected.
- Keep high-priority alerts for ambiguous re-exports and rebound tests. Avoid treating an escaped helper's defaults as immutable. Skip field offsets if the product shadows numeric builtins.
- Leave unsupported pytest environments alone on plugin discovery. A missing or incompatible runner now gives an installation hint when execution is requested.

**中文说明**　修复选测复验读取陈旧字节码的问题，改进重构识别、同删证据和双变量反例。静态 CLI 与 AI Guard 不再强制安装 pytest。需要测试集成时，请安装 `pytest-scopeaudit[pytest]`。动态验证仍为实验性功能。

[Unified 1.4 guide](docs/1.4.md) · [中文说明](docs/1.4.md#中文) · [Changes since 1.4.0](https://github.com/MemoryXzx/ScopeAudit/compare/v1.4.0...v1.4.1)


## 1.4.0 · 2026-12-31

**Static test weakening detection and AI coding guard are the core features.** Dynamic verification remains experimental and requires explicit trust to execute.

- Compare supported local variable renames, Python and unittest assertions, and same-file helper refactors. Report relaxed checks, missed helper calls and some repeated checks that observe different values.
- Save a working-tree snapshot before an AI edit with `scopeaudit guard start`. Review the result with `scopeaudit guard check --out review-task`. Guard, Git review, the Action and VS Code share the paired static analysis. Start CI in advisory mode.
- Preview a queue of omitted pytest cases using changed lines, earlier execution times and diversity across parameter families. Save a fresh full baseline for timing evidence.
- Experimental replay follows expressions and branch differences, can expand selected findings to broader discovery, and uses a shared time budget. Use `scopeaudit doctor --replay` to check for missing dependencies before trusting a run. Timeouts can leave evidence incomplete.
- The review study reports selected equivalent refactors, controlled deletions and historical rollbacks separately. It does not estimate accuracy on natural PRs.

**中文说明**　静态测试弱化检测和 AI 编程保护是正式核心功能。1.4 改进了变量改名、等价断言和部分辅助函数重构的审查，并能结合历史执行耗时给出补跑建议。动态验证仍为实验性功能。请只在可信隔离环境中显式授权执行。样本计数不能外推到日常 PR。

[Evaluation and limits](docs/validation-1.4.md) · [实验方法与局限](docs/validation-1.4-zh.md) · [Compare 1.3.0 to 1.4.0](https://github.com/MemoryXzx/ScopeAudit/compare/v1.3.0...v1.4.0)

## 1.4.0rc5 · local preview

- Compare renamed test locals by their producers and uses. Repeated writes require identical bodies under a one-to-one rename. Fixture parameters remain distinct.
- Match equivalent identity, membership, scalar comparison and direct unittest assertions. Keep the distinction between exact values and truthiness.
- Look inside eligible same-file helper extractions and inlining. Flag a check that was replaced by a bare helper reference and preserve removed literal expectations when a comparison is repeated.
- Retry Windows sharing violations briefly when removing an isolated replay directory. An interrupted run still stays incomplete.
- These comparison changes apply to paired file reviews, including guard and PRs. Existing pytest snapshots keep their original format. Dynamic verification remains experimental.

## 1.4.0rc4 · local preview

- Share one deadline across all stages of trusted mutation replay. The default is 300 seconds. A timed-out comparison stays incomplete. Confirmed local evidence is retained.
- Avoid replacing a mutating receiver with a copy. Limit abnormal injected runs relative to their own clean controls and keep unrelated candidates available.
- Diagnose suspected missing dependencies, configuration conflicts, plugin requirements and nested import paths with `scopeaudit doctor --replay`.
- [RC4 guide](https://github.com/MemoryXzx/ScopeAudit/blob/v1.4.0/docs/rc14-4.md). Dynamic verification remains experimental. Continue running normal CI gates independently.

## 1.4.0rc3 · local preview

- Rank distinct failure mechanisms using observed branch and value differences. Position-aware local variable edits require matching bytecode and AST coordinates.
- Inspect the effective pytest profile, omitted reporting flags and missing imports. Use `--replay-profile native` to retain project options or `--import-root` for an explicit snapshot-relative import directory.
- Allocate `--project-limit` across confirmed local losses. The new adaptive policy can try a different mechanism after compensation and stop when the same question is resolved. `--project-order ranked` provides the fixed order.
- [Dynamic verification](https://github.com/MemoryXzx/ScopeAudit/blob/v1.4.0/docs/rc14-3.md) remains experimental. Execution requires explicit trust. Keep your normal CI gates enabled.

## 1.4.0rc2 · local preview

- Trace checked attributes, keys and tuple positions through local definitions and observed call sites. Compare short-circuit decisions and optional input effects.
- Adjust scheduling for large parameter groups. Keep the time budget independent of the five-millisecond scoring floor. Compare `--strategy no-family` and `--strategy rc1`.
- Reuse a clean pytest supervisor for sequential Linux proofs. Each trial gets its own child process and temporary working tree. Use `--launcher fresh` for an independent interpreter. Dynamic verification remains experimental and requires explicit trust.
- Keep constant returns and the predicates controlling them at equal slice priority. [RC2 guide](https://github.com/MemoryXzx/ScopeAudit/blob/v1.4.0/docs/rc14-2.md)

## 1.4.0rc1 · local preview

- Rank omitted tests using measured case times, changed lines, local context and execution diversity. Inspect two-pass estimates with `selection verify --budget-ms`. Legacy ordering remains available.
- Generate boundary offsets and 14 new value transformations. Show bilingual review suggestions without editing files.
- Opt in with `--project-limit 1` to check a local fault using default discovery and, when needed, a clearly labeled partial fallback. The local outcome and exit code remain independent.
- [Dynamic verification](https://github.com/MemoryXzx/ScopeAudit/blob/v1.4.0/docs/rc14.md) remains experimental and requires explicit trust to execute. Public distribution and the DOI stay at the previous stable release.

## [1.3.0](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.3.0) · 2026-12-29

Upgrade with `python -m pip install --upgrade pytest-scopeaudit` in a Python 3.11+ project environment. The CLI and pytest plugin ship together. Static review and the read-only GitHub Action do not run project tests.

- Save a full passing run with `python -m pytest --scope-save=unit`. Detect changed inputs during and after testing with `--scope-check=unit` and `scopeaudit selection audit --baseline unit`.
- Explain omitted tests using dependency paths and the lines each test previously executed. Keep file-level candidates when line evidence is missing. Use `--scope-no-case-index` at save time for file-only evidence.
- Support opt-in local xdist aggregation, thread handoffs, pytest subtests, evidence-aware agent hooks and the read-only `scopeaudit_selection` MCP tool.
- **Dynamic verification remains experimental.** Selection reruns and paired fault replay preview plans by default. Only use `--trust` for reviewed code and dependencies in an isolated, credential-free environment. A trusted trace can follow removed checks, compare both suites’ paths, and propose faults such as removing a conversion or losing the sign of a refund. `--static-slots` keeps eligible static proposals in the same budget.
- Preserve line observations for later callers of one-line functions on Python 3.13+. Bound very long pytest IDs in saved evidence. Keep older baselines readable, and save a new one for current line-level evidence. Automated reruns still refuse redacted aliases.

**中文说明**　1.3 可核对运行期间与结束后的输入变化，按历史执行行解释漏跑候选，并支持本地 xdist 和编程助手的证据检查。升级后建议用新名称重新保存一次完整通过的测试。**动态验证仍为实验性功能**，仅在可信隔离环境显式添加 `--trust`。局部反例需结合其他测试和项目完整运行判断。

[English guide](docs/1.3.md) · [中文使用指南](docs/1.3-使用指南.md) · [Evaluation](docs/validation-1.3-rc4.md) · [评测结果](docs/validation-1.3-rc4-zh.md) · [Compare 1.2.0 to 1.3.0](https://github.com/MemoryXzx/ScopeAudit/compare/v1.2.0...v1.3.0)

## 1.3.0rc4 · local candidate

- During trusted discovery, compare which fixed operations would affect earlier and later observations. New edits target, for example, sign handling, type conversions, defaults, string transformations and ordering. Reports omit runtime values.
- Keep eligible preview choices in the traced budget with `--static-slots`. Show how many were available and retained. Follow local nested functions and implicit operations inside loops.
- Integrate the RC3 follow-up for passing pytest subtests and worker handoffs. Include an uncertain worker candidate within each four places when direct line hits are available.
- Reduce duplicate callbacks on repeated lines and rearm hot code at case and shared-setup boundaries. Keep file-only saves via `--scope-no-case-index`.
- Keep monitoring entry callbacks on Python 3.13+ where disabling an inline function's entry could hide later test callers. This compatibility fix followed a failed synthetic completeness check.
- Bound very long pytest IDs in saved evidence, preserving the identity of each case across runs. Read old inventory keys after checksum verification and keep the manual rerun requirement for large IDs.
- Add a refund scenario to `tools/try_trace.py`. All trusted dynamic replay remains experimental.
- [Study and limitations](docs/validation-1.3-rc4.md) · [中文验收报告](docs/validation-1.3-rc4-zh.md)

## 1.3.0rc3 · local candidate

- Follow removed checks through local helpers and function-scoped fixtures during trusted discovery. Compare executed lines and transitions on a fixed implementation. Replay remains experimental.
- Store bounded case-level observations on a full pytest save. See baseline lines in selection reports. Use `--include-deferred` to widen the replay queue or `--scope-no-case-index` for file-only saves.
- Preserve broader candidates on shared setup, changed line counts or incomplete evidence. Continue to read older file-level reports.
- Include `tests.py` in default discovery. Reuse parsed code, call edges and fault descriptions within one planning session.
- Prevent importing a one-line function from counting as a call during mutation replay.
- [RC3 evaluation](docs/validation-1.3-rc3.md) · [中文使用指南](docs/1.3-使用指南.md) · [English guide](docs/1.3.md)

## 1.3.0rc2 · local candidate

- Trace removed checks from their assertions. Resolve unique wildcard exports, straight-line assignments, shared test instances and selected overrides of inherited methods.
- Propose seven additional source-pinned mutations and use shared nested call paths in trusted trace mode. A matching source line is a hypothesis. Confirm loss with paired execution and clean controls.
- Reuse simple import syntax and identical test structures after byte checks. Resolve file paths again and keep the closing read. Old baselines remain readable.
- [RC2 measurements](docs/validation-1.3-rc2.md) · [中文使用指南](docs/1.3-使用指南.md) · [English guide](docs/1.3.md)

## 1.3.0rc1 · local candidate

- Record project input digests before test collection, refuse drifting baselines and recheck stored evidence after edits.
- Audit omissions independently of the selector. Trace a short dependency path and optionally replay selected candidates twice in fresh Python interpreters. **Selection replay and mutation verification are experimental.**
- Add explicit local xdist aggregation, optional per-test call observation, agent evidence policies, a read-only MCP selection tool and bilingual inventory summaries.
- Follow locally aliased calls, simple returned temporaries and selected star exports when planning faults. Prefer diverse sites in the adaptive budget.
- [English walkthrough](docs/1.3.md) · [中文说明](docs/1.3-使用指南.md) · [Measurements and limitations](docs/validation-1.3.md)

## [1.2.0](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.2.0) · 2026-12-27

Upgrade with `python -m pip install --upgrade pytest-scopeaudit`. Python 3.11+ and Git are required. Existing guard commands and the read-only Action remain available. No hooks or replay jobs are enabled by installation.

**Dynamic verification remains experimental.** Review both versions and their dependencies in an isolated environment without credentials before using `--trust`. A static plan executes zero tests.

- Follow saved checks through local assignments, selected pytest fixtures, factories, inheritance, properties, type evidence and up to five additional calls. Inspect the chain and preflight limits in a static Git preview.
- Generate predicate-specific faults for numerical, textual, sequence, mapping, boolean and exception checks. Optional execution, direct-call tracing, compensation search and concurrent paired replay remain **experimental** and require explicit trust.
- Declare selected non-Python test data before a guard begins. Review changes to data separately. Preview a restricted committed snapshot with `--python-only`.
- Add the staged gate and pre-commit manifest, project-level hook adapters and five read-only MCP tools. New signals cover validation workflows, suppressions, snapshots and bounded implementation patterns.
- Review one accepted finding with an expiry. The PR helper previews a single comment offline. Its optional write workflow lives outside active workflows.
- Download the bilingual offline guide, independent static Action package and VS Code 1.2.0 extension from GitHub Releases.

Read [the guide](docs/1.2.md), [中文指南](docs/1.2-使用指南.md), [measurements](docs/validation-1.2.md) and [distribution checklist](docs/marketplace-1.2.md).

**中文说明。** 1.2.0 增加提交门禁、编程助手钩子、只读 MCP、快照与 CI 变化检测，以及带截止日期的单条复核记录。支持按需读取 Git 源码、选择测试数据和根据断言生成针对性故障。**动态验证仍为实验性功能。** 预览计划不会运行项目测试。仅在审阅代码和依赖后，在可信、隔离且无凭据的环境中使用 `--trust`。

## [1.1.0](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.1.0) · 2026-12-27

Upgrade with `python -m pip install --upgrade pytest-scopeaudit`. Run `scopeaudit --version` and `scopeaudit demo --out demo-pr` to check the installation. Python 3.11+ and Git are required.

### Static review and integrations

- Added workspace guard snapshots, bilingual diagnostics and a project doctor. Default checks compare saved files without changing the index or running tests.
- Added cross-file helper review, mock call-history explanations, boolean condition and sequence checks, plus focused warnings for swallowed assertions, unreachable checks and constant test doubles.
- Improved GitHub summaries, caller locations, per-policy ordering, report navigation and immutable Git reads. The Action keeps read-only permissions. Added `blocking`, `directional` and `omitted` outputs.
- Added VS Code start, check, preview, trusted verification and clear commands for the default guard.
### Experimental automatic dynamic verification

- `scopeaudit guard prove` and `scopeaudit prove --auto` preview targets, selectors and candidate faults. `PLANNED` indicates that no tests were executed.
- `--trust` permits paired execution on the same implementation. Use it only in an isolated environment after reviewing the code and dependencies. `--stop-on-loss` ends the search for additional faults after the first repeatable local loss. `--compensate` searches for other tests that catch it.
- Static review is the recommended default. In [the study](docs/validation-1.1.md), the ordinary holdout stayed at 73/75 detections. The mock-focused follow-up added four detections. The early-exit option reduced process launches from 348 to 208 on a separate controlled workload.

### 中文说明

- 新增工作区测试保护、跨文件辅助函数分析、Mock 调用约束解释和 `scopeaudit doctor` 环境检查。PR 报告支持跳转到改动前后及调用位置，VS Code 也可启动保护和检查改动。
- **自动化动态验证为实验性功能。** 默认仅生成计划。只有显式传入 `--trust` 才会执行项目代码。请在隔离环境中使用已审查的代码和依赖。GitHub Action 保持只读静态审查。
- [中文使用指南](docs/保护模式.md) · [评测结果及局限](docs/validation-1.1.md)

## 1.0.0

- Run the base-policy review locally with `scopeaudit pr`. Try `scopeaudit demo` without a remote repository and inspect individual findings with `scopeaudit rules`.
- English by default, with Chinese CLI, Action, editor and pytest reports. Review IDs remain independent of language.
- Compare simple fixed counter changes, pytest tolerances and NaN acceptance. Track unittest rounding and explicit deltas separately. Identical pytest imports do not disable the rule.
- Split historical research artifacts out of the product tree. Retain the original evaluation bytes and verification instructions. Add distribution checks for licensing, version alignment and package contents.
- Runtime mutation replay and compensation search remain experimental. Use only with trusted code. [Evaluation and limits](docs/validation.md) · [Security](SECURITY.md).

## v1.0.0-rc.1

- 新增根目录项目设置及已知问题基线。快照与差异分开抵扣，计数匹配，支持换行移动和跨版本 Python 语法结构指纹。静态基线不改变实际测试执行结果。
- 复合 Action 支持 PR、差异和快照视图。目标提交决定策略，输出新增、已知、忽略、可点击位置、Markdown、HTML、JSON 及 SARIF。只使用只读 Git 权限。
- 识别部分局部赋值、简单辅助函数、顺序与重复次数变化。改进重名测试、异常检查对齐和布尔类型处理。直接对同一成员生成器改用 `all` 的简单修复可识别为信息项，并继续检测同一用例中的其他删除。
- VS Code 本地预览扩展 0.99.1 随引擎 1.0.0rc1 发布候选包。更新项目配置可重新应用规则。新增无依赖 PR 演示。
- [完整验证和已知限制](docs/验证RC1.md)包括新项目对照和独立的历史动态复验。CLI 冷启动与单文件重扫存在耗时回退。公开仓库现已采用 MIT 许可证。

## v0.9.0

- 修复动态偏移、空白归一化、行尾拼接、布尔返回值、旧式 unittest 断言与字段存在性替换的方向判断。加入时长边界、序列顺序和 test_ 类的复核。
- 合并 Git 对象读取和多次 AST 分析，默认显示方向结果，新增单文件检查。
- 编辑器新增当前文件、HEAD 快照、优先筛选、全量搜索、差异跳转和有上限的进程内摘要复用。
- 归档两轮项目留出与版本对照，不改写旧实验。

## v0.8.0

- 引入按分支、检查对象和赋值上下文对齐的完整文件分析，增加符号操作数、内置异常元组和数值常量推断。
- 支持 diff --snapshot 单提交审查和 --fail-on-directional 退出策略。
- 增加独立项目集上的版本对照、完整文件定位核验以及第三方测试改进案例。

## v0.7.0

- 新增补偿测试发现，支持预算、候选目录限制、单用例核验和两轮扩围复验。
- 新增 PR 静态审查 Action，与编辑器共享只读扫描入口。
- 新增 VS Code 预览扩展、真实历史案例、版本对照和独立运行证据。

## v0.6.0

- 新增可信 JSON 故障替换、文件摘要和行位置校验。缓存按替换范围隔离。
- 将实测循环内的额外耗时按用例分摊，外层准备时间单独估计。缺少计时信息时沿用原估算。
- 跟踪 CSV 字段上限的跨测试变化及导入别名，补充原有反例回归。
- 新增项目实测、范围扩大反证和开源工具对照。

## v0.5.0

- 增加 38 个 Git 项目的断言改动语料、标签、无标签输入恢复、分项目评测和分组重采样。
- 增加局部断言放宽、收紧、双向变化判别，保留原始 AST 提示。
- 新增 `--impact adaptive`。按正常执行成本在至多 8 个目标行内动态规划，合并满足前置关系的候选并共享干净对照。加入失败退避、decimal 输入对照和部分动态资源保护。
- 提供独立 v0.4 对照、六项目验证、规模复验和消融。历史 v0.3、v0.4 数据仍按原版本归档。

## v0.4.0

- 在干净对照中分别构建新旧测试的有向依赖图。支持反向多源 BFS、显式前置声明、未知依赖回退和成本估算。
- 新增 `--impact graph`、`--impact graph-auto`、`--sites` 和 DOT 图。HTML 展示选测计划、回退原因与实际证据来源。
- 区分完整范围与选测的历史。校验子集原序、资源和行覆盖投影。保护变化仍需完整复跑确认。
- 增加 Python 3.12 及以上的监测后端和 3.11 跟踪回退。真实项目固定提交进行九种配置交叉对照，另附八组依赖反例。仅对研究样本负责。
- 保留 v0.3 独立评分与实验档案。

## v0.3.0

- 新增独立评分命令 evaluate。支持 80 对开发样例、280 对扩展样例、外部预测、标签剥离、逐类指标和误差分析。
- 新增显式循环样例缩减提示。diff --witness 可以寻找单变量反例、额外输出局部断言例子；保留原始规则结果。
- prove 新增单侧历史复用、执行前缀选测和独立完整复核。默认仍按指定范围完整执行。历史记录不会作为确认保护下降的唯一依据。
- 新增顺序依赖失败案例、真实连续提交回放、可复现实验脚本和离线看板。
- 上一版的 192 项自动测试保留，本版扩充至 253 项，涵盖缓存失效、复核差异、筛选回退、外部预测、局部反例和不执行用户输入等场景。

## v0.2.0

加入 AST、Git 快照对照和受控配对变异实验。支持在相同产品代码上比较旧测试和新测试。

## v0.1.0

实现 pytest 清单基线、执行阶段、范围差异、JSON 与 HTML 报告。
