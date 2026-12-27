# ScopeAudit 1.2 分发与验收清单

[GitHub Release](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.2.0) 提供离线工具与材料，[PyPI](https://pypi.org/project/pytest-scopeaudit/1.2.0/) 提供 Python 包。下列命令仅重建和检查本地文件。Marketplace 上架需要单独操作。

## 1. 本地重建

在干净的 Git 检出中使用 Python 3.11+、Git、Node.js 及本地可用的 VSCE。准备 `build`、`setuptools>=77`、`twine` 与[开发依赖](../CONTRIBUTING.md)。每次构建请使用新目录。`--vsce` 也接受本地 VSCE CLI 的 JavaScript 文件路径。

```bash
python -m build --outdir candidate
python -I -B tools/check_release.py --tag v1.2.0 --dist candidate
python -m twine check --strict candidate/*.whl candidate/*.tar.gz
python -I -S -B tools/build_site.py --out candidate/guide
python -I -S -B tools/package_action.py --out candidate/review
python -I -B tools/package_editor.py --out candidate/ScopeAudit-1.2.0.vsix
python -I -S -B tools/check_candidate.py --site candidate/guide --action candidate/review.zip --vsix candidate/ScopeAudit-1.2.0.vsix
```

- 在新的 Python 环境安装 wheel。检查 `scopeaudit --version`、`scopeaudit demo --lang zh --out demo-pr` 和 `python -m pytest -q`。用第二个干净环境从 sdist 重建，确认钩子、文档资源和图标齐全。
- `tools/check_candidate.py` 对照源码逐文件核对站点、独立 Action 和可选 VSIX。不要把 VSIX、Action、实验数据或源码仓库压缩包交给 Python 包上传工具。
- 另附的实验材料可以离线复算。见[评测说明](validation-1.2.md)。上架前复核权限、文案、展示图、协议、标识和实际发布对象。

## 2. GitHub Actions Marketplace

阅读 [GitHub 官方要求](https://docs.github.com/en/actions/how-tos/create-and-publish-actions/publish-in-github-marketplace)。本项目主仓库同时包含 CLI、研究说明和 VS Code 源码。独立 Action 包仅包含根级元数据、README、MIT 许可、隔离入口和静态分析所需模块，便于单独托管。**这份 ZIP 不是 Marketplace 的直接上传入口。**

- 先用[独立示例](../distribution/action.md)在可信基点下试用。用 `tools/check_action.py` 在有 Git、Python、PyYAML 和 POSIX shell 的机器上核验输出、SARIF 与门禁。建议保留仅允许读取内容的权限。
- 如准备上架，由所有者选择目标仓库，确认唯一名称、图标、描述和开发者协议。GitHub Release 可以独立于 Marketplace 使用。
- 公开后才把消费方示例中的本地引用换成实际审核过的完整提交 SHA。普通 PR 工作流无须写权限。单条评论功能是[显式开启的独立步骤](PR审查.md)。

## 3. VS Code Marketplace

扩展标识为 `scopeaudit-local.scopeaudit`，VSIX 和内置引擎版本均为 `1.2.0`。可通过 GitHub Release 下载安装。若将来更换发布者，会形成不同的扩展标识。请避免同时启用同名扩展。

使用[微软发布指南](https://code.visualstudio.com/api/working-with-extensions/publishing-extension)核对已注册的 publisher ID 和权限。若已有账号，在构建和校验命令中同时给出 `--publisher YOUR_ID`。替换只影响构建暂存目录。工具无法证明账户归属，不会注册名称、保存凭据或上传。正式上架前还需核对预发布通道、最终版本号、图标、仓库链接、中英文设置及可信工作区提示。

## 4. 独立文档站

交付的目录是静态站点，包含中英文页面、脚本、样式、图标与 `.nojekyll`。将目录整体解压后查看 `index.html` 或 `en.html`。若浏览器阻止本地脚本，可在解压目录执行 `python -m http.server 8012 --bind 127.0.0.1`，打开 `http://127.0.0.1:8012/`。页面不依赖外部脚本、字体或统计服务。验收金额滑块、列表案例、接入配置切换和规则搜索。部署时只选择这个目录，不要上传实验工作区。本次没有启用 Pages 或绑定域名。

## 5. 发行后核对

检查 GitHub Release 附件与校验值，使用 PyPI 下载的 wheel 和源码包分别安装。验证中英文演示、真实 Git 对比及测试插件加载。动态验证仍为实验性功能，只在隔离环境中运行经过审阅的用例。
