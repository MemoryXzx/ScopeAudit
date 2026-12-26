# D 组　复跑 0.7 实验

[统计口径与已知限制](../../docs/实验0.7.md) · [提交索引](../../docs/evidence/v7/cases.json) · [原始筛选记录](../../docs/evidence/v7/exploration.json) · [离线核验器](../../tools/verify_v7.py)

## 先离线核对

在完整版根目录执行 `python tools/verify_v7.py`。它从逐次报告重建案例、统计、两个版本的变体判定、控制组摘要、失败集合、补偿轨迹、直接 pytest 记录以及扩围中的清单约束。`python tools/verify_evidence.py` 会额外检查旧实验、依赖和 wheel。两条命令均不启动上游测试，也不下载内容。哈希用于发现内容变化，独立可信性仍需靠重跑和人工审查。

| 位置 | 内容 |
|---|---|
| `legacy.json`、`cases.json`、`additional.json` | 原有 15、首批 39 和补充 5 个 head。指定项目、父子 SHA、故障、环境和范围。每条 link 可回到源提交 |
| `results` | 59 对同环境的完整起始范围报告。`local` 是 0.7，`v6` 是 0.6 |
| `controls.json`、`controls` | 6 个未观察到损失、8 个证据不足的对照，两版都保留。0.7 开启搜索但没有运行候选 |
| `search.json` | 初试 10 例与后续 12 例。`search-results/search` 及 `retest` 两轮，按相反顺序调度。主统计取后者 |
| `remainder.json`、`followup.json` | 其余 19 和 18 个案例的搜索配置，结果在 `wide` 和 `followup` |
| `pilot-alt.json` | Click 的 truncate-help 在 3.14 上额外复跑的两轮，位于 `alternate-search` 和 `alternate-retest`。主比较使用 3.11 |
| `names.json` | 仅按同名和路径选择，记录首选、重名文件数和候选池。既不同于路径首选也不同于综合首选的 3 个结果在 `byname` |
| `extra-budget.json` | 和 `search.json` 中首试未成功且仍有候选的 5 例合用。另补 20 例，预算 3 的独立重跑在 `expanded` |
| `widened.json`、`related.json` | 首轮扩大 28 例。当首轮不确定时，进一步保留 9 个较小但仍是严格超集的配置。结果在 `expansion` 对应子目录 |
| `modules.json` | 11 个窄范围的整文件附加实验，不另计数。结果在 `expansion/modules` |
| `direct` | 不导入检测器的直接 pytest 子进程记录。26 个补偿案例单独运行候选用例，26 个仍有损失的案例跑扩大范围，7 个仅复跑原范围 |
| `actions` | 59 个提交的静态报告、命令文件输出及任务摘要。四策略样本在 `docs/evidence/v7/policy-check.json` |

## 在隔离环境重跑真实项目

以下命令都从源码根目录启动。需要完整本地 Git 仓库，包含清单中的两个提交。`../repos` 下的目录名应与 `project` 字段一致，可同时传入多个父目录。工具从 Git 对象读取，不覆盖检出的工作树。核对提交、测试、根配置、依赖和故障说明。执行测试具有当前用户权限，建议使用不带令牌和个人数据、断网且资源受限的临时环境。只对审查过的内容传 `--trust`。

### 选择解释器与依赖

本组上游项目在 Windows x64 上运行。`environment` 只是实验环境编号。逐次 JSON 的 `python`、`pytest` 字段是版本依据。`314` 和 `6f` 用 CPython 3.14.7，其他使用 CPython 3.11.18。`611` 用 pytest 8.2.2，`314` 和 `6f` 用 9.2.0，其余用 8.4.2。新建与记录相符的独立环境，按 `environments/编号.txt` 安装。记录是当时环境快照，含部分非必要依赖，不能保证其他操作系统有对应构建。

