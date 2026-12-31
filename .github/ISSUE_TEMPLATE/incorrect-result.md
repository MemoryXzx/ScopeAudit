---
name: Incorrect finding or missed change
about: Share a minimized, non-sensitive example for a static or runtime check
title: "[Review] "
---

## Expected and actual behavior

What changed? Which rule and test did you expect to see?

## Reproducer

Include two short, sanitized versions of the test and the command. State whether this was a snapshot, a working-tree diff, a committed PR review or a trusted dynamic run.

If a trusted rerun disagreed with pytest, include the observation status, whether files were edited quickly or kept the same timestamp, and whether a shared bytecode cache was enabled. Omit local paths. For an AI edit, mention whether you used a saved Guard session, a hook or a PR check. Do not attach the private conversation.

## Environment and policy

List ScopeAudit, Python, pytest, Git, operating system, relevant plugins, the scan scope and the failure policy. If the baseline matters, compare counts with and without `--no-baseline`.

Please do not include credentials, personal paths, private project code or entire raw reports. Use a private channel for security disclosures.
