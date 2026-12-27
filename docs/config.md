# Configuration and accepted findings

## Choose your policy

Run `scopeaudit init` at the Git root for a starter file. A root-level `scopeaudit.toml` takes precedence over `[tool.scopeaudit]` in `pyproject.toml`. Files are not merged. `scopeaudit config --json` validates the effective policy and baseline.

```toml
version = 1
lang = "en"
fail_on = "never"
baseline = "auto"
max_annotations = 10
test_roots = ["qa"]
exclude = ["tests/fixtures/generated/**"]
ignore = []

[per_file_ignores]
"tests/generated/**" = ["unused_comparison"]
```

When using `pyproject.toml`, start with `[tool.scopeaudit]` and use `[tool.scopeaudit.per_file_ignores]` for the mapping. Use `scopeaudit rules` to list stable rule IDs or `scopeaudit rules unused_comparison` to inspect one.

| Key | Meaning |
|---|---|
| `lang` | `en` by default or `zh`. Override with `--lang`. The editor has its own display language setting. |
| `fail_on` | `never`, `directional`, `high` or `review`. Incomplete scans fail under every policy. |
| `baseline` | `auto` uses a matching file if present, `required` insists on the appropriate baseline, `off` disables it. |
| `test_roots` | Additional root-relative directories alongside test naming conventions. |
| `exclude` | Removes paths from the scan entirely. Avoid broad patterns. |
| `ignore` and `per_file_ignores` | Exclude selected rules from the gate while retaining their records in the report. Parse failures cannot be ignored this way. |
| `max_annotations` | 0 through 100. The default is 10. Zero still produces the summary and artifacts. |

Globs are case-sensitive. Use `/`, `*` and `?` for path segments. A separate `**` matches zero or more directories. Unknown settings fail validation. Neither project settings nor the issue baseline can authorize code execution.

## Introduce a baseline

1. Run `scopeaudit diff --snapshot --head HEAD --out reports`. Fix obvious mistakes and commit those fixes.
2. Inspect all remaining items before accepting them. Run `scopeaudit baseline create` to record that committed snapshot. Commit the policy and `scopeaudit-baseline.json` after review.
3. Run `scopeaudit baseline check` on a later commit. For a complete inventory without the baseline, run `scopeaudit diff --snapshot --no-baseline`.
4. Review unmatched records. A changed path or scope can also cause a mismatch. Update with `scopeaudit baseline create --force` only after reviewing the current inventory. A malformed file is never overwritten automatically.

A fingerprint uses relative path, test identity, rule ID and structural evidence. It does not contain the original source text or test name in plain text. Repeated findings consume only the accepted number of occurrences. Edits to the check, path, helper, structural model or extraction rules may produce a new fingerprint. Review stale entries after upgrades.

A **diff baseline** records accepted transitions between two versions. Use `scopeaudit baseline create --base main --head HEAD` and recheck with the same options. Omitting `--head` in diff mode includes the working tree. The file represents one mode at a time. A snapshot baseline cannot hide a new diff. `scopeaudit pr` combines a trusted snapshot inventory with the diff if needed.

In normal development prefer `auto`. With `required`, a single-view scan of the wrong kind will stop. Use `--no-baseline` to audit all unsuppressed findings and `--no-config` to ignore local policy and baseline in a standalone diff. These bypasses are not available in PR review.

## Exit codes

0 means the selected policy passed, 1 means the gate blocked a change, and 2 means invalid input or an incomplete review. Default `never` is advisory. `directional` is the starting point for teams that have measured their own false positives. The raw `high` and full `review` gates use different criteria. Reports can contain information even when the status is `NO_SIGNAL`.

The pytest plugin's execution inventory is a separate record. Use `--scope-save` and `--scope-check` only on trusted code, and `--scope-lang zh` for a Chinese inventory report.

## Accept one intentional change for a limited time

In `scopeaudit.toml` append a root-level entry for one exact review ID. Replace the example ID, justification and UTC date with an actual reviewed decision. In `pyproject.toml` use `[[tool.scopeaudit.acceptance]]` instead.

```toml
[[acceptance]]
id = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
reason = "Design review explicitly permits one additional retry until the migration ends."
expires = 2027-02-01
```

Use the 64-character lowercase fingerprint in the PR report. Each unique entry can accept one eligible occurrence per scan through the given UTC date. Invalid entries, duplicates, more than 256 decisions or missing reasons are rejected. Reasons are visible in reports. Keep them short, single-line and free of secrets. A change of evidence can produce a new ID. Expired matches return to review even if covered by broader filters. Unknown findings, duplicate-definition warnings and snapshot inventory checks cannot be accepted through this mechanism. Inspect `acceptances.applied`, `expired` and `unmatched` in the JSON.

The PR and staged gate use the trusted base settings. A PR cannot exempt itself by adding an acceptance. The guard uses the policy saved at start. A local diff without a pinned base can use working-tree settings. Review policy changes in their own trusted process.
