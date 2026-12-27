# ScopeAudit

**What stopped being tested?** ScopeAudit compares Python test changes across Git revisions and saved editing sessions. It identifies weaker checks, suggests distinguishing values and highlights selected changes to CI, snapshots and application code. Static review is local. It neither imports the reviewed application nor asks a language model to evaluate your files.

## 1.2 release candidate

This local candidate needs Python 3.11+ and Git. Install the supplied wheel in a fresh environment. The publicly released version is still 1.1.0.

```bash
python -m pip install ./pytest_scopeaudit-1.2.0rc1-py3-none-any.whl
scopeaudit --version
scopeaudit demo --out demo-pr
```

Open `demo-pr/review.html`. The demo shows how an unchanged test now accepts 81 when the upper bound in a helper changes from 80 to 120. Use a new output folder for every demo.

## Review an AI coding task

Use `scopeaudit guard start` at the Git root before editing and `scopeaudit guard check --out review-task` after saving the changes. Optionally include specific test data directories with `--fixture-root tests/data` at start. Tests, settings and selected data are stored unencrypted in the local Git directory. Remove the snapshot with `scopeaudit guard clear` when done. Never include sensitive fixture files.

- `scopeaudit gate` reviews the staged content using HEAD policy. A pre-commit manifest ships in the source distribution.
- `scopeaudit agent config --client codex` prints a client configuration. The Claude Code and Cursor adapters use `claude` and `cursor`. No hooks are installed by default.
- `scopeaudit mcp --repo .` serves five local read-only review tools over standard input and output.
- `scopeaudit pr --base origin/main --out review-pr` reviews committed changes and exports Markdown, HTML, SARIF and JSON.

## Automatic dynamic verification (experimental)

`scopeaudit guard prove` and `scopeaudit prove --auto --base HEAD~1` preview candidates without executing tests. A plan is neither execution nor proof of lost protection. The planner follows bounded fixture and call relationships. When explicitly requested, `--trace` can collect calls under trusted execution and `--parallel` can run the two sides concurrently.

**Only enable `--trust` in a credential-free isolated environment after reviewing both versions and dependencies.** Execution has normal account privileges and may access the network. Leave concurrency off for tests with shared external state. A local fault witness does not establish intent or an upstream bug. The GitHub Action stays static.

[Source](https://github.com/MemoryXzx/ScopeAudit) · [Stable release](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.1.0) · [Report a problem](https://github.com/MemoryXzx/ScopeAudit/issues)
