# ScopeAudit

**A pull request can keep tests green by weakening a check. ScopeAudit shows reviewers what now passes.**

[中文说明](README.zh-CN.md) · [GitHub Actions](docs/actions.md) · [VS Code](vscode/README.md) · [Evidence and limitations](docs/validation.md) · [MIT](LICENSE)

Suppose a helper changes from `return cost <= 80` to `return cost <= 120`. Its caller still says `assert in_budget(total)`. ScopeAudit flags the changed helper, points back to the call and gives a concrete example. A cost of **81** fails the original condition and satisfies the new one. Whether that input can occur in the application still needs review.

## Try a review in one minute

From this checkout, run the demo with Python 3.11+ and Git. It uses a temporary repository, needs no third-party packages and does not connect to a service.

```bash
python -I -S tools/try_pr.py --out demo-pr
```

Open `demo-pr/review.html`. The example deliberately triggers the directional policy, so you should see two new findings, one known issue and one ignored item. The demo command itself exits successfully. Use a new output directory each time.

![The local report highlights two changed tests, a helper with a counterexample of 81, and a set comparison that loses duplicate counts.](docs/review-en.png)

## Install from source

In a fresh Python environment, run `python -m pip install .` from this repository. This installs the `scopeaudit` command and the opt-in pytest plugin. For static use alone, you can use `python -m pip install --no-deps .` in a separate environment. Python 3.11–3.14 and Git are the tested prerequisites. Runtime verification additionally requires pytest and the project's dependencies.

From your target project, choose the command that fits your review.

```bash
scopeaudit diff
scopeaudit diff --staged
scopeaudit diff --snapshot --head HEAD
scopeaudit pr --base origin/main --head HEAD --out review-pr
scopeaudit rules unused_comparison
```

- `diff` compares HEAD with saved changes, including untracked test files. `--staged` checks the index. `--file tests/test_price.py` limits the scan to one file, excluding cross-file move detection.
- `diff --snapshot` looks for ineffective checks already present in a commit, including unconsumed generators, nonempty tuples and unused comparisons.
- `pr` reviews two **committed** revisions with the same policy as the [composite Action](action.yml). It reads rules and baselines from the trusted target commit. Fetch the target and enough history to find a merge base first. Add `--repository OWNER/REPO` to make source links clickable.
- `--out` produces HTML, JSON, Markdown and SARIF for static reviews. `--json` emits machine-readable output. Use `--lang zh` for Chinese. Identifiers and exit codes are independent of language.

## Add it to CI

Start with the [consumer workflow and setup instructions](docs/actions.md). The default is advisory. The static analyzer reads Git objects and Python syntax using the standard library. It does not import the target application, start pytest, send code to a model, or post a PR comment.

To adopt an existing repository, run `scopeaudit init` and edit `scopeaudit.toml`, or use a `[tool.scopeaudit]` table in `pyproject.toml`. A standalone file takes precedence.

```toml
version = 1
lang = "en"
fail_on = "never"
baseline = "auto"
max_annotations = 10
test_roots = ["qa"]
```

Review `scopeaudit diff --snapshot --head HEAD` first. Fix obvious mistakes and commit the changes. Only when the remaining findings are acceptable, run `scopeaudit baseline create`. Review and commit the resulting `scopeaudit-baseline.json` alongside the policy. `scopeaudit baseline check` reports new snapshot issues. `scopeaudit pr` keeps new diff findings separate from accepted snapshot findings.

| Policy | Exit 1 when |
|---|---|
| `never` | No ordinary finding blocks the review |
| `directional` | A condition may accept more values or a high-priority finding still needs review |
| `high` | An unsuppressed high-priority raw finding exists |
| `review` | The review status is `REVIEW`, including some changes of uncertain direction |

A complete review that meets policy exits 0. An incomplete scan or input error exits 2. Try `--fail-on directional` after assessing your own alert volume. See the [configuration reference](docs/config.md).

## Real examples

- [Faker's Lorem test](https://github.com/joke2k/faker/blob/a96131c9f9cec3be92b137505c0a7fc70bc06fb7/tests/providers/test_lorem.py#L862-L864) asserted a generator object without checking its elements. [PR #2651](https://github.com/joke2k/faker/pull/2651) proposes a test-only fix.
- [A msgspec round trip](https://github.com/msgspec/msgspec/blob/9cda16ed7147b43a64a53aafd9920ef39dec64e8/tests/unit/test_msgpack.py#L264-L269) computed equality but discarded the answer. The expected struct also used a set where the input was a dictionary. A reviewer must check the expectation before adding `assert`.

Both are test gaps. They do not establish production failures. On 278 new edits from 58 repositories, the final replay and RC1 both caught 45 of 47 labelled widenings. The first attempts exposed two regressions before fixes. See [the study design and raw denominators](docs/validation.md). No accuracy claim applies to all Python projects.

## Verify a suspected loss on trusted code

`python examples/demo.py` runs a controlled example. The optional `prove` command compares old and new tests against the same implementation and injected fault. It can look for a separate test that still catches that fault.

```bash
scopeaudit prove --base HEAD~1 --head HEAD --target grade.py:2 --select tests/test_grade.py --compensate --search-limit 3 --trust --out reports
```

Replace the file, line and test selector with real paths. A confirmed local `LOSS` returns 1 even when a compensating test is found. `NO_LOSS_OBSERVED` returns 0 for the selected faults. `INCONCLUSIVE` returns 2. The search budget limits the checked scope.

The pytest plugin also compares test inventories. Run `python -m pytest tests --scope-save=unit-main` on a clean full run, then `python -m pytest tests --scope-check=unit-main --scope-html`. These records are separate from the static baseline. Add `--scope-lang zh` for Chinese reports.

**Only run dynamic checks on reviewed projects and dependencies in isolation.** A temporary directory does not isolate credentials, files or the network. Never run `prove --trust` on an untrusted PR. [Security policy](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md).
