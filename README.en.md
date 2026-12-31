# ScopeAudit

[![PyPI version](https://img.shields.io/pypi/v/pytest-scopeaudit?label=PyPI)](https://pypi.org/project/pytest-scopeaudit/)
[![Python versions](https://img.shields.io/pypi/pyversions/pytest-scopeaudit)](https://pypi.org/project/pytest-scopeaudit/)
[![Build and test](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/github/license/MemoryXzx/ScopeAudit)](LICENSE)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25839189.svg)](https://doi.org/10.5281/zenodo.25839189)

[Full guide](README.md) · [Protect an AI edit](docs/guard.md) · [简体中文](README.zh-CN.md) · [GitHub Actions](docs/actions.md) · [VS Code](vscode/README.md) · [Configuration](docs/config.md)

**Your tests still pass. What did they stop checking?**

ScopeAudit compares Python tests before and after an edit. **Static detection of weakened tests and Guard for AI coding sessions are the two core features of 1.4.** Both run locally without importing your project, running its tests or sending code to a model.

```diff
 def test_order():
-    before = fetch()
-    assert before["total"] == 3
-    assert before["paid"] is True
+    after = fetch()
+    assert after["total"] >= 3
+    assert after["paid"] is True
```

The new test accepts a total of **4**. ScopeAudit flags the relaxed comparison once and leaves the payment check alone. If you only rename the variable, this example stays quiet.

**Dynamic verification is experimental.** The static report gives you a question to review. A change in the specification or another test could explain it.

> **Local candidate 1.4.1rc1** fixes stale bytecode during trusted selection replay. From this checkout install with `python -m pip install .` for the static CLI or `python -m pip install ".[pytest]"` for pytest integration and execution. PyPI links below refer to 1.4.0. [1.4 guide](docs/1.4.md)

## Install and try it

Use Python 3.11 or later and Git. The [PyPI package](https://pypi.org/project/pytest-scopeaudit/1.4.0/) is `pytest-scopeaudit` and the CLI is `scopeaudit`. Run these commands in a fresh virtual environment.

```bash
python -m pip install --upgrade pytest-scopeaudit
scopeaudit --version
scopeaudit demo --out demo-pr
```

Open **`demo-pr/review.html`** to inspect the changed helper, its caller and an assertion that now misses duplicates. The demo uses a temporary Git repository. Its deliberate warnings are expected. Choose a new output directory each time.

[1.4.0 release notes](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.4.0) · [Offline guide](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.4.0/ScopeAudit-1.4.0-docs.zip) · [VS Code extension](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.4.0/ScopeAudit-1.4.0.vsix) · [Study and limits](docs/validation-1.4.md)

## Protect an AI coding task

A guard uses your saved files as its starting point, including unfinished test edits. Save your files and run these commands at the Git root.

```bash
scopeaudit guard start
# Let your coding assistant make the change. Save the files again.
scopeaudit guard check --out review-task
```

Open `review-task/review.html`. The default guard exits 1 when a change needs review and 2 if the scan cannot finish. Your files and Git index remain intact. When finished, run `scopeaudit guard clear` to remove the unencrypted test and configuration snapshot from the local Git directory.

See the [complete session](docs/guard.md) and [agent instructions](examples/AGENTS.md.example). Optional [automatic verification](docs/automatic.md) is **experimental**.

Version 1.4 follows supported local renames, equivalent Python and unittest checks, and simple helper extractions within a file. It distinguishes some repeated assertions after reassignment and can flag a helper referenced but never called. Custom methods, nested scopes and split tests still need review.

## Audit a trusted pytest run

Capture a complete passing run under a new name, then compare the next run in the same environment.

```bash
python -m pytest --scope-save=unit
python -m pytest --scope-check=unit --scope-html
scopeaudit selection explain --baseline unit
```

The report links omitted tests to previously executed lines and flags changes in observed inputs. Use `scopeaudit gate` to review staged test edits and `scopeaudit pr --base origin/main --out review-pr` for committed changes.

**Dynamic verification remains experimental.** `scopeaudit selection verify --baseline unit` and `scopeaudit prove --auto --trace --base HEAD~1` only preview a plan by default. Add `--trust` only after reviewing all code and dependencies in an isolated environment without credentials. A counterexample is specific to the tested scope.

## Evaluation

We compared 1.4 RC4 and RC5 on complete test files. On 49 additional refactors from 44 repositories selected for equivalent checks, the default review flagged 39 and 5 file pairs respectively. Both flagged all 124 previously studied test rollbacks. A warning can identify the wrong line. These selected samples cannot establish precision, recall or accuracy on ordinary pull requests.

[Method, cases and limitations](docs/validation-1.4.md) · [Recount the observations](docs/evidence.md)

Found a false alarm or a missed change? [Share a minimal reproducer](https://github.com/MemoryXzx/ScopeAudit/issues/new?template=incorrect-result.md) with sanitized before and after tests and the command you ran.

## Cite ScopeAudit

If you use ScopeAudit in your research, cite the version you used. The [CITATION.cff](CITATION.cff) file provides machine-readable citation metadata.

<!-- scopeaudit-citation:start -->
Xu, Z. (2026). *ScopeAudit* (Version 1.4.0) [Computer software]. Zenodo. [https://doi.org/10.5281/zenodo.25839189](https://doi.org/10.5281/zenodo.25839189)
<!-- scopeaudit-citation:end -->

To cite the project as a whole, use the [all-versions DOI](https://doi.org/10.5281/zenodo.25783891), which resolves to the latest archived version.

[Selection and replay](docs/1.3.md) · [Full English guide](README.md) · [中文指南](README.zh-CN.md)
