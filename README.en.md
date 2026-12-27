# ScopeAudit

[![PyPI version](https://img.shields.io/pypi/v/pytest-scopeaudit)](https://pypi.org/project/pytest-scopeaudit/)
[![Python versions](https://img.shields.io/pypi/pyversions/pytest-scopeaudit)](https://pypi.org/project/pytest-scopeaudit/)
[![Build and test](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/MemoryXzx/ScopeAudit/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/github/license/MemoryXzx/ScopeAudit)](LICENSE)

**[Full English guide](README.md)** · [简体中文](README.zh-CN.md)

ScopeAudit reviews Python test changes in Git. If a helper’s limit moves from 80 to 120, it can flag the unchanged test that calls it and show why 81 now passes. Static review runs locally without executing the project.

With Python 3.11+ and Git, try the [PyPI package](https://pypi.org/project/pytest-scopeaudit/) in a fresh virtual environment.

```bash
python -m pip install pytest-scopeaudit
scopeaudit demo --out demo-pr
```

Open `demo-pr/review.html`, then run `scopeaudit diff --staged` in your own repository.

[GitHub Actions](docs/actions.md) · [VS Code](vscode/README.md) · [Configuration](docs/config.md) · [Security](SECURITY.md)
