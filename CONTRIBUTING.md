# 贡献与本地验证

先阅读 [安全边界](SECURITY.md)。当前为预览源码。在维护者确认许可、署名和贡献规则之前，请勿把这份预览当作已经提供开源授权的发行版。

## 复现和检查

在新的 Python 3.11–3.14 环境中使用 Git。仓库包含 pytest 插件，安装后可通过其入口自动加载。

```bash
python -m pip install -e . pytest-xdist pytest-rerunfailures ruff mypy build
python -m pytest -q
python -m ruff check .
python -m ruff format --check .
python -m mypy src
python -m build
node --test vscode/test/core.test.js
```

建议同时用 actionlint 检查 `.github/workflows/tests.yml` 和 `.github/workflows/scopeaudit.yml`。复合 Action 的本地试验见 [PR 审查指南](docs/PR审查.md)。也可以在新目录运行 `python -I -S tools/try_pr.py --out demo-pr` 检查项目配置、快照基线和 PR 门槛。

## 本地构建 VSIX

需要可用的 Node.js、npm 和支持当前环境的 VS Code。下面的命令把打包工具安装到当前项目之外，仅生成本地安装包。预览包没有发布者账户和市场链接，打包脚本仅为本地演示跳过缺少仓库与许可证的提醒。正式发布前应补齐许可、仓库、发布者信息并移除相应跳过选项。

```bash
npm install --prefix ../scopeaudit-pack --ignore-scripts --no-fund --no-audit @vscode/vsce@4.1.1
python tools/package_editor.py --vsce ../scopeaudit-pack/node_modules/@vscode/vsce/vsce --out dist/ScopeAudit-0.9.0.vsix
```

`tools/editor_checks.py` 接受 `--code`、`--vsix` 和 `--out`，分别传入 VS Code 应用程序的可执行文件路径、本地可信的 VSIX 和新建结果文件路径。脚本创建专用测试配置和临时 Git 仓库，在该进程中关闭工作区信任提示。它直接调用动态运行器，不能替代人工验收确认弹窗。不要把来自陌生人的包传入这个检查。

## 改动需要说明什么

提供小型、无敏感信息的 Git 复现，列出 Python、pytest、操作系统与预期。新规则应同时有命中、应当放过和无法判断的样例。修改选测或历史复用时，核对无缓存完整运行的用例清单、失败标识和耗时。修改补偿搜索时要覆盖超时、缺失候选、重名测试、共享状态、清单漂移和复验不稳定。

默认不执行未知仓库。公开问题中请勿包含凭据、完整私有测试清单或商业源代码。
