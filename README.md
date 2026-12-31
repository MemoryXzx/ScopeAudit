# ScopeAudit

[![PyPI version](https://img.shields.io/pypi/v/pytest-scopeaudit?label=PyPI)](https://pypi.org/project/pytest-scopeaudit/)
[![Python versions](https://img.shields.io/pypi/pyversions/pytest-scopeaudit)](https://pypi.org/project/pytest-scopeaudit/)
[![Build and test](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/github/license/MemoryXzx/ScopeAudit)](LICENSE)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25783892.svg)](https://doi.org/10.5281/zenodo.25783892)

**English** · [Protect an AI edit](docs/guard.md) · [简体中文](README.zh-CN.md) · [GitHub Actions](docs/actions.md) · [VS Code](vscode/README.md) · [Configuration](docs/config.md)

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

## What changed in 1.3?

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

**Dynamic verification remains experimental.** In a refund test, taking the absolute value of a result can turn −5 into 5 even when both suites cover the same line. A trusted replay can try that change and check whether the earlier suite catches it twice while the later suite passes. [See the example](docs/1.3.md#paired-fault-planning) or [download the offline reports](https://github.com/MemoryXzx/ScopeAudit/releases/download/v1.3.0/ScopeAudit-1.3.0-reports.zip).

## Protect a coding task

A guard uses your saved files as its starting point, including unfinished test edits. Save your files and run these commands at the Git root.

```bash
scopeaudit guard start
# Let your coding assistant make the change. Save the files again.
scopeaudit guard check --out review-task
```

Open `review-task/review.html`. The default guard exits 1 when a change needs review and 2 if the scan cannot finish. Your files and Git index remain intact. When finished, run `scopeaudit guard clear` to remove the unencrypted test and configuration snapshot from the local Git directory.

See the [complete session](docs/guard.md) and [agent instructions](examples/AGENTS.md.example). Optional [automatic verification](docs/automatic.md) is **experimental**.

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

Use the [1.3.0 GitHub Actions workflow](docs/actions.md#install-the-action-in-another-repository), pinned to the [1.3.0 Action source commit](https://github.com/MemoryXzx/ScopeAudit/commit/da03eb2e69e3c7af9e03febfcc37f13c000c482b). Start in advisory mode. The summary links old and new lines, callers and a local static plan when available. The Action requires read access only. It never executes project tests. [Comment previews](docs/actions.md#optional-pr-comment) are a separate opt-in step.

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

## Automatic dynamic verification (experimental)

> **Dynamic verification remains experimental.** Both selection reruns and paired fault replay require explicit trust. The GitHub Action performs static review only.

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

In 41 reproducible historical cases from 30 previously unseen projects, RC3 and RC4 confirmed 3 and 16 local losses respectively with up to four faults per case. Requiring an assertion failure that matched a historical failing test gave 2 and 12. This internal comparison simulated test rollbacks and cannot estimate accuracy on typical PRs. Of the 16 RC4 cases, 7 still showed a loss under broader testing, other tests caught the fault in 1, and 8 lacked usable project-wide controls.

[Study design and results](docs/validation-1.3-rc4.md) · [Recount the evidence](docs/evidence.md)

From a source checkout, run `python -I -S tools/try_pr.py --out demo-pr` for a standard-library demo, `python -m pip install -e .` for development, or `python examples/demo.py` for the controlled runtime example after installation.

## Cite ScopeAudit

If you use ScopeAudit in your research, cite the version you used. The [CITATION.cff](CITATION.cff) file provides machine-readable citation metadata.

<!-- scopeaudit-citation:start -->
Xu, Z. (2026). *ScopeAudit* (Version 1.3.0) [Computer software]. Zenodo. [https://doi.org/10.5281/zenodo.25783892](https://doi.org/10.5281/zenodo.25783892)
<!-- scopeaudit-citation:end -->

To cite the project as a whole, use the [all-versions DOI](https://doi.org/10.5281/zenodo.25783891), which resolves to the latest archived version.

[PyPI](https://pypi.org/project/pytest-scopeaudit/) · [Releases](https://github.com/MemoryXzx/ScopeAudit/releases) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE)
