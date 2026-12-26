# ScopeAudit 0.9

When a test becomes weaker, can another test still detect the same fault?

ScopeAudit combines a pytest inventory check, a static Git review and optional paired mutation replay. The compensated-test search ranks other test modules, replays a new witness in isolation, then verifies both widened scopes twice. It keeps the original finding visible.

[Chinese guide](README.md) · [Experiments](docs/实验0.7.md) · [Action](action.yml) · [VS Code](vscode/README.md) · [Safety](SECURITY.md)

`python -m scopeaudit diff` includes directional review. Use `--file tests/test_example.py` for a narrow review or `--witness` for additional bounded examples. [0.9 results](docs/实验0.9.md). Use `python -m scopeaudit diff --snapshot --head HEAD` to inspect existing ineffective checks in a committed test tree. These operations never execute the inspected code. [0.8 study](docs/实验0.8.md).

## Try it locally

Python 3.11–3.14, pytest 8.2–9.x and Git are supported.

```bash
python -m pip install -e .
python examples/demo.py
python -m scopeaudit diff --base HEAD --witness --out reports
```

Open the generated `10-compensation.html` for a small example. In a repository with a reviewed grading rule and two trusted revisions, try the following command.

```bash
python -m scopeaudit prove --base HEAD~1 --head HEAD --target grade.py:2 --select tests/test_grade.py --trust --compensate --search-limit 3 --out reports
```

Review both revisions, dependencies, proposed edits and candidate tests first. Dynamic commands execute with the current user's privileges. Use isolated, disposable environments without credentials. Static PR review reads Git objects and requires no project installation.

A local LOSS exits 1, even if another test was confirmed. A success exit only covers the tested variants. Incomplete evidence exits 2. Search failure is bounded by discovery rules, module budget and test compatibility. Verify before relying on any result.
