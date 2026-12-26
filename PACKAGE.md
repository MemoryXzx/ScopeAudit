# ScopeAudit

Review Python test changes in Git. A change can leave a suite green while broadening an assertion. ScopeAudit compares conditions, points to callers of simple helpers and offers a concrete example when possible.

[Getting started](https://github.com/MemoryXzx/ScopeAudit) · [Source](https://github.com/MemoryXzx/ScopeAudit) · [Report a problem](https://github.com/MemoryXzx/ScopeAudit/issues)

## Try a review

The installed command includes a local demonstration. It creates two temporary commits with a simulated policy and writes the review files to a new directory.

```bash
scopeaudit demo --out demo-pr
```

Open `demo-pr/review.html`. The demo includes a helper that now accepts 81 instead of stopping at 80, an assertion that lost checks for duplicate items, one accepted problem and one ignored finding.

## Use it in a Git repository

```bash
scopeaudit diff --staged
scopeaudit diff --snapshot --head HEAD
scopeaudit pr --base origin/main --out review-pr
scopeaudit rules generator_assert
```

The PR command needs both revisions and enough history to find their merge base. It reviews committed changes against the target branch policy. The default is advisory. Use `--fail-on directional` after reviewing your own results. New reviews can produce HTML, Markdown, JSON and SARIF. English is the default, with Chinese available via `--lang zh`.

Static review uses Python's standard library and Git. It does not require an AI service or execute target tests. A flag does not prove a regression. Dynamic mutation checks and pytest inventory checks execute project code. Run them only on trusted revisions and dependencies in an isolated environment.

Python 3.11 or later is required. Licensed under MIT.
