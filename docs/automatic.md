# Automatic dynamic verification (experimental)

**Dynamic verification remains experimental in 1.3.** Target selection can miss relevant code. Use static review for everyday checks. See [the 1.3 guide](1.3.md) for runnable examples.

[Guard workflow](guard.md) · [中文指南](保护模式.md) · [What was measured](validation-1.3-rc4.md)

## Preview the plan

```bash
scopeaudit prove --auto --base HEAD~1 --head HEAD --out plan
```

Use two commits available locally. By default the exact revisions are compared. For a branch under review, use `--base origin/main --head HEAD --merge-base` to retain target-branch policy and compare against the common ancestor. Use `--test-root qa` for an extra test directory. The static phase indexes Git objects and reads source on demand. It never imports application modules or starts pytest.

A plan lists the proposed target, function, site, operation, test selector, reasons and associated finding IDs. Its score describes ordering, not the probability that a defect exists. A plan is a hypothesis. `PLANNED` exits 0 with zero test executions. No suitable pair yields `INCONCLUSIVE` (2). Unsupported repositories or options produce an input error (2).

## Run only after review

```bash
scopeaudit prove --auto --base HEAD~1 --head HEAD --trust --max-mutants 4 --stop-on-loss --compensate --search-limit 2 --out evidence
```

Use immutable commit IDs in real investigations. Review both versions and their dependencies first. Trusted runs execute code with the current user's privileges outside a sandbox. Prefer a disposable environment without credentials. Do not pass `--trust` in incoming PR jobs. The shipped Action never uses it.

| Result | Meaning | Exit |
|---|---|---|
| `LOSS` | A selected fault failed an old test and passed the new tests in the selected scope twice, with repeated passing clean controls. | 1 |
| `NO_LOSS_OBSERVED` | The sampled evidence did not show a loss. It does not establish equivalence. | 0 |
| `INCONCLUSIVE` | No valid trial, an incomplete search, unsupported selection or unstable evidence. | 2 |
| `COMPENSATED` | Another test independently caught a reproduced local loss. This is a property of the fault. | The local result stays 1. |

A local loss can coexist with unresolved or untested pairs. Examine `auto.unplanned`, `auto.unresolved`, `auto.truncated`, `auto.unreadable`, `groups` and `skipped_after_loss`. Inconclusive evidence is not counted as a reproduced loss. A negative result from compensation search cannot rule out other protection. A confirmed loss may be intentional when requirements change.

## Selection and replay

1. Scan the diff using the saved guard policy or the trusted base. Discard advisory inventory-only findings from auto planning.
2. Start from the test or known helper caller. Follow local assignments, explicit imports, re-exports, selected fixtures, factory returns, instance setup, properties, annotations and inherited methods on both sides. Ambiguous bindings, decorated dispatch or runtime fixture plugins can still defeat resolution.
3. Prefer nearby calls, matching input boundaries, changed implementation files, direct edges and alerts with no allocated trial. In the absence of relevant boundary evidence, keep source order within the function. Reusing a target and selector can save clean controls. Different test scopes remain separate, even when they refer to the same mutation.
4. Derive bounded faults from the predicate. A plain integer 1 passes both `== 1` and `!= 0`, while 2 passes only the new check. The temporary edit evaluates the return expression once. Other templates cover tolerances, text padding, truthiness, length, order, duplicates, mapping fields and selected exception families. An injected result may be unreachable in normal operation.
5. Overlay the old tests on the current product. Establish passing controls on both sides and confirm that the local implementation was loaded. A mutation needs an executed site. Recheck both clean and mutated runs for a loss or gain and compare the failed tests. The sources, current checkout and index are left untouched by the analyzer. Trusted test code can still cause side effects.
6. If requested, try additional candidate modules and independently repeat a compensating witness. `--stop-on-loss` stops the remaining search for *other local losses* only after a repeated loss. It still performs requested compensation checks for that loss. Omit it to enumerate evidence across the budget.

## Budgets and fallback

- `--max-mutants` limits the entire automatic run to 1–32 fault and scope pairs, with 4 by default. `--search-limit` allows 1–24 candidate modules across groups. Neither is a subprocess cap. A timeout applies per process. Controls, retries, independent witnesses and optional full audits add processes.
- The adaptive planner allows up to 128 signals, 120 parsed module views, 96 visits per test side and 6,000 candidate pairs. `--auto-depth` accepts 0 through 5 additional hops, default 2. The `path` and `ranked` options of `--auto-order` are comparison modes. Assertion-specific faults need the default operator and adaptive ordering.
- Preview indexes up to 250,000 paths and 50,000 Python modules per tree. Normal scan, read and replay caps still apply. `auto.replay_blockers` describes the requested scope, including special entries, configuration changes, file counts or byte limits. Check `--python-only` with explicit `--fixture-root tests/data` first as a zero-execution preview. Omitting required assets changes what can be tested. See [guard data](guard.md) for saved workspaces.
- `--trace` needs adaptive ordering and explicit trust to execute. It runs up to two clean observations over eight selectors. Only directly related calls reached in both versions contribute. It favors observed outputs over setup and can deprioritize or exclude sites inside those observed functions. Truncation, line ambiguity, threads and dynamic imports may hide evidence. Clean discovery is separate from the repeated confirmation. `--parallel` overlaps old/new processes only for independent workloads. Adjacent faults can share clean controls when target and scope are identical.
- For an unresolvable edge use explicit mode on a reviewed project. For example, replace paths and selectors below with the module and test of interest. A known fault can be pinned with the existing manual `--edit` mechanism.

```bash
scopeaudit prove --base HEAD~1 --head HEAD --target src/cart.py:24 --select tests/test_cart.py::test_limit --trust
```

### A real change with a valid reason

[This historical ptyprocess commit](https://github.com/pexpect/ptyprocess/commit/7bb9ac0357daf7ba44c85396f0e0adc302fce3b3) changed a test from exact exit code 1 to any nonzero exit code after a report of exit code 255 on Solaris. In the isolated Linux reproduction, one return statement was never hit by the edited test. The other allowed a 1-to-2 substitution to survive. Both original suites passed all 13 tests. With the second fault the old suite failed the relevant test and the new suite passed all 13 twice. An explicit matching edit also reproduced the result in 1.0. This finding documents a portability trade-off, without implying a regression in the upstream implementation.

The following preview in a local ptyprocess checkout is static. It requires both commits.

```bash
scopeaudit prove --auto --base fcef4bf302ee46eb27e364d976c78f482f126621 --head 7bb9ac0357daf7ba44c85396f0e0adc302fce3b3 --max-mutants 2
```
