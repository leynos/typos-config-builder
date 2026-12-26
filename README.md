# typos-config-builder

[![Ask DeepWiki](https://deepwiki.com/badge.svg)](
https://deepwiki.com/leynos/typos-config-builder)

`typos-config-builder` provides one versioned Python 3.14 command-line
interface (CLI) for enforcing the estate's en-GB-oxendict spelling policy. Its
`gate` command refreshes the shared Oxford dictionary cache when the authority
is newer, merges a repository-local overlay, renders deterministic `typos.toml`
configuration, runs the pinned Typos binary over the tracked files, and
enforces the shared phrase corrections Typos cannot express.

The default authority is the live shared dictionary on the `main` branch of
`leynos/agent-helper-scripts`, so an edit to that dictionary reaches every
consumer on its next run without any consumer change. When the dictionary
cannot be downloaded and there is no cached copy, the gate checks against the
committed `typos.toml` and prints a warning. The packaged snapshot of the
dictionary is used only for a first run in a repository that has no
`typos.toml` yet.

Until the package has a registry release, consumers should pin an exact Git tag
so that an update is an explicit policy change:

```bash
uvx --from "git+https://github.com/leynos/typos-config-builder.git@v0.1.0" \
  typos-config-builder gate
```

Replace `v0.1.0` with the tag or complete commit identifier selected by the
consumer.

The package deliberately does not crawl repositories, harvest spelling data,
decide what new entries the shared dictionary accepts, install or orchestrate
Nixie or Merman CLI, or act as a general spelling-policy engine. See the
[user guide](docs/users-guide.md) for the consumer contract and the
[design](docs/typos-config-builder-design.md) for the scope boundary.
