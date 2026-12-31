# ScopeAudit

[![PyPI version](https://img.shields.io/pypi/v/pytest-scopeaudit?label=PyPI)](https://pypi.org/project/pytest-scopeaudit/)
[![Python versions](https://img.shields.io/pypi/pyversions/pytest-scopeaudit)](https://pypi.org/project/pytest-scopeaudit/)
[![Build and test](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/github/license/MemoryXzx/ScopeAudit)](LICENSE)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25783892.svg)](https://doi.org/10.5281/zenodo.25783892)

[Full guide](README.md) · [Protect an AI edit](docs/guard.md) · [简体中文](README.zh-CN.md) · [GitHub Actions](docs/actions.md) · [VS Code](vscode/README.md) · [Configuration](docs/config.md)

**Your tests still pass. What did they stop checking?**

> **Local preview 1.4.0rc5** follows local variable renames, equivalent assertions and selected helper refactors in paired reviews. A deleted or relaxed check can still trigger review. Dynamic verification remains experimental. Install the included wheel. Public links point to the stable release. [Examples and limits](docs/rc14-5.md)

ScopeAudit spots removed or weaker Python checks before you commit, accept an AI edit or merge a PR. Its pytest plugin also shows which tests were omitted and whether observed inputs changed. Static review runs locally without importing your project, running tests or contacting a model.

```diff
 def in_budget(cost):
-    return cost <= 80
+    return cost <= 120
```

The test still says `assert in_budget(total)`. ScopeAudit points to the helper and its caller, then gives you a value to investigate. **81 fails the old check and passes the new one.** Is that intentional?

## Install and try it

Use Python 3.11 or later and Git. The [PyPI package](https://pypi.org/project/pytest-scopeaudit/1.3.0/) is `pytest-scopeaudit` and the CLI is `scopeaudit`. Run these commands in a fresh virtual environment.

```bash
python -m pip install --upgrade pytest-scopeaudit
scopeaudit --version
scopeaudit demo --out demo-pr
```

Open **`demo-pr/review.html`** to inspect the changed helper, its caller and an assertion that now misses duplicates. The demo uses a temporary Git repository. Its deliberate warnings are expected. Choose a new output directory each time.

[1.3.0 release notes](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.3.0) · [Offline guide](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.3.0/ScopeAudit-1.3.0-docs.zip) · [VS Code extension](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.3.0/ScopeAudit-1.3.0.vsix) · [Study and limits](docs/validation-1.3-rc4.md)

## 1.3 in a trusted project

Capture a complete passing run under a new name, then compare the next run in the same environment.

```bash
python -m pytest --scope-save=unit
python -m pytest --scope-check=unit --scope-html
scopeaudit selection explain --baseline unit
```

The report links omitted tests to previously executed lines and flags changes in observed inputs. Use `scopeaudit gate` to review staged test edits and `scopeaudit pr --base origin/main --out review-pr` for committed changes.

**Dynamic verification remains experimental.** `scopeaudit selection verify --baseline unit` and `scopeaudit prove --auto --trace --base HEAD~1` only preview a plan by default. Add `--trust` only after reviewing all code and dependencies in an isolated environment without credentials. A counterexample is specific to the tested scope.

## Cite ScopeAudit

If you use ScopeAudit in your research, cite the version you used. The [CITATION.cff](CITATION.cff) file provides machine-readable citation metadata.

<!-- scopeaudit-citation:start -->
Xu, Z. (2026). *ScopeAudit* (Version 1.3.0) [Computer software]. Zenodo. [https://doi.org/10.5281/zenodo.25783892](https://doi.org/10.5281/zenodo.25783892)
<!-- scopeaudit-citation:end -->

To cite the project as a whole, use the [all-versions DOI](https://doi.org/10.5281/zenodo.25783891), which resolves to the latest archived version.

[Selection and replay](docs/1.3.md) · [Full English guide](README.md) · [中文指南](README.zh-CN.md)
