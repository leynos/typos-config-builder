# typos-config-builder users' guide

This guide is for repositories that generate a tracked `typos.toml` from the
shared en-GB-oxendict dictionary and a narrow local overlay, and that run the
`gate` command as their spelling quality gate.

## Pin the invocation

Until a package registry release exists, pin the complete Git tag or commit
identifier at the consumer boundary:

```bash
uvx --from "git+https://github.com/leynos/typos-config-builder.git@v0.1.0" \
  typos-config-builder gate
```

Replace `v0.1.0` with the selected tag or commit. The exact revision makes
policy changes reviewable. Consumers should not invoke an unpinned branch or
latest revision.

After registry publication, the equivalent form pins the released package
version:

```bash
uvx --from typos-config-builder==X.Y.Z typos-config-builder gate
```

## Run the whole gate

One command performs the entire spelling gate. It regenerates `typos.toml` from
the live shared dictionary, runs the pinned Typos binary over the tracked
files, and enforces the shared phrase corrections that Typos cannot express:

```bash
uvx --from "git+https://github.com/leynos/typos-config-builder.git@v0.1.0" \
  typos-config-builder gate
```

A consumer repository needs nothing else. It owns an optional
`typos.local.toml` overlay, two `.gitignore` lines, and this one command. There
is no vendored script to copy, no Typos version to pin, and no builder revision
to bump when the shared dictionary changes.

The two `.gitignore` lines keep the untracked cache out of version control:

```gitignore
.typos-oxendict-base.json
.typos-oxendict-base.toml
```

`--repository PATH` gates another repository, `--source SOURCE` selects an
alternative authority, and `--offline` forbids refresh from the authority.
`--scope` selects what Typos is given:

| Scope                | Files checked                                               |
| -------------------- | ----------------------------------------------------------- |
| `markdown` (default) | Tracked files whose suffix is `.md`.                        |
| `all`                | Every tracked file, including hidden files and directories. |

The gate always generates configuration in write mode, never in drift-check
mode. Because the authority is live, a tracked `typos.toml` drifts whenever
shared policy changes, so a drift check would fail every consumer on every
dictionary edit.

Typos writes its own findings. Phrase findings follow, in the format
`check-phrases` uses. Both checking stages always run: a Typos finding never
suppresses a phrase finding, so one run reports every class of problem.

Exit codes are:

| Exit code | Meaning                                                  |
| --------- | -------------------------------------------------------- |
| 0         | Nothing to correct.                                      |
| 1         | The gate could not run to completion.                    |
| 2         | Typos or the phrase check reported at least one finding. |

Exit code 1 prints a single `error: ...` line on standard error, never a
traceback. An environment without the pinned Typos binary is reported that way
rather than as a missing-file traceback.

## Repository files

The builder operates on four files in the consumer repository:

- `.typos-oxendict-base.toml` is the untracked local cache of the shared
  dictionary.
- `.typos-oxendict-base.json` is untracked refresh metadata.
- `typos.local.toml` is the tracked repository-specific overlay.
- `typos.toml` is the tracked, deterministic generated output.

The shared dictionary remains authoritative for estate-wide Oxford spellings.
The local overlay is only for repository-specific accepted terms, corrections,
patterns, and file exclusions. It must not weaken or contradict the shared
policy.

### Withdraw a shared ignore pattern

A repository that needs stricter checking than the shared policy provides may
list exact shared ignore expressions under `[patterns] remove` in
`typos.local.toml`:

