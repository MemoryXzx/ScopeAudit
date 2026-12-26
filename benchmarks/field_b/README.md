# 历史测试变更复验 B 组

在 6 个公开仓库中选了 7 个仅测试文件有差异的 Git 父子提交对。9 个配置含同一提交的不同范围和故障。先用独立的 pytest 子进程判定，再用 0.6.0 的 `Plan(edit=...)` 和 `impact="adaptive"` 交叉复验。每个故障都针对原变更丢弃的行为手工设计，不使用测试名、版本判断或执行次序来影响变异。候选定位和试跑是探索性的。这不是随机抽样或独立盲测，不能据此推算一般检出率。

## 逐组结果

正常对照一栏是旧测试和新测试分别通过的顶层 pytest 条目数。所有原始测试均未编辑。双侧产品文件的 Git blob 相同，独立验证要求正常与变异各执行两次，独立进程及全新目录，每侧清单摘要和跳过集合不变，确认加载指定本地源码并命中修改行，失败标识重复一致。

| 提交与范围 | 正常对照 | 故障与上游动机 | 独立判定 / 0.6.0 |
|---|---:|---|---|
| [dateutil](https://github.com/dateutil/dateutil/commit/9947ea7f36346750ee7cd5004c4e8fccab31e6b4) 的 TZTest | 8 → 7 | 丢掉时区二进制标准时间标志，原提交移除实现细节检查。每侧另有 2 个跳过或预期失败 | LOSS / LOSS |
| [environs](https://github.com/sloria/environs/commit/6bf975ca45481e700bceadcf153ba046d92afecc) 的 TestEnvFileReading | 4 → 3 | 非递归读取忽略 verbose。上游为适应新版 python-dotenv 去掉警告检查，结果依赖本实验固定的 0.10.5 | LOSS / LOSS |
| [tomli](https://github.com/hukkin/tomli/commit/5c08d1caa4ca1c9ac76a47b2ae38c42b9f2422b0) 的 tests 目录 | 14 → 13 | 导入时把版本号补丁位改错。新套件迁移成可替换模块名，去掉与元数据比对的测试。变异行在收集期间命中，只能说明打包元数据保护发生变化 | LOSS / LOSS |
| [marshmallow](https://github.com/marshmallow-code/marshmallow/commit/2d1dbe0526d4c2ff451a10128df64c386fbf1fa4) 的两个 IP 字段方法 | 6 → 6 | 把接受范围缩到字符串，原先可传入地址对象。上游明确取消对非预期行为的检查。测试名和数量未变，仍丢失保护 | LOSS / LOSS |
| [iniconfig](https://github.com/pytest-dev/iniconfig/commit/9741850397e6f96a242a6f37c32de548ce55bc16) 的 test_iniconfig.py | 56 → 54 | 缺键时错误执行可调用默认值。提交改用静态类型检查，原运行时断言消失。独立驱动在 pytest 前加入本地 src，工具先导入 pytest，导致 iniconfig 被已安装版本占用，工具正确拒绝非本地目标 | LOSS / INCONCLUSIVE |
| 上述 marshmallow 同一提交的整个 TestFieldDeserialization 类 | 152 → 152 | 两轮旧侧都出现同一失败，新侧均通过，但无关参数化条目的清单摘要不稳定。此后选定全部直接命中 IP 修改行的 6 个条目复验，上面的阳性只对该范围负责 | UNSTABLE / INCONCLUSIVE |
| 上述 marshmallow 同一提交和两个方法，另一个故障 | 6 → 6 | 把类型限制误设为只接受 bytes，合法字符串在旧新两侧均被拒绝。保留为阴性对照 | BOTH_KILLED / NO_LOSS_OBSERVED |
| [Flask CLI](https://github.com/pallets/flask/commit/411dbb37e2e37943b6282365049c2a8cee4ac9e6) 的 test_cli.py | 55 → 54 | 将入口调用方法从 main 改成 run，旧侧模拟对象没有发现该故障，新侧不命中修改行 | UNCOVERED / INCONCLUSIVE |
| [Flask 实例路径](https://github.com/pallets/flask/commit/b06df0a792ceb5506da47e0c8fea09902c1058f9) 的 test_instance_config.py | 12 → 11 | 解析失败时用工作目录的上级。旧测试能发现，删除旧用例后新侧不再命中该行。保守口径下不算已证实的双侧命中阳性 | UNCOVERED / INCONCLUSIVE |

5 个独立确认的局部保护损失中，ScopeAudit 复现 4 个并拒绝 1 个。不能将它们理解为 5 个上游真实缺陷。所有配置都走了完整所选范围，不能用本组估算自适应选测提速。

## 核验和复跑

`official` 中的 72 次独立记录按 9 个配置分组，`decisions` 则含 ScopeAudit 的 50 次运行证据和显式编辑。运行 `python verify.py` 可脱机核对。该脚本不执行上游代码。

复跑环境为 Windows x64、CPython 3.11.18、pytest 8.4.2。在隔离虚拟环境中按 `pinned.txt` 安装依赖，并在一个公共目录下按项目名准备本地完整 Git 仓库。dateutil 仓库不带构建时生成的时区数据库，双方均从 python-dateutil 2.8.2 wheel 加入同一份时区数据，文件摘要保留在原始记录中，并显式加载 pytest_cov.plugin 注册上游标记。其余产品和测试文件来自各自提交。新范围的参数核对结果可能受 Python、平台或依赖影响。

从本目录运行，以下示例假定本地 Git 仓库位于 `../../../repos`。仅对已审查的来源和插件使用 --trust。这会以本机权限运行代码，临时目录不能隔离系统权限。建议在独立、无凭据环境中操作。

```powershell
python -m pip install -r pinned.txt
python replay.py ../../../repos --trust --out independent-repeat
python run_scope.py ../../../repos --trust --out adaptive-repeat
```

可使用 `--case marshmallow-ip` 等单独复跑，每次使用新目录。清单中的执行时间不用于性能比较。
