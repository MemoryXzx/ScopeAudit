# Zenodo release automation

[Workflow](../.github/workflows/zenodo.yml) · [Run or repair](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/zenodo.yml) · [Zenodo series](https://doi.org/10.5281/zenodo.25783891) · [中文说明](#维护说明)

Publish a **stable** GitHub Release using a tag such as `v1.4.0` on a commit from `main`. The tag must match the version of `pytest-scopeaudit` in `pyproject.toml`. Keep the usual release and PyPI checks. A push, an unpublished draft or a GitHub pre-release will not update Zenodo or the citation. Publishing an old version cannot roll the citation back.

## How it runs

1. A published release requests [Publish to PyPI](../.github/workflows/publish.yml). The archive workflow listens for that request on `main`. It only handles runs originating from this repository's `release` event. It does not wait for PyPI to succeed. If the workflow name, path or release trigger changes, update the listener too.
2. A read-only GitHub job verifies the release, tag, commit, project and existing Zenodo series. It archives the exact tagged source using `git archive`. The archive contains the files as they existed at release time. It excludes the Git database, working tree and separate release assets. The tag is never moved.
3. The job creates a new version in Zenodo under concept DOI `10.5281/zenodo.25783891`. It carries over the release date in UTC, repository, MIT license, Python language and project authorship. The initial deposit was made manually. Keep the native Zenodo GitHub integration **off** for this repository to avoid a second series.
4. Before publishing, the workflow checks the draft's identity and downloads its single uploaded file to compare bytes. Once published, it verifies the DOI, file list and contents against the release commit. An existing matching version is reused.
5. A separate job without the Zenodo secret writes only `CITATION.cff`, `README.md`, `README.en.md` and `README.zh-CN.md` on `main`. It preserves the concept DOI and edits the badge and the bounded citation block. Keep the HTML markers around each reference. Other release-specific README instructions still belong in the normal release preparation.

Starting with 1.4.1 the tag carries the new version, release URL and concept DOI. Keep the two exact CFF comment markers for commit and DOI until the workflow replaces them. Earlier tags may still cite the preceding release. Use the updated `main` citation or the version DOI on Zenodo. The workflow never republishes the GitHub Release or PyPI package.

## Review and recovery

- In **Actions → Archive release on Zenodo → Run workflow**, select `main` and enter the published tag. Leave `apply` off to verify access and a published archive or preview a new one. No deposit or GitHub update is made in this mode. You can also check public evidence locally with `python -I -S tools/zenodo_release.py preview v1.3.0` in a full checkout with tags.
- If a release was published by an automation that did not start the PyPI workflow, or the run failed before publication, inspect the log and the Zenodo dashboard. For a missing release with no draft, run with `apply` on. If a matching version is already public, this only repairs stale citation files. A concurrent change to `main` can reject the push. Rerun on current `main`. Do not force-push or create a replacement release.
- If a draft was left after the metadata update, enter its numeric `resume_draft` ID with `apply` on. A mismatched or unidentifiable draft, a partial file, or a different source stops the job. Review such drafts in Zenodo. The automation never discards drafts or deletes submitted files. Check for a completed publication before retrying after a timeout.
- The `zenodo` GitHub environment is restricted to `main`. Its `ZENODO_TOKEN` needs only `deposit:write` and `deposit:actions`. Zenodo grants these permissions at the account level. Protect write access to `main`, review changes to workflows and scripts, and rotate the environment secret if needed. Never put it in source, inputs or logs. The citation job uses the built-in GitHub token.
- For a change of author, institution, license or project ownership, review [the upload metadata](../tools/zenodo_release.py), `CITATION.cff` and the Zenodo record together. Run `python -m pytest tests/test_zenodo_release.py` for the offline protocol tests.

## 维护说明

按原流程在 GitHub 发布正式版即可。使用 `v主版本.次版本.修订号` 标签，例如 `v1.4.0`，标签对应的提交须属于 `main`，并与包版本一致。草稿、单独推送标签和标记为 Pre-release 的版本不会改写引用信息。工作流由发布事件启动的 PyPI 任务触发，两者分别完成。请保留原工作流的名称、路径和触发条件。

新版本归入[原 Zenodo 项目](https://doi.org/10.5281/zenodo.25783891)。请保持 Zenodo 自带的 GitHub 同步开关关闭。工作流会核对上传文件和公开记录，然后把新版本 DOI、版本号、日期、提交号及引用示例写回主分支。原标签和已经分发的包保持不变。自 1.4.1 起，发布前的引用文件填写新版本和项目总 DOI，提交号和版本 DOI 处的两行 zenodo-sync 注释由归档任务替换。完整 Release 文案和首页非引用区的更新仍按原发布流程进行。

如需复查，可在 [Actions 页面](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/zenodo.yml)选择 `Run workflow`，指定 `main` 和已发布标签。不勾选 `apply` 时只读核验。确认需补发或补写引用后勾选 `apply`。若任务中断，请先查看 Zenodo 是否已经发布或留下草稿。只有内容与版本、提交相符的草稿可以用 `resume_draft` 继续。流程不会帮你删除其他草稿。