# ScopeAudit

[![PyPI version](https://img.shields.io/pypi/v/pytest-scopeaudit)](https://pypi.org/project/pytest-scopeaudit/)
[![Python versions](https://img.shields.io/pypi/pyversions/pytest-scopeaudit)](https://pypi.org/project/pytest-scopeaudit/)
[![Build and test](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/github/license/MemoryXzx/ScopeAudit)](LICENSE)

**English** · [Protect an AI edit](docs/guard.md) · [简体中文](README.zh-CN.md) · [GitHub Actions](docs/actions.md) · [VS Code](vscode/README.md) · [Configuration](docs/config.md)

**Your tests still pass. What did they stop checking?**

ScopeAudit compares Python tests across Git revisions and flags changes that could let a bug slip through. Static review runs locally without importing your project, running tests or calling an AI service.

```diff
 def in_budget(cost):
-    return cost <= 80
+    return cost <= 120
```

The test still says `assert in_budget(total)`. ScopeAudit points to the helper and its caller, then gives you a value to investigate. **81 fails the old check and passes the new one.** Is that intentional?

## Install from PyPI and try it

You need Python 3.11+ and Git. Run these commands in a fresh virtual environment. You can run the demo anywhere without cloning this repository.

```bash
python -m pip install pytest-scopeaudit
scopeaudit demo --out demo-pr
```

Open **`demo-pr/review.html`**. Look for the budget example above and a list comparison that now ignores duplicate items. The demo creates a temporary Git repository and leaves your project untouched. The simulated review blocks the change on purpose. The demo itself exits successfully.

> The [PyPI package](https://pypi.org/project/pytest-scopeaudit/) is `pytest-scopeaudit`. The command is `scopeaudit`. Use a new output folder for each demo or PR review.

## Protect an AI coding task

With version 1.1, save the files you want to protect, then run the following commands from the Git root. Before the release reaches PyPI, install the local wheel with `python -m pip install ./pytest_scopeaudit-1.1.0-py3-none-any.whl` or install the reviewed source tree with `python -m pip install .`.

```bash
scopeaudit guard start
# Let the assistant make the change. Save the files.
scopeaudit guard check --out review-task
scopeaudit guard prove
```

The starting point includes your own unfinished edits. Check the report before accepting a change. A plan runs zero tests. After review, remove the unencrypted local test and configuration snapshot with `scopeaudit guard clear`. See the [complete session](docs/guard.md) and [agent instructions](examples/AGENTS.md.example). The guard detects changes regardless of who made them.

## Review your project

Run one of these commands from your Git repository.

| What do you want to check? | Command |
| --- | --- |
| Check Git, Python, test policy and shallow history | `scopeaudit doctor` |
| Saved changes against HEAD, including untracked tests | `scopeaudit diff` |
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

A static example shows how a condition changed. It cannot tell you whether the application can produce that value, whether the specification changed, or whether another test still catches the same fault.

## Add PR checks to CI

Follow the [GitHub Actions setup guide](docs/actions.md). Start in advisory mode. The summary puts policy violations first and links old lines, new lines and helper callers. A pinned command previews local verification where supported. The Action requires no write access and never runs project tests.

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

## Check actual test protection

Preview without running tests using `scopeaudit prove --auto --base HEAD~1`. It follows a bounded call graph, identifies candidate implementation changes and selects tests. For some changed integer predicates it can synthesize a return value that separates them. An [actual example](docs/automatic.md) shows why accepting any nonzero exit code can be intentional.

**Trusted, isolated projects only.** The following command and pytest workflows run project code. Inspect both revisions and dependencies first. Never run trusted replay automatically on unreviewed PRs. Read the [security policy](SECURITY.md).

```bash
scopeaudit prove --auto --base HEAD~1 --max-mutants 4 --stop-on-loss --compensate --search-limit 2 --trust
```

The first confirmed local loss ends the search for other faults. Omit `--stop-on-loss` to enumerate the allocated budget. Compensation and controls can launch extra test processes. See [the verification algorithm and limitations](docs/automatic.md).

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

On 484 previously unseen edits across 104 repositories, the 1.0 and 1.1 directional queues both detected 73 of 75 labeled weakenings, with 6 false alerts among 284 labeled non-weakenings. One AI reviewer left 125 unresolved. A separate mock-focused panel added 4 detections in 41 other repositories, with just 4 positive labels. The two samples answer different questions. See [1.1 results and limitations](docs/validation-1.1.md), [1.0 validation](docs/validation.md) and [reproduction notes](docs/evidence.md).

From a source checkout, run `python -I -S tools/try_pr.py --out demo-pr` for a standard-library demo, `python -m pip install -e .` for development, or `python examples/demo.py` for the controlled runtime example after installation.

[PyPI](https://pypi.org/project/pytest-scopeaudit/) · [Releases](https://github.com/MemoryXzx/ScopeAudit/releases) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE)
