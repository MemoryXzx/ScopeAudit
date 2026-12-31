# Contributing to ScopeAudit

ScopeAudit is licensed under [MIT](LICENSE). See [security boundaries](SECURITY.md) before working with other people's repositories. Only use small public or synthetic examples when filing an issue. Do not include credentials, full private reports or proprietary code.

## Reproduce a finding

Include your operating system, Python, pytest, Git and ScopeAudit versions. Provide the two versions of the smallest relevant test, the command, the policy, the expected behavior and the actual rule ID. For a baseline issue report the scan mode and the counts with and without the file. Static detection and executed counterexamples are different kinds of evidence.

## Local development

Use a fresh virtual environment and Git. On a Python 3.14 development machine the following commands match the current quality checks.

```bash
python -m pip install -e ".[pytest]" pytest==9.2.0 pytest-xdist pytest-rerunfailures ruff==0.17.8 mypy==2.5.0 build
python -m pytest -q
python -m ruff check .
python -m ruff format --check .
python -m mypy src
node --test vscode/test/core.test.js
python -I -S tools/try_pr.py --out demo-pr
python -m build
python tools/check_release.py --dist dist
```

Run actionlint on both workflow files. Use the Python and pytest combinations in [the test matrix](.github/workflows/tests.yml) for compatibility checks. The demo requires a fresh output directory. The [Action runner](tools/check_action.py) exercises the actual shell step and requires PyYAML and a POSIX shell.

For a local extension build, install `@vscode/vsce` in a separate tool directory, then run `python tools/package_editor.py --vsce /path/to/node_modules/@vscode/vsce/vsce --out dist/ScopeAudit-1.4.1rc1.vsix`. Only run `tools/editor_checks.py` with your own reviewed package. It uses an isolated VS Code profile, creates a temporary trusted repository and executes a test fixture.

## Changes to rules or reports

- Include a positive case, its reverse and a case where the analyzer should abstain. Keep the rule ID stable across languages. Check English and Chinese reports.
- Verify that accepted findings still consume only the recorded counts and that a changed check reopens review. Do not hide errors through configuration.
- For runtime changes compare cached and uncached results, clean inventories and failure IDs. A budget-limited search cannot prove no compensating test exists.
- Keep frozen predictions, labels and post-fix replays separate. See [evidence](docs/evidence.md). Do not add upstream clones or historical dependency trees to the product repository.

## Release citations

See the [Zenodo release workflow](docs/zenodo.md) for automatic archiving, read-only checks, credential handling and recovery.
