# Reproducing the release evidence

## 1.4.2

[Download the 1.4.2 validation archive](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.4.2/ScopeAudit-1.4.2-validation.zip) and run `python -I -B verify.py` after extraction. It checks the manifest and recounts anonymized static observations. See the [comparison design and limitations](1.4.2.md). The sample was used during development. The archive includes no upstream sources or personal review notes.

解压本版验证包后运行 `python -I -B verify.py`，即可离线核对校验和并复算匿名静态记录。详见[对照方法与局限](1.4.2.md#中文)。样本参与了开发，验证包不含上游源码或个人复核记录。

## 1.4.1

[Download the 1.4.1 validation archive](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.4.1/ScopeAudit-1.4.1-validation.zip). Extract it into a new folder and run `python -I -B verify.py` from that directory. The standard-library script checks the manifest and recounts saved observations. It does not execute upstream projects.

The 1.4.1 comparison reuses the 1.4.0 panels. On the two equivalent-refactor samples the review counts stayed at 0/142 and 5/49. On historical test rollbacks they stayed at 124/124. The cache reproducer is a separate controlled edit. Static alerts do not prove that an application can produce an example. Natural PR accuracy remains unmeasured.

解压后运行 `python -I -B verify.py` 离线复算。1.4.1 复用既有样本，陈旧缓存另有独立构造的复现测试。本轮不能证明一般 PR 中的检出率，历史严格见证与扩大验证仍以原始记录为准。动态验证仍为实验性功能。

## 1.4.0

Download the [1.4 review and replay records](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.4.0/ScopeAudit-1.4.0-validation.zip). Extract the archive into an empty folder. From the folder containing `verify.py` run `python -I -B verify.py` with Python 3.11 or later. This checks file hashes and recounts saved observations without network access, project imports or test execution.

[Study design and limitations](validation-1.4.md) · [中文方法与局限](validation-1.4-zh.md) · [Example reports](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.4.0/ScopeAudit-1.4.0-reports.zip)

解压后在 `verify.py` 所在目录运行 `python -I -B verify.py`。这能核对记录和统计，不会重新运行第三方项目。归档不含上游源码、私有工作区或未完成人工标注的 PR。

## 1.3.0

Extract [ScopeAudit-1.3.0-validation.zip](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.3.0/ScopeAudit-1.3.0-validation.zip) into a fresh directory. From that directory run `python -I -B verify.py` with Python 3.11 or later. The standard-library verifier checks file hashes and recounts the recorded cases and comparison arms offline. It does not fetch or run the upstream projects. The selection study uses a separate 12-test rerun budget.

The [English report](validation-1.3-rc4.md) and [中文报告](validation-1.3-rc4-zh.md) document how 41 new cases were selected, why they are distinct from the 24 development cases, and how verification changed after the primary comparison. The RC3 and RC4 measurements retain their original version labels. They describe simulated test rollbacks in real Git histories and do not estimate accuracy for arbitrary pull requests.

[Example reports](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.3.0/ScopeAudit-1.3.0-reports.zip) · [Offline guide](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.3.0/ScopeAudit-1.3.0-docs.zip)

## 1.2.0

Extract [ScopeAudit-1.2.0-validation.zip](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.2.0/ScopeAudit-1.2.0-validation.zip) and run `python -I -B verify.py` at its root. It preserves the original 1.2.0rc1 measurements and labels. The [evaluation](validation-1.2.md) separates static decisions, planning and repeated execution. [Sample reports](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.2.0/ScopeAudit-1.2.0-reports.zip) and the [offline guide](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.2.0/ScopeAudit-1.2.0-docs.zip) can be opened without installing the package.

## 1.1

Use the separate `ScopeAudit-1.1.0-validation.zip` and run `python -I -B verify.py` after extraction. Keep the archive line endings unchanged. It contains raw decisions, input hashes, labeled manifests and a local verifier. No upstream checkout, network or project execution is needed for verification. Review the [1.1 methodology](validation-1.1.md) before comparing denominators.

## Archived RC1 evidence

The product tree contains the analyzer, tests, integrations and user guides. Large historical fixtures have a separate download, `ScopeAudit-RC1-evidence.zip`. When publishing a release, include this file alongside the wheel. Its SHA-256 is `57afa01e5432bb5872d06378d6d24511d3d158d2c62c4691fa2b5c2ee4cf57dc`.

Extract the archive without changing line endings. Inside its root, run the following command with Python 3.11 or newer.

```bash
python -B tools/verify_evidence.py
```

The verifier checks the historical measurements offline, including the file-level study and paired runtime results. It does not execute third-party tests. The [original source snapshot](https://github.com/MemoryXzx/ScopeAudit/tree/a433fade86f91d46fa9a105b050267a673430803) remains available in Git history. Its import normalized line endings in 725 files, so a fresh Git checkout alone cannot reproduce all byte digests. The evidence archive retains the original line endings. Every tracked file was compared with the imported revision, including its MIT license.

For a smaller Git checkout use `git clone --depth 1 https://github.com/MemoryXzx/ScopeAudit.git` after the lean tree lands. The earlier commits remain in full clones.

See the [1.0 validation notes](validation.md) for the later two-panel study, including the unsuccessful first comparisons and replays.

## What was measured in RC1

The 1.0 RC1 study sampled 293 changes across 48 Python projects. It compared entire file pairs and scored findings at a single annotated target per change. A single AI annotator classified 220 changes and left 73 unresolved. Out of 62 labelled weakenings, RC1 identified 59, compared with 58 for 0.9. Excluding deletion, RC1 identified 32 of 35. There were no false positives on the 158 labelled negative targets. Three unresolved targets also received a directional warning. These observations cannot estimate the precision of all findings a reviewer would see in a complete pull request. The improvements were small and the repo-level bootstrap interval included zero.

[Original results dashboard, Chinese](实测RC1.html) · [Original methodology and limitations, Chinese](验证RC1.md)
