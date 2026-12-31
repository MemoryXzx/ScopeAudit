# ScopeAudit · review Python tests

This read-only composite action checks a Python change against the base branch's review policy. It identifies weaker assertions, removed checks, snapshot changes, CI failure overrides and selected changes in application code. It needs Python 3.11+ and Git on the runner. The action does not install dependencies, run project tests, publish comments or upload source code.

## Use the standalone Action

Place this entire extracted action under `tools/scopeaudit` in the **trusted base** repository. Retain the MIT license and both subdirectories. The two checkouts must stay separate. To use the hosted Action instead, follow the [1.4.0 workflow](https://github.com/MemoryXzx/ScopeAudit/blob/v1.4.0/docs/actions.md).

```yaml
name: Review Python tests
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
          ref: ${{ github.event.pull_request.base.sha }}
          path: control
          persist-credentials: false
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          ref: ${{ github.event.pull_request.head.sha }}
          fetch-depth: 0
          path: source
          persist-credentials: false
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0
        with:
          python-version: "3.12"
      - id: audit
        uses: ./control/tools/scopeaudit
        with:
          base: ${{ github.event.pull_request.base.sha }}
          head: ${{ github.event.pull_request.head.sha }}
          path: source
          fail-on: never
      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9
        if: ${{ !cancelled() && steps.audit.outputs.report-path != '' }}
        with:
          name: scopeaudit-review
          path: ${{ steps.audit.outputs.report-path }}
          retention-days: 7
```

## Interpret the results

Start with `fail-on: never`. Move to `directional` to gate high priority or supported relaxations, `high` for raw high severity, or `review` for the full review queue. Incomplete scans still fail. `lang: zh` switches to Chinese. The default PR view compares with the merge base, using the target commit's settings. The job summary links to both sides and the caller when available. The outputs include `status`, `gate`, `blocking`, `directional`, `omitted`, `new`, `known`, `ignored`, `high`, `findings`, `priority` and `report-path`. See [the project](https://github.com/MemoryXzx/ScopeAudit) for the full CLI.

Alerts indicate changes to review, not intent. Treat the reports as potentially sensitive and use a suitable retention policy. Never give unreviewed PRs trusted execution or release credentials.
