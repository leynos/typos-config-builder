# Architectural decision record (ADR) 0004: Fall back to the committed configuration

## Status

Accepted; decided 2026-12-25: when the shared dictionary cannot be downloaded
and there is no cached copy, check against the committed `typos.toml`, leave it
unchanged, and print a warning that names the failed download.

## Date

2026-12-25.

## Context and problem statement

[ADR 0001](adr-0001-keep-the-builder-focused.md) made the live shared
dictionary the default authority and kept a packaged snapshot for runs that can
reach neither it nor a cached copy. A continuous integration (CI) runner starts
without a cache, so any failed download used the snapshot there.

The snapshot is as old as the pinned release. In
[a lading pull request](https://github.com/leynos/lading/actions/runs/51668152135)
it lacked two exceptions that the repository's committed `typos.toml`
contained. The gate rewrote the configuration from the snapshot and reported
two spelling errors in documents the pull request had not changed. Its log said
only `bootstrap: typos.toml`, so the outage looked like a real spelling error.
[Issue 212](https://github.com/leynos/typos-config-builder/issues/212) asked
for a decision.

## Decision drivers

- An outage must not produce false findings.
- An outage must not hide real spelling errors.
- A reviewed file must not change because a download failed.
- A reader of the log must be able to tell that the download failed.
- A repository's first run must still work without a network.

## Options considered

- **Keep using the snapshot.** The gate keeps running, but policy can move
  backwards without notice.
- **Fail closed.** The result is never wrong, but every outage blocks every
  consumer without a cache.
- **Make the behaviour selectable.** Each consumer would have to choose, and the
  default would still need this decision.
- **Use the committed configuration.** It is the last policy the repository
  reviewed, and it is present in every fresh checkout.

## Decision outcome

Use the committed configuration. For the default authority, a run without a
fresh dictionary uses, in order, a cached copy that was downloaded, the
`typos.toml` in the worktree, and the packaged snapshot. The snapshot therefore
serves only a repository that has no `typos.toml`. The same order applies to
`--offline`.

- The tracked file and the cache are not written in the fallback.
- The current overlay is applied over the committed policy for that run only, so
  a change that adds an accepted word does not fail because of an outage.
- An explicit `--source` still fails when it cannot be reached and has no cached
  copy, because the committed file may not have come from it.
- An unusable committed file is an error. Replacing it would discard work on the
  strength of an outage.

## Known risks and limitations

- `typos.toml` does not contain the shared phrase corrections, so the fallback
  does not check them, and says so. Taking them from the snapshot would bring
  back the outdated policy this decision removes.
- The committed file can be older than the live dictionary. A word that shared
  policy has accepted since then is still reported until the download works.
- An entry deleted from the overlay stays in force during the fallback, because
  generated output does not record the origin of an entry.

## Outstanding decisions

None.
