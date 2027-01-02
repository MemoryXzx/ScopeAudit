# ScopeAudit

[![PyPI version](https://img.shields.io/pypi/v/pytest-scopeaudit?label=PyPI)](https://pypi.org/project/pytest-scopeaudit/)
[![Python versions](https://img.shields.io/pypi/pyversions/pytest-scopeaudit)](https://pypi.org/project/pytest-scopeaudit/)
[![Build and test](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/github/license/MemoryXzx/ScopeAudit)](LICENSE)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25903785.svg)](https://doi.org/10.5281/zenodo.25903785)

**English** · [Protect an AI edit](docs/guard.md) · [简体中文](README.zh-CN.md) · [GitHub Actions](docs/actions.md) · [VS Code](vscode/README.md) · [Configuration](docs/config.md)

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

> **New in 1.4.2.** Removing one of two identical assertions can matter if an alias changed the object between checks. ScopeAudit follows more of these writes and recognizes more equivalent refactorings. [Example and limitations](docs/1.4.2.md)

## Install and try it

Use Python 3.11 or later and Git. The [PyPI package](https://pypi.org/project/pytest-scopeaudit/1.4.2/) is `pytest-scopeaudit` and the CLI is `scopeaudit`. Run these commands in a fresh virtual environment.

**Installation choice.** The static CLI and Guard have no third-party Python runtime dependencies. For the pytest plugin and trusted replay, use `python -m pip install --upgrade "pytest-scopeaudit[pytest]"`. If compatible pytest is already present, the plugin loads automatically.

```bash
python -m pip install --upgrade pytest-scopeaudit
scopeaudit --version
scopeaudit demo --out demo-pr
```

Open **`demo-pr/review.html`** to inspect the changed helper, its caller and an assertion that now misses duplicates. The demo uses a temporary Git repository. Its deliberate warnings are expected. Choose a new output directory each time.

[1.4.2 release notes](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.4.2) · [Offline guide](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.4.2/ScopeAudit-1.4.2-docs.zip) · [VS Code extension](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.4.2/ScopeAudit-1.4.2.vsix) · [Study and limits](docs/validation-1.4.md)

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

## Review your project

Run one of these commands from your Git repository.

| What do you want to check? | Command |
| --- | --- |
| Check Git, Python, test policy and shallow history | `scopeaudit doctor` |
| Saved changes against HEAD, including untracked tests | `scopeaudit diff` |
| Apply the directional gate to the proposed commit | `scopeaudit gate` |
| Only the changes staged for your next commit | `scopeaudit diff --staged` |
| Existing ineffective assertions in the latest commit | `scopeaudit diff --snapshot --head HEAD` |
| Committed changes on your branch | `scopeaudit pr --base origin/main --out review-pr` |
| Why a generator assertion was flagged | `scopeaudit rules generator_assert` |

For `pr`, replace `origin/main` with your target branch and fetch enough history to find the merge base. The command uses the target commit’s policy, just like the GitHub Action. Add `--repository OWNER/REPO` for clickable source links.

The report folder contains HTML for review, Markdown for sharing, JSON for automation and SARIF for analysis tools. Use `--json` for machine-readable terminal output or `--lang zh` for Chinese reports.

![ScopeAudit demo showing two new findings, one known issue and one ignored finding. The report identifies the helper, its call site and the example value 81.](docs/review-en.png)

## What can it catch?

| Change | What could now pass? |
| --- | --- |
| `m.assert_called_once_with(7)` becomes `m.assert_any_call(7)` | Two calls with 7, or a later call with a different argument |
| A direct assertion is wrapped in `except AssertionError: pass` | The assertion can fail and the test can still pass |
| `assert items == ["book", "pen"]` becomes `assert set(items) == {"book", "pen"}` | A duplicate book or a different order |
| `assert all(valid(x) for x in rows)` becomes `assert (valid(x) for x in rows)` | Invalid rows, because the assertion only checks the generator object |
| `assert actual == expected` loses `assert` | A wrong result, because Python discards the comparison |

See [Faker’s generator assertion](https://github.com/joke2k/faker/blob/a96131c9f9cec3be92b137505c0a7fc70bc06fb7/tests/providers/test_lorem.py#L862-L864) and [the proposed fix](https://github.com/joke2k/faker/pull/2651). In [a msgspec round trip](https://github.com/msgspec/msgspec/blob/9cda16ed7147b43a64a53aafd9920ef39dec64e8/tests/unit/test_msgpack.py#L264-L269), the expected value also used a set where the input was a dictionary. Adding `assert` alone would have exposed that mismatch.

The review also flags snapshot changes, new suppressions, test commands followed by `|| true` and selected changes to equality or access checks. These findings require judgment. A special case in the code can be legitimate.

A static example shows how a condition changed. It cannot tell you whether the application can produce that value, whether the specification changed, or whether another test still catches the same fault.

## Add PR checks to CI

Use the [1.4.2 GitHub Actions workflow](docs/actions.md#install-the-action-in-another-repository), pinned to the [1.4.2 Action source commit](https://github.com/MemoryXzx/ScopeAudit/commit/059f5fb6a46cd8d93503d9164bedfc86377bf3ac). Start in advisory mode. The summary links old and new lines, callers and a local static plan when available. The Action requires read access only. It never executes project tests. [Comment previews](docs/actions.md#optional-pr-comment) are a separate opt-in step.

| `fail_on` | When the review exits with code 1 |
| --- | --- |
| `never` (default) | Findings stay advisory |
| `directional` | A condition may be weaker or a high-priority warning still needs review |
| `high` | An unsuppressed high-priority finding exists |
| `review` | The report needs review, including changes of uncertain direction |

A completed scan that meets policy exits 0. Invalid input or an incomplete scan exits 2 even in advisory mode. Try `scopeaudit diff --staged --fail-on directional` before enabling a team-wide policy.

<details>
<summary>Adopt ScopeAudit in a repository with existing findings</summary>

Run `scopeaudit init` to create `scopeaudit.toml`, or use `[tool.scopeaudit]` in `pyproject.toml`. The standalone file takes precedence.

1. Run `scopeaudit diff --snapshot --head HEAD --out reports`. Review existing findings, fix obvious mistakes and commit those fixes.
2. Run `scopeaudit baseline create` only when you accept the remaining findings. Review and commit `scopeaudit-baseline.json` alongside your policy.
3. Run `scopeaudit baseline check` on later commits. An accepted snapshot issue cannot suppress a new PR diff finding.

See [configuration and baselines](docs/config.md) for custom paths, rule filters and safe updates.

</details>

## Audit an incremental pytest run

A green run can leave two questions open. Did the tests run against the files you are reviewing? Did the selector skip a test that covered the changed line?

In a **trusted project** with its test dependencies installed, save a full passing run under a new name. After editing the implementation, check the next run in the same environment.

```bash
python -m pytest --scope-save=unit
python -m pytest --scope-check=unit --scope-html
scopeaudit selection explain --baseline unit
```

Use your usual selection flags on the second command. The plugin keeps pytest’s exit code. Open the HTML report under `.scopeaudit/reports/` to see the evidence.

| If you see… | What to do |
| --- | --- |
| `DRIFT` or `STALE` | An observed input changed during or after the run. Rerun on the current files. |
| `PARTIAL` or `REVIEW` | Inspect missing tests and the lines they previously ran. Preview the queue with `scopeaudit selection verify --baseline unit`. |
| `CURRENT` | The observed evidence is current. Review the test assertions separately. |

The [1.3 guide](docs/1.3.md) covers local xdist workers, data files, line-level ranking, evidence-aware agent hooks and the read-only `scopeaudit_selection` MCP tool. Save a new full baseline when upgrading to capture current line evidence. A test run baseline is separate from the list of accepted static findings.

Preview the queue with `scopeaudit selection verify --baseline unit --budget-ms 2000`. The budget estimates test time from earlier runs and excludes startup and collection.

## Automatic dynamic verification (experimental)

> **Dynamic verification remains experimental.** Both selection reruns and paired fault replay require explicit trust. The GitHub Action performs static review only.

Inspect dependencies with `scopeaudit doctor --replay`. Trusted replay has a shared 300-second deadline by default. Use `--project-limit 1` to request a broader check when eligible.

Preview a plan with **one** of the following commands. The first uses a saved guard. The second compares two commits.

```bash
scopeaudit guard prove
scopeaudit prove --auto --trace --base HEAD~1 --head HEAD
```

The [1.3 guide](docs/1.3.md) covers test data, call graphs, differences in coverage and reserving static candidates. A trusted trace may select different targets from the initial preview.

`PLANNED` means targets and tests were selected. Zero tests have run. Check the candidate faults, selectors and unresolved findings before deciding whether to replay them.

<details>
<summary>Run an experimental replay on trusted code only</summary>

Adding `--trust` runs project code and dependencies with your account's permissions. Review both revisions and use an isolated environment. Never enable trusted replay on unreviewed PRs. Read the [security policy](SECURITY.md) first.

```bash
scopeaudit prove --auto --trace --base HEAD~1 --head HEAD --max-mutants 4 --stop-on-loss --compensate --search-limit 2 --trust
```

`LOSS` means a selected fault twice failed the old tests and passed the new ones under the same implementation. Another test may still catch it. `--stop-on-loss` ends the search for other faults after the first confirmed loss. Compensation can launch other test modules.

See [the algorithm and a real portability change](docs/automatic.md) for the limits of the evidence.

</details>

## Other ways to verify tests

<details>
<summary>Did all the expected pytest tests actually run?</summary>

The PyPI package includes a pytest plugin. Save a successful full run, then check the same scope later.

```bash
python -m pytest tests --scope-save=unit-main
python -m pytest tests --scope-check=unit-main --scope-html
```

This execution inventory is separate from the static issue baseline. Add `--scope-lang zh` for a Chinese report.

</details>

<details>
<summary>Would another test still catch the same fault?</summary>

The experimental `prove` command compares old and new tests against the same implementation and injected fault. Replace the file, line and test selector with paths from your project.

```bash
scopeaudit prove --base HEAD~1 --head HEAD --target grade.py:2 --select tests/test_grade.py --compensate --search-limit 3 --trust --out reports
```

Compensation search can run tests outside the initial scope. A confirmed local `LOSS` still exits 1 if another test catches the fault. `NO_LOSS_OBSERVED` exits 0 for the faults checked. `INCONCLUSIVE` exits 2. A limited search cannot rule out other protection.

</details>

## Evidence and development

In a [targeted regression comparison](docs/1.4.2.md) of 126 real test-file changes, 1.4.2 flagged 21 of 21 files labeled as possible weakenings and 1 of 5 originally labeled equivalent. Of the 69 unresolved files, six were later judged likely equivalent and all six still triggered review. These small, development-used samples do not estimate accuracy on everyday PRs. Cross-file fixtures, API migrations and conditional execution can cause both false alerts and missed changes.

[Method, cases and limitations](docs/validation-1.4.md) · [Recount the observations](docs/evidence.md)

From a source checkout, run `python -I -S tools/try_pr.py --out demo-pr` for a standard-library demo, `python -m pip install -e ".[pytest]"` for development, or `python examples/demo.py` for the controlled runtime example after installation.

Found a false alarm or a missed change? [Share a minimal reproducer](https://github.com/MemoryXzx/ScopeAudit/issues/new?template=incorrect-result.md) with sanitized before and after tests and the command you ran.

## Cite ScopeAudit

If you use ScopeAudit in your research, cite the version you used. The [CITATION.cff](CITATION.cff) file provides machine-readable citation metadata.

<!-- scopeaudit-citation:start -->
Xu, Z. (2027). *ScopeAudit* (Version 1.4.2) [Computer software]. Zenodo. [https://doi.org/10.5281/zenodo.25903785](https://doi.org/10.5281/zenodo.25903785)
<!-- scopeaudit-citation:end -->

To cite the project as a whole, use the [all-versions DOI](https://doi.org/10.5281/zenodo.25783891), which resolves to the latest archived version.

[PyPI](https://pypi.org/project/pytest-scopeaudit/) · [Releases](https://github.com/MemoryXzx/ScopeAudit/releases) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE)
