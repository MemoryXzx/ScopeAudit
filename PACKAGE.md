# ScopeAudit

**Your tests still pass. What did they stop checking?** ScopeAudit reviews Python tests before you accept an AI edit or merge a pull request. If a helper changes from `cost <= 80` to `cost <= 120`, the report shows where the check changed and why 81 now passes. Static review runs locally without executing project tests or sending code to a model.

[Getting started](https://github.com/MemoryXzx/ScopeAudit) · [Source](https://github.com/MemoryXzx/ScopeAudit) · [Report a problem](https://github.com/MemoryXzx/ScopeAudit/issues)

## Install or upgrade

Use Python 3.11+ and Git in a fresh virtual environment. The demo creates a temporary Git repository and saves the report in a new folder.

```bash
python -m pip install --upgrade pytest-scopeaudit
scopeaudit --version
scopeaudit demo --out demo-pr
```

Open `demo-pr/review.html`. The demo includes a helper that now accepts 81 instead of stopping at 80, an assertion that lost checks for duplicate items, one accepted problem and one ignored finding.

## Protect a coding task before the first edit

Save your files, then run `scopeaudit guard start` at the Git root. After you or a coding agent edits the files, run `scopeaudit guard check --out review-task`. This compares the saved workspace with the starting snapshot, including pre-existing local test changes. Inspect the report, then use `scopeaudit guard clear` when done. The snapshot contains unencrypted tests and settings inside the local Git directory.

See the [guard guide](https://github.com/MemoryXzx/ScopeAudit/blob/v1.1.0/docs/guard.md) or the [Chinese quick start](https://github.com/MemoryXzx/ScopeAudit/blob/v1.1.0/README.zh-CN.md).

## Use it in a Git repository

```bash
scopeaudit doctor
scopeaudit diff --staged
scopeaudit diff --snapshot --head HEAD
scopeaudit pr --base origin/main --out review-pr
scopeaudit rules generator_assert
```

The PR command needs both revisions and enough history to find their merge base. It reviews committed changes against the target branch policy. The default is advisory. Use `--fail-on directional` after reviewing your own results. New reviews can produce HTML, Markdown, JSON and SARIF. English is the default, with Chinese available via `--lang zh`.

## Automatic dynamic verification (experimental)

Try `scopeaudit guard prove` for a saved task or `scopeaudit prove --auto --base HEAD~1` for two commits. Both commands preview a plan without executing tests. `PLANNED` means no tests have run.

**Experimental.** Adding `--trust` runs project code with your account's permissions. Use only reviewed code, tests and dependencies in an isolated environment. Never enable trusted replay on unreviewed PRs. A reproduced local loss covers one injected fault. Other tests may still catch it.

[1.1.0 release notes](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.1.0) · [Verification limits](https://github.com/MemoryXzx/ScopeAudit/blob/v1.1.0/docs/automatic.md)

Python 3.11 or later is required. Licensed under MIT.
