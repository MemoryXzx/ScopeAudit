# ScopeAudit 1.0 RC1

**The tests still pass. Would they catch the same mistake?**

Review Python tests across Git revisions, record accepted findings, and inspect a proposed change without executing project code. A helper that loosens `cost <= 80` to `cost <= 120` can be flagged at its definition, with a conditional example of 81 and a link back to its caller. This identifies a change in a local predicate. It does not establish that the value is reachable in production.

[中文](README.md) · [Project settings](docs/项目设置.md) · [PR integration](docs/PR审查.md) · [Evidence](docs/验证RC1.md) · [Safety](SECURITY.md) · [VS Code](vscode/README.md)

## Try a pull request offline

Run from this directory with Python 3.11 or later and Git. No dependencies or accounts are needed.

```bash
python -I -S tools/try_pr.py --out demo-pr
```

Open `demo-pr/review.html`. The demo uses a temporary Git repository. It expects two new items, one known issue and one ignored item. The simulated policy blocks the change on purpose. The demonstration exits successfully. Choose a fresh directory on each run.

## Review your own repository

Install from this source directory with `python -m pip install -e .` in an isolated environment. Change to the target repository.

```bash
scopeaudit init
scopeaudit config --json
scopeaudit diff --snapshot --head HEAD --out reports
scopeaudit diff --staged --witness --out reports
```

Inspect existing issues before using `scopeaudit baseline create` to record accepted findings at HEAD. Commit the policy and baseline through your normal review process. Run `scopeaudit baseline check` on later snapshots. Static issue baselines are separate from pytest inventory records. The [Action](action.yml) in PR mode uses the base policy. It checks a committed snapshot baseline separately while preserving all new diff findings.

Default policy is advisory. A gate violation returns 1, while incomplete scans and input errors return 2. Use `--fail-on directional` only after reviewing the actual alert rate for your repository.

## Runtime evidence

Use `python examples/demo.py` for the local demonstration. The optional `prove --trust` command executes code, including tests outside the starting scope when compensation search is requested. Only use it on reviewed code and dependencies in an isolated environment without credentials. A local loss remains visible even if another test detects the same seeded fault. Failure to find one within a budget cannot prove a repository-wide loss.

## Release status

Candidate engine `1.0.0rc1` and local pre-release extension `0.99.1`. No public release or open-source license has been issued. See the [release checklist](docs/发布清单.md) and [license decision notes](docs/许可选择.md) before distribution.
