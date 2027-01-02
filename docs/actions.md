# Review a Python pull request

The [composite Action](../action.yml) reads Git objects. It does not run the target tests or import the target project. Use Git and Python 3.11 or later. Install no Python dependencies in the review job.

## Try the policy locally

Run the following command from an installed checkout or an isolated installation. Replace the base name if your target branch has another name. Fetch the base and enough history first.

```bash
scopeaudit pr --base origin/main --head HEAD --repository owner/project --out review-pr
```

The command reviews committed content. It does not look at unsaved or unstaged code. It resolves the merge base for the diff and uses the actual target commit for policy, just like the Action. Add `--exact-base` to compare commits directly. Choose a new destination directory each time. Inspect `review.html` for the human-readable report or `review.json` for a machine-readable result.

## Install the Action in another repository

Copy the workflow below into `.github/workflows/test-review.yml`. It uses [v1.4.2](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.4.2). The example pins the [Action source commit for 1.4.2](https://github.com/MemoryXzx/ScopeAudit/commit/059f5fb6a46cd8d93503d9164bedfc86377bf3ac). Review the new commit before changing the pin. For a trusted local copy, use the [vendored workflow](工作流示例.yml) with `action.yml`, `src/scopeaudit` and `tools/ci_review.py` under `tools/scopeaudit` on the base branch.

```yaml
name: Test review
on: [pull_request]
permissions:
  contents: read
jobs:
  review:
    runs-on: ubuntu-latest
    timeout-minutes: 8
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          ref: ${{ github.event.pull_request.head.sha }}
          fetch-depth: 0
          persist-credentials: false
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0
        with:
          python-version: "3.12"
      - id: audit
        uses: MemoryXzx/ScopeAudit@059f5fb6a46cd8d93503d9164bedfc86377bf3ac # v1.4.2
        with:
          base: ${{ github.event.pull_request.base.sha }}
          head: ${{ github.event.pull_request.head.sha }}
          mode: pr
      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9
        if: ${{ !cancelled() && steps.audit.outputs.report-path != '' }}
        with:
          name: scopeaudit-review
          path: ${{ steps.audit.outputs.report-path }}
          retention-days: 7
```

Start with `fail_on = "never"` in the target branch policy. The Action inputs `fail-on`, `lang` and `max-annotations` override the corresponding project settings if supplied. `test-roots` accepts additional repo-relative folders on separate lines. `mode` defaults to `pr`. Use `snapshot` or `diff` to select a single view. `merge-base` defaults to `true`.

## Use the review queue

The summary separates the selected merge policy from severity. It orders incomplete or blocking findings first, then directional findings, and limits the display to 50 rows. Follow **Before**, **After** or **Caller** to inspect the original Git object. A deleted check has no fabricated head line. The annotation budget changes only what is displayed. The JSON and SARIF files preserve all active findings. For cross-file helpers SARIF includes a related caller location.

Automatic dynamic verification is **experimental**. For an eligible committed diff the summary includes a static `scopeaudit prove --auto` command with resolved revisions. It retains merge-base behavior when the target moved. Install a reviewed 1.4 build and fetch both revisions locally. When custom roots are supplied explicitly, reapply them with `--test-root`. Never add trusted execution to the incoming review job.

`triage.review_first` lists up to ten finding IDs. The additional numeric outputs `blocking`, `directional` and `omitted` count items triggering the policy, items prioritized by the directional queue and items beyond the annotation limit. The job exit code remains authoritative for a partial scan or a policy-level decision. For example, a maintainer may pass `max-annotations: 5` while reviewing all findings in the job artifacts.

## Read the results

- **Summary** lists up to 50 findings with the file, rule, test and source links. Deleted tests link to the old revision. Inline annotations are subject to GitHub's own display limits and changed-line coverage.
- **Artifacts** include HTML, JSON, Markdown and offline SARIF 2.1.0. Uploading to Code Scanning is a separate choice. The Action does not post comments, request write permissions or upload the report by itself.
- **Outputs** include `status`, `new`, `known`, `ignored`, `high`, `findings`, `priority`, `gate` and `report-path`. The gate can be 0 for a passing policy, 1 for a review violation or 2 for an incomplete scan. Failures before reporting may leave no artifact.
- **Trust** the target analyzer and workflow separately. Protect their changes with review. Never run `prove --trust` on incoming unreviewed code. See [security boundaries](../SECURITY.md).

This repository's [self-review workflow](../.github/workflows/scopeaudit.yml) checks out the analyzer from the target revision into `control` and the project history separately into `source`. That permits dogfooding changes before publishing an Action tag.

See [GitHub workflow commands](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands) and [secure use of actions](https://docs.github.com/en/actions/reference/security/secure-use).

## Optional PR comment

The [standalone Action](../distribution/action.md) also works from a trusted checkout. Keep the proposed working tree separate from the analyzer. The optional comment helper is in the full ScopeAudit source tree.

Run from trusted ScopeAudit source with a locally generated PR report. Supply the full PR head commit and the matching repository and number.

```sh
python -I -S -B tools/pr_comment.py --review pr-review/review.json --repo owner/project --pr 42 --head FULL_HEAD_SHA
```

Without `--publish` this only renders Markdown and does not access the network. A changed non-blocking PR can still warrant review. The preview links to the previous, proposed and selected caller lines, suggests a static plan when available and lists finding IDs. [Time-limited acceptance](config.md) must be reviewed on the base branch.

The [optional same-repository example](../examples/scopeaudit-comment.yml) is inactive under `examples`. It expects the ScopeAudit layout and a workflow named `ScopeAudit PR review`. It runs the trusted default-branch analyzer on Git objects, ignores incoming artifacts, skips forks and PRs without matching metadata and never runs tests. Adjust paths only for your own trusted deployment. Keep a separate write step with the job token available as `SCOPEAUDIT_GITHUB_TOKEN` only there. `--publish` enables GitHub.com writes. The helper rechecks base and head, updates a unique bot-owned marker, refuses ambiguous duplicates and skips identical or stale results. Network failures need manual inspection. Never grant a write token to code checked out from a proposed branch.
