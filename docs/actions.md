# Review a Python pull request

The [composite Action](../action.yml) reads Git objects. It does not run the target tests or import the target project. Use Git and Python 3.11 or later. Install no Python dependencies in the review job.

## Try the policy locally

Run the following command from an installed checkout or an isolated installation. Replace the base name if your target branch has another name. Fetch the base and enough history first.

```bash
scopeaudit pr --base origin/main --head HEAD --repository owner/project --out review-pr
```

The command reviews committed content. It does not look at unsaved or unstaged code. It resolves the merge base for the diff and uses the actual target commit for policy, just like the Action. Add `--exact-base` to compare commits directly. Choose a new destination directory each time. Inspect `review.html` for the human-readable report or `review.json` for a machine-readable result.

## Install the Action in another repository

Copy the following file into `.github/workflows/test-review.yml`. The example pins ScopeAudit to the full commit ID of [v1.1.0](https://github.com/MemoryXzx/ScopeAudit/releases/tag/v1.1.0). Review the new revision before changing the pin. The [vendored example](工作流示例.yml) also works when a trusted copy of `action.yml`, `src/scopeaudit` and `tools/ci_review.py` is kept under `tools/scopeaudit` on the base branch.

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
        uses: MemoryXzx/ScopeAudit@75e618508e492ba95d643f46c2d5881e7bfdbec9 # v1.1.0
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

## Use the 1.1 review queue

The summary separates the selected merge policy from severity. It orders incomplete or blocking findings first, then directional findings, and limits the display to 50 rows. Follow **Before**, **After** or **Caller** to inspect the original Git object. A deleted check has no fabricated head line. The annotation budget changes only what is displayed. The JSON and SARIF files preserve all active findings. For cross-file helpers SARIF includes a related caller location.

Automatic dynamic verification is **experimental**. For an eligible committed diff the summary includes a static `scopeaudit prove --auto` command with resolved revisions. It retains merge-base behavior when the target moved. Install a reviewed 1.1 build and fetch both revisions locally. When custom roots are supplied explicitly, reapply them with `--test-root`. Never add trusted execution to the incoming review job.

`triage.review_first` lists up to ten finding IDs. The additional numeric outputs `blocking`, `directional` and `omitted` count items triggering the policy, items prioritized by the directional queue and items beyond the annotation limit. The job exit code remains authoritative for a partial scan or a policy-level decision. For example, a maintainer may pass `max-annotations: 5` while reviewing all findings in the job artifacts.

## Read the results

- **Summary** lists up to 50 findings with the file, rule, test and source links. Deleted tests link to the old revision. Inline annotations are subject to GitHub's own display limits and changed-line coverage.
- **Artifacts** include HTML, JSON, Markdown and offline SARIF 2.1.0. Uploading to Code Scanning is a separate choice. The Action does not post comments, request write permissions or upload the report by itself.
- **Outputs** include `status`, `new`, `known`, `ignored`, `high`, `findings`, `priority`, `gate` and `report-path`. The gate can be 0 for a passing policy, 1 for a review violation or 2 for an incomplete scan. Failures before reporting may leave no artifact.
- **Trust** the target analyzer and workflow separately. Protect their changes with review. Never run `prove --trust` on incoming unreviewed code. See [security boundaries](../SECURITY.md).

This repository's [self-review workflow](../.github/workflows/scopeaudit.yml) checks out the analyzer from the target revision into `control` and the project history separately into `source`. That permits dogfooding changes before publishing an Action tag.

See [GitHub workflow commands](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands) and [secure use of actions](https://docs.github.com/en/actions/reference/security/secure-use).
