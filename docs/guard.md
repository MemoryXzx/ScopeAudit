# Protect a coding task

[中文指南](保护模式.md) · [Replay design](automatic.md) · [Security boundaries](../SECURITY.md)

Use a guard when you already have unfinished edits and want to know whether the next task changed what your tests require. The snapshot belongs to this Git worktree. No commit, stash, service or AI API is required.

For native hooks and staged review, see the [setup guide](1.2.md). The [1.3 guide](1.3.md) covers test evidence policies and the read-only `scopeaudit_selection` MCP tool.

## A normal session

Save open files. In a repository with Python tests, start with the following commands.

```sh
scopeaudit doctor
scopeaudit guard start --name cart
```

Let the coding assistant make the requested change. Save the files again. Review the result before accepting the change.

```sh
scopeaudit guard check --name cart --out review-cart
scopeaudit guard status --name cart
```

Read `review-cart/review.html` for both locations, newly accepted values and suggested checks. The same folder contains Markdown, JSON and SARIF. Always choose a new report directory. A normal check is read-only except for requested reports. It leaves Git and the saved starting point alone. You can fix the test and check again.

A completed check exits 0 when the selected policy passes, 1 for a review gate and 2 for incomplete analysis or an input error. Guard checks default to `review`, including policy changes. Choose `--fail-on directional` for a narrower gate or `--fail-on never` for advisory checks. Review intentionally changed requirements with a maintainer.

## Automatic dynamic verification (experimental)

For a new item of concern, preview candidate faults and selectors first.

```sh
scopeaudit guard prove --name cart --max-mutants 4 --stop-on-loss --out plans
```

A planned run has executed zero tests. On reviewed code only, in an isolated environment with the correct dependencies, repeat with `--trust`. To refuse stale files or different settings, use the identifier from `guard.plan_id` in the preview JSON.

```sh
scopeaudit guard prove --name cart --max-mutants 4 --stop-on-loss --expect-plan PLAN_ID --trust --out evidence
```

Replace `PLAN_ID` with the 64-character value. Include the same options on both runs. Add `--compensate --search-limit 2` to both if two extra candidate modules are acceptable. An individual candidate may need several control and repeat processes. The check covers the observed files and settings. Environment changes are outside the plan identifier. Read [what a reproduced loss establishes](automatic.md).

Workspace replay includes in-scope Python files and root test settings. To include selected data, start with `scopeaudit guard start --name cart --fixture-root tests/data` before editing. Use an existing non-hidden path under a test directory. Installation artifacts and other data are omitted. Review `guard.changed_fixtures` because changes to inputs can affect the outcome. A failed control, configuration drift, missing dependency or unexercised site can leave the result unresolved. The guard does not store the old implementation.

When the review is complete, remove the snapshot explicitly.

```sh
scopeaudit guard clear --name cart
```

## Choosing the budget

For a first counterexample, `--stop-on-loss` prevents further fault trials once the local loss has been confirmed. In a controlled 25-case comparison, this reduced the process count from 348 to 208. Without this option, automatic planning added about 4% to the total time versus the supplied manual targets. See the [two installed-wheel rounds and limitations](validation-1.1.md). Use the full budget to enumerate faults or compare candidate coverage.

## What is protected

- The saved working files, including staged and untracked non-ignored Python test files, are the reference. Pre-existing changes are preserved. The guard follows subsequent changes across commits without modifying the checkout or index. In-memory editor buffers need to be saved first.
- The initial test roots, excludes and ignored rules are frozen. Use `--test-root qa` at start for a custom directory. Newly edited policy or baseline files cannot suppress new findings. A guard does not waive findings with the existing issue baseline. Root policy edits are flagged conservatively even if only unrelated metadata changed.
- The guard checks product hashes, normalized review markers, supported snapshots and common workflow changes. Unchanged tests do not establish that new code is covered.
- Test files, selected fixtures and root configuration are stored **unencrypted** under `scopeaudit-guard/` in the worktree Git directory. Product markers may include symbols, rule identities, lines and fingerprints. Product bodies are not copied. Use distinct names for concurrent tasks. A second start never replaces a saved snapshot. Checksums catch accidental damage. Use trusted CI policy for independent review.
- Start rejects unparseable tests and unsupported special entries. Limits include 48 MiB of saved content and 128 MiB of scanned content. Use [project exclusions](config.md) before starting to reduce a large workspace.

## A short task instruction for a coding assistant

> Preserve existing test behavior while implementing the requested change. After saving the files run `scopeaudit guard check --name cart --json`. List each changed expectation and any change to test discovery. Explain which requirements justify each change. Leave the guard and policy intact. Do not run trusted replay or clear the snapshot on my behalf.

Start the guard yourself before delegating. This works with local assistants that can invoke a shell. ScopeAudit does not identify who authored a change.

## Try the generated example

From the source tree run `python -I -S -B -X utf8 tools/try_guard.py --out guard-demo`. In an environment with pytest installed, use `python -I -B -X utf8 tools/try_guard.py --out guard-live --trust-example` to also run the bundled fixture. An exact rate of 1 is relaxed to any nonzero rate. The changed test misses a 1-to-2 return fault, while an unchanged test catches it.