- `window-frame` 依赖 `legacy_collections.py`，`strict-coercion` 依赖 `past_collections.py`。两者把早期 Python 的集合接口名称转回 `collections.abc`。将对应文件放入该临时环境的 site-packages，分组清单会在新旧两边显式加载。未修改上游的测试或产品源码。
- `dateutil` 和 0.6 的 B 组一致，固定 python-dateutil 2.8.2 中的时区数据，对称补入旧新快照并核对清单摘要。显式载入 pytest_cov.plugin 以支持上游配置。解释器、测试框架和包版本会改变旧项目是否能通过干净对照。
- 源码目录直接传入启动脚本。启用对应版本时将其 src 放在分析器的优先路径。pytest 子进程禁用插件自动发现。不要在不同项目之间混用试验环境。单独的全工具回归矩阵与这里的上游依赖矩阵用途不同。

### 例一，测试迁移与独立补偿

`strict-coercion` 来自 marshmallow 的 fa96767，使用 `v7vintage` 环境和上述兼容插件。命令需要并列的 v0.6.0 源码目录，否则只执行 0.7 的步骤。

```bash
python benchmarks/search_study.py ../repos --manifest benchmarks/field_d/additional.json --case strict-coercion --mode v6 --previous ../ScopeAudit-v0.6.0 --trust --out replay-a
python benchmarks/search_study.py ../repos --manifest benchmarks/field_d/additional.json --case strict-coercion --mode local --trust --out replay-a
python benchmarks/search_study.py ../repos --manifest benchmarks/field_d/followup.json --case strict-coercion --mode ranked --budget 1 --trust --out replay-a
python benchmarks/search_study.py ../repos --manifest benchmarks/field_d/followup.json --case strict-coercion --mode path --budget 1 --trust --out replay-a
python benchmarks/field_d/direct_replay.py ../repos --case strict-coercion --trust --out replay-direct
```

前三个带搜索或不带搜索的 0.7 调用均保留局部 LOSS。综合排序应能给出反序列化文件的独立失败用例。预算对照与召回率评估的分母不同。候选没有击中任何已验证见证时，只能按已尝试范围解释。

### 例二，扩大后仍有保护损失

`double-warning` 来自 more-itertools 的 01d140f，使用 `311`。注意第一条选择的是测试类，第二条验证的是完整测试目录，第三条从已存索引读取扩大后的选择器，独立核对四次执行。

```bash
python benchmarks/search_study.py ../repos --manifest benchmarks/field_d/cases.json --case double-warning --mode local --trust --out replay-b
python benchmarks/widen_study.py ../repos --manifest benchmarks/field_d/widened.json --case double-warning --trust --out replay-width
python benchmarks/field_d/direct_replay.py ../repos --case double-warning --trust --out replay-direct
```

扩围实验除了常规成对复跑，额外启动两个只跑原范围的干净对照，计在 `scope_check.additional_local_controls`，包含在外层 `wall_s`。只有两侧的原清单都保留、通过与跳过状态不变、相对顺序未变、均新增实际通过用例、同一变体保留完全一致的旧失败摘要时，才计为扩围后仍有损失。

### 其他对照

先准备全套本地仓库。`python benchmarks/name_baseline.py ../repos --out fresh-names.json` 只读 Git 和旧失败名，不运行上游代码。用生成的文件传给 `search_study.py --manifest fresh-names.json --mode ranked --budget 1`，额外指定仓库、单个案例、输出和信任开关即可限制到同名对照选择的文件。若想完全重跑每个候选，不必复用已有相同文件的记录。

`release-width` 与 `extensionless` 在三种排序中共用清单列出的目录限制，其余按默认发现规则搜索。预算 3 的补跑保留原选择器、故障和候选约束。输出目录使用新名称，脚本拒绝覆盖已有逐案记录。

直接 pytest 驱动复用了 B 组读取 Git 对象的工具，独立实现了快照拼装、故障替换和结果判定。主判定还要验证行命中与重复稳定性，直接驱动另外检查实际加载文件、源文件摘要与真实失败清单。两者共用数据，不能把交叉核验当成独立盲测。

### 来源与用途

完整包用于研究结果复核，不包含第三方完整仓库。各上游项目使用自己的许可证。公开分发前需要审查故障锚点中的源码片段、报告中的用例标识和离线依赖。公开候选版有意不带这些原始实验目录。