```toml
schema = 1

[patterns]
remove = ['`[^`\n]+`']
```

Generation unions the shared and local `ignore` lists and then subtracts every
entry in `remove`, so a withdrawn pattern never reaches `typos.toml`. Matching
is by exact expression text. Removing a pattern the shared base does not
contain is a harmless no-op, so an overlay does not break when shared policy
retires a pattern. Listing the same expression under both `ignore` and `remove`
is contradictory and is rejected. Withdrawals are policy metadata: they are
never rendered into the generated configuration.

### Confine an ignore pattern to Markdown

Available from 0.1.2. Some repositories want a mask to apply to prose but not
to code. List those expressions under `[patterns] markdown_only` in
`typos.local.toml`:

```toml
schema = 1

[patterns]
markdown_only = ['`[^`\n]+`', '(?s)```.*?```']
```

Each listed expression is withheld from the merged `[default]` ignore set,
whether the shared dictionary or the local `ignore` list supplied it, and is
rendered under a Markdown-scoped table instead:

```toml
[type.markdown]
extend-glob = [
    "*.md",
]
extend-ignore-re = [
    "(?s)```.*?```",
    "`[^`\n]+`",
]
```

The example above is cuprum's case. Its architecture decision record 009
requires Oxford spelling in source identifiers, so masking inline code spans
and fenced blocks everywhere would let a misspelled identifier through. Under
`markdown_only` the two masks relax the documentation checks alone, and Rust
source is still checked in full.

An expression does not have to exist in the shared dictionary to be confined:
listing one that is absent simply scopes it to Markdown. Entries are validated
for regex safety exactly like `ignore` entries. `remove` withdraws a confined
expression as well as an ignored one, so a repository can drop a Markdown mask
the shared dictionary ships. Listing the same expression under both `remove` and
`markdown_only` in one overlay is contradictory and is rejected.

See [the migration guide for 0.1.2](migration-guide-0-1-2.md) for the steps a
consumer whose legacy output carried a `[type.markdown]` table should take.

The `[type.markdown]` table is omitted entirely when the list is empty, so a
repository that does not use the key generates byte-identical output.

## Document the gate in AGENTS.md

Available from 0.1.3. Coding agents read a repository's `AGENTS.md`, so each
consumer documents the gate there with one canonical block: the text in
[AGENTS.md spelling block](agents-md-spelling.md), copied verbatim with its
`typos-config-builder:agents-md` start and end markers. The block replaces any
other spelling or Typos prose in `AGENTS.md`. It tells an agent to commit the
`typos.toml` the gate regenerates, and to put a regeneration unrelated to its
work in a separate base pull request. Take the block from the release the
repository pins.

## Generate configuration

Run the command without `--check` to refresh the cache, merge the local
overlay, and atomically write `typos.toml`:

```bash
uvx --from "git+https://github.com/leynos/typos-config-builder.git@FULL_COMMIT_SHA" \
  typos-config-builder
```

The command uses the current directory as the consumer repository. Pass
`--repository PATH` to select another repository. `--source SOURCE` selects an
explicit alternative authority.

Use `--offline` to forbid refresh from the configured authority. With the
default source and no valid cache, the run falls back to the committed
`typos.toml` (see When the dictionary cannot be downloaded, below); with an
explicit `--source`, `--offline` requires an already-valid cache.

## Shared dictionary authority

The default authority is the live shared dictionary on the `main` branch of
`leynos/agent-helper-scripts`:

```plaintext
https://raw.githubusercontent.com/leynos/agent-helper-scripts/refs/heads/main/data/typos-oxendict-base.toml
```

Because the authority is live, an edit to the shared dictionary reaches every
consumer on its next run. No consumer change, pin bump, or builder release is
required to pick up a new accepted word.

A refresh treats HTTP 429 like the temporary server statuses 500, 502, 503, and
504: the run keeps a valid cache for the selected authority and reports
`stale-cache` rather than failing. A response body larger than ten mebibytes is
rejected with an error before any parsing or validation, and the cache is left
untouched, so a misrouted or hostile response cannot exhaust memory or replace
shared policy.

### When the dictionary cannot be downloaded

A connection failure, HTTP 429 or a temporary server status, or `--offline`
leaves a run without a fresh dictionary. The run then uses the first of these
that exists, and names its choice in the status line:

| Status        | Policy used                                     | `typos.toml`                |
| ------------- | ----------------------------------------------- | --------------------------- |
| `stale-cache` | The cached copy of the dictionary.              | Regenerated from that copy. |
| `committed`   | The `typos.toml` already in the repository.     | Left unchanged.             |
| `bootstrap`   | The snapshot of the dictionary in this package. | Created for the first time. |

With `--offline`, a run that uses the cached copy reports `offline-cache`.

The `committed` and `bootstrap` fallbacks each print a `warning: ...` line on
standard error, before any finding. The line names the dictionary that could
not be downloaded and, for `committed`, the reason. They apply to the default
source only: an explicit `--source` that cannot be reached and has no cached
copy fails with exit code 1. Any other HTTP error, such as 404, also fails with
exit code 1, because it means that the authority is wrong rather than briefly
unavailable.

In a `committed` run:

- Exit codes keep their meaning. A word that the committed configuration
  rejects still fails the gate with exit code 2.
- `typos.local.toml` still applies. If it has changed since `typos.toml` was
  generated, the gate checks with both together, using a temporary
  configuration, and a second warning asks for `typos.toml` to be regenerated
  later. An entry deleted from the overlay stays in force until then, because
  the committed file does not record where an entry came from.
- The shared phrase corrections are not checked, because `typos.toml` does not
  hold them. Phrase corrections in `typos.local.toml` are.
- No cache is written, so a separate `check-phrases` run still reports the
  missing cache with exit code 1.
- `--check` reports drift only when `typos.toml` does not reflect
  `typos.local.toml`.
- A `typos.toml` that cannot be read as a Typos configuration fails the run
  with exit code 1 and is not replaced.

A `typos.toml` that exists but is not yet committed is treated in the same way.
A cache that an earlier run seeded from the packaged snapshot does not count as
a cached copy once the repository has a `typos.toml`.

## Check for drift

`--check` refreshes the cache, merges the local overlay, and compares the
deterministic rendering with tracked `typos.toml`, exiting non-zero on drift
without rewriting the tracked file. It is a local inspection tool, useful when
reviewing whether an overlay change alters the rendered output.

Because the authority is live, a tracked `typos.toml` drifts whenever the
shared dictionary changes, so continuous integration (CI) must not run
`--check` against a tracked `typos.toml`: that would fail every consumer's
build on every shared dictionary edit. Use `gate`, which always writes the
current rendering before checking it with Typos and the phrase check, for the
CI-facing spelling gate.

## Check phrase corrections

Typos tokenizes on punctuation, so it can never enforce a hyphenated phrase.
The shared dictionary carries those phrases under `[phrases.corrections]`, and
`check-phrases` applies them to a repository's tracked text:

```bash
uvx --from "git+https://github.com/leynos/typos-config-builder.git@FULL_COMMIT_SHA" \
  typos-config-builder check-phrases --repository .
```

The command reads `.typos-oxendict-base.toml`, merges `typos.local.toml` when
it is present, and scans every tracked file present in the worktree except the
policy documents themselves; tracked paths already absent from the worktree
(such as unstaged deletions) are omitted from selection. A finding is printed
as a location, the phrase as written, and the prescribed replacement:

```plaintext
docs/users-guide.md:42:15: some-phrase -> somephrase
```

A phrase matches case-insensitively and only when neither neighbouring
character is a word character nor a hyphen, so a longer compound is never
reported. Text matched by a shared or local ignore expression is blanked before
scanning, with every line and column preserved, so a finding's location is the
location in the original file. Overlapping ignored spans are marked against the
original text and blanked together, so masking one span never exposes another.

File exclusions are applied with gitignore semantics over the policy's
normalized order. Generation sorts every policy list, so a re-inclusion such as
`!README.md` is ordered before the `*.md` it was written to qualify and has no
effect. Express exclusions without relying on re-inclusion.

A tracked file whose bytes are not valid UTF-8 is treated as binary and
skipped, so a tracked image, font, archive, or compiled artefact does not fail
the gate. The check still fails closed on a tracked file that cannot be read at
all, because that means the worktree changed under the scan and a skipped file
is exactly the one most likely to have drifted. Tracked symlinks are skipped so
the scan cannot follow a link out of the repository.

The phrase check considers regular tracked files up to 1 MiB. It skips larger
files, binary content, paths that resolve outside the repository, and other
non-regular entries such as FIFOs and devices. This per-file size limit bounds
the time and memory spent checking each input. A tracked file replaced by a
directory fails the phrase scan closed with exit code 1.

Available from 0.1.4, each input is opened beneath the repository root without
following a link, and the opened file is then re-verified against a fresh walk,
so a directory moved out of the worktree during the scan fails the check rather
than being read. Every skip is reported as one debug record and as a
`metric phrase_scan_files_skipped_total{reason=...}=N` line on standard error;
a fail-closed scan writes `metric phrase_scan_files_failed_total{reason=...}=1`
before it exits. Neither channel carries a tracked path or file content, so a
log consumer never learns which file was skipped from the metric alone.

See [the migration guide for 0.1.4](migration-guide-0-1-4.md) for the steps a
consumer should take, and for the inputs that are now skipped.

Exit codes are:

| Exit code | Meaning                                                           |
| --------- | ----------------------------------------------------------------- |
| 0         | No prohibited phrase was found.                                   |
| 1         | Policy could not be loaded, or tracked text could not be scanned. |
| 2         | At least one prohibited phrase was found.                         |

Exit code 1 prints a single `error: ...` line on standard error, never a
traceback. A missing `.typos-oxendict-base.toml` names the builder invocation
that creates it.

## Builder workflow

The CLI performs a small, ordered workflow:

1. Refresh the cached shared dictionary only when the configured authority is
   newer than the valid local cache.
2. Load the cached dictionary and merge `typos.local.toml` when the overlay is
   present.
3. Render `typos.toml` deterministically.
4. Atomically write the rendered content, or compare it with the tracked file
   when `--check` is set.

The refresh operation preserves a valid cache when the configured authority is
temporarily unavailable. With the default source, a run that has no valid cache
and cannot reach the authority uses the committed `typos.toml` unchanged, or
the bundled snapshot when the repository has no `typos.toml`; an explicit
`--source` has no such fallback and fails instead.

The `gate` command performs the same workflow in write mode and then runs the
pinned Typos binary and the phrase check, so a consumer needs no separate Typos
invocation. Entries under `[phrases.corrections]` are never rendered, because
Typos tokenizes hyphenated phrases as separate words and would silently ignore
them; the gate applies them itself.

## Deliberate limits

The package runs the pinned Typos binary and enforces the shared phrase
corrections, but it still does not:

- discover or crawl the code estate;
- harvest words, or decide what new entries the shared dictionary accepts;
- interpret, summarize, or rewrite the findings Typos reports, beyond
  relaying them;
- install or orchestrate Nixie or Merman CLI; or
- provide a general-purpose policy or configuration framework.

These limits keep the package focused on applying the shared spelling policy
consistently, rather than becoming a general estate-tooling platform. See
[ADR 0001](adrs/adr-0001-keep-the-builder-focused.md) for the full boundary and
its 2026-09-14 amendment.

## Migrating an existing consumer

See [the migration guide for 0.1.0](migration-guide-0-1-0.md) for the full
steps and behaviour changes. In short, a repository that already carries a
vendored generator, a phrase-check script and test, and a Makefile block naming
a Typos version and a builder commit can replace all of it with the `gate`
command:

1. Delete the vendored generator script, the vendored phrase-check script,
   and their tests.
2. Drop the `TYPOS_VERSION`, `PATHSPEC_VERSION`, and builder-commit Makefile
   variables, and any helper targets that existed only to invoke them (for
   example a `spelling-helper-test` target).
3. Replace the spelling Makefile target with a single call to `gate`,
   pinned to `v0.1.0`:

   ```bash
   uvx --from "git+https://github.com/leynos/typos-config-builder.git@v0.1.0" \
     typos-config-builder gate
   ```

4. Add the two `.gitignore` lines for the untracked cache, if they are not
   already present.
5. Regenerate `typos.toml` once by running the command above, and review the
   diff.
6. Remove any local overlay entries added only to protect the Azure or
   GitHub-flavoured Markdown (GFM) style-guide product names once the shared
   dictionary carries them; check the regenerated `typos.toml` for the
   corresponding entries before deleting the overlay lines.
