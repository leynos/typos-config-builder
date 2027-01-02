# Developer guide

This guide is for maintainers of the focused `typos-config-builder` package. The
[design](typos-config-builder-design.md), [repository layout](repository-layout.md),
and [scope decision](adrs/adr-0001-keep-the-builder-focused.md) define its
boundaries.

## Implementation contract

The package targets Python 3.14 and exposes its CLI through the
`pyproject.toml` console entry point. Cyclopts parses three commands over
`pathlib` filesystem paths:

- the **default command** refreshes the cache, merges the overlay, and
  renders `typos.toml`, writing it or, with `--check`, reporting drift without
  writing;
- **`check-phrases`** loads the cached and merged policy and scans tracked
  text for `[phrases.corrections]` violations, independent of Typos; and
- **`gate`** composes the two: it runs the default command in write mode,
  then the pinned Typos binary, then the phrase check, and exits with the worst
  of the two checking stages' results.

`cli.py` is the only module every other module is free of. It imports `builder`
for the default command, `gate` for the composed workflow, and `phrases` for
`check-phrases`. Keep policy parsing, cache refresh, overlay merging,
deterministic rendering, and drift checking free from repository discovery or
external-tool orchestration.

### Module dependency edges

The package keeps a small, acyclic dependency graph:

- `cli` imports `builder`, `phrases`, `gate`, `phrase_scan_reporting`, and
  `fallback_reporting`.
- `gate` imports `builder`, `committed`, `phrases`, `phrases_files`,
  `phrase_scan_reporting`, `fallback_reporting`, and `gate_types`, whose values
  it re-exports.
- `fallback_reporting` imports `builder`, and only the command modules `cli`
  and `gate` import it. The builder prints nothing: `BuildResult.missing` and
  `ConfigBuilderError.missing` say why the shared dictionary was unavailable,
  and this module turns them into warnings.
- `phrases` imports `builder`, `policy`, `phrase_matching`, and `pathspec`
  only, and never the filesystem layer. `phrase_matching` is a leaf that imports
  `patterns` at runtime: it masks ignored spans and reports prohibited phrases
  over a string, performing no I/O. Both are queries: they return typed
  outcomes and never publish a diagnostic or metric.
- `phrase_source` imports `phrases`, `phrase_scan`, `phrase_scan_results`, and
  `phrases_files`, and only the command boundary imports it. It is the one
  adapter that knows both the domain vocabulary and the filesystem layer.
  `phrase_scan` imports `phrases_files` and the leaf `phrase_scan_results`
  module for fixed eligibility and read outcomes; it returns typed outcomes
  without publishing.
- `phrase_scan_reporting` imports `phrases` and `phrase_source`, and only the
  command modules `cli` and `gate` import it. It owns the single composition
  point that runs the query and publishes its outcomes, so a command cannot
  report a completed scan without also reporting a failed one.
- `phrases_files` imports the `phrase_file_open` dispatcher to open one
  descriptor safely. The dispatcher loads `phrase_file_open_windows` only on
  Windows; that adapter uses `phrase_file_open_windows_native` for native API
  bindings and owns platform-specific no-follow traversal and containment
  checks. Only `phrases_files.read_tracked_text` may call the dispatcher. These
  open helpers do not read content or expose a general filesystem API. Keep
  outcome mapping and bounded reading in `phrases_files` so callers cannot
  bypass the phrase-scan result boundary.
- `builder` imports `cache`, `committed`, `policy`, and `render`. `committed`
  imports `policy` and `render` only.
- `cache` imports `http` (as a function-local import, to keep the module
  loadable without pulling in the HTTPS stack at import time), and `http`
  imports `remote`. That dependency runs in one direction only, so shared
  helpers belong in `remote.py` rather than being imported back out of
  `http.py`.

`patterns` and `generated` import nothing else from the package. `policy`
imports only those two, and `render` imports only `policy` and `generated`, so
lower-level modules can depend on any of them without risking a cycle.

### Subprocess owners

Exactly two modules start a process, and each owns a different tool:

- `phrases_files.py` runs `git`, resolving the executable through
  `shutil.which` and closing standard input so a command double cannot wedge
  the gate on an inherited terminal. It lists tracked files and reads their
  text, failing closed as described below.
- `gate.py` runs the pinned Typos binary. The console script must be
  installed beside `sys.executable`; there is no `PATH` fallback, so an
  unrelated Typos binary elsewhere on `PATH` can never stand in. Paths are
  submitted in chunks so a large repository cannot exceed the platform's
  command-line length limit, and the worst exit code of every chunk is the
  stage's result.

Neither module imports the other's subprocess call; `gate.py` reaches tracked
files through `phrases_files.tracked_files` directly, and the domain reaches
Git enumeration only through the `phrase_source` adapter.

### The four-hundred-line rule

Keep each module under four hundred lines; split a module into a sibling before
appending further behaviour once it approaches the limit. Headroom is thin in
`phrase_file_open_windows_native.py` at 397 lines, `remote.py` at 395 lines,
`phrases_files.py` at 386 lines, and `policy.py` at 386 lines. `gate.py` is at
351 lines after its value types moved to `gate_types.py`. `phrases.py` is at
346 lines, its pure matcher `phrase_matching.py` at 227, the `phrase_source.py`
adapter at 172, and `phrase_scan_reporting.py` at 241. The `remote.py` module
owns the HTTPS path, the bounded response read, the cache-identity checks, and
the bounded refresh diagnostics. Prefer a new sibling module over growing any
of these further. `GateOptions` groups the authority, cache policy, and scope
because `gate` would otherwise exceed the repository's four-argument limit once
the runner seam is included; `TyposInvocation` does the same for `run_typos`.
The runner seam is a `typ.Protocol` naming only the subset of `subprocess.run`
the gate uses, so a test records invocations without starting a process.

### Fallback to the committed configuration

`builder.build` offers the packaged snapshot to `cache.refresh` only when the
repository has no `typos.toml`. Otherwise it catches
`cache.NetworkUnavailableError` and `cache.CacheMissingError`, the two ways a
refresh reports that no dictionary is available, and returns a `BuildResult`
whose `fallback` holds the policy that `committed.load` recovered and whose
`missing` says why it was needed. `remote.cache_can_stand_in` keeps a cache
that was seeded from the snapshot from serving in that case, because it was
never downloaded.

`policy.load_generated` turns the generated configuration back into a
`Dictionary`, and the ordinary `policy.merge` then applies the overlay. Entries
the overlay decides are dropped from the committed side first: the committed
file also contains the overlay it was generated with, so an entry edited since
then would look like a conflict with shared policy. That match ignores case, as
Typos does. `load_generated` rejects a key, locale, or Markdown glob that
generation could not have written, because rendering again would hide the
change. The permitted keys come from `render.generated_shape`, which parses the
renderer's own output, so a setting added to the renderer needs no second list;
an optional table must be switched on there. When the overlay adds nothing,
Typos reads the tracked file itself. When it does, `committed.configuration`
writes the combined policy to a temporary directory and `gate` passes it with
`--isolated`, without which Typos would layer the tracked file beneath it and
restore patterns the overlay withdraws.

Tests inject a failure by replacing `remote._HTTPS_OPENER`; they never depend
on a real outage.
[ADR 0004](adrs/adr-0004-fall-back-to-the-committed-configuration.md) records
the decision.

### Type-scoped rendering

Available from 0.1.2, `render.py` emits one optional table beyond the fixed
skeleton. When merged policy carries any `markdown_patterns`, a
`[type.markdown]` table is written between the `[default]` array and
`[default.extend-words]`, holding an `extend-glob` of `*.md` and the sorted
confined expressions. When the tuple is empty the table is omitted entirely, so
output stays byte-identical for every repository that does not use
`[patterns] markdown_only`.

The withdrawal happens in `policy.merge`, not in the renderer: the merge
subtracts the merged Markdown set from the unioned default ignore set, so a
confined expression appears in exactly one of the two tables. `remove` applies
to both sets, so an overlay can withdraw a confinement the shared authority
supplied. A further type-scoped table should follow the same split, with the
selection rule in `policy.py` and the emission in a small helper in
`render.py`, so the renderer stays a pure function of normalized policy.

### Fail-closed and worktree-escape rules

A tracked file whose bytes are not UTF-8 is binary as far as a phrase check is
concerned, so the filesystem layer returns an internal result with no text and
a fixed read outcome. `scan_eligibility`, `read_tracked_text`, and
`phrase_scan.read_scannable_text` classify and read without logging, and
`phrase_source.RepositoryTextSource` maps each filesystem outcome to a domain
`SkipReason` or `ScanFailureReason`, raising `phrases.PhraseScanError` for a
fail-closed read. `phrases.find_phrases` is then a pure query over the injected
`TrackedTextSource` port: it neither reads a file nor logs. The port enumerates
paths and reads text as two operations, so the query drops a policy document or
an excluded path before asking for its text and such a path can never fail the
scan. `phrase_scan_reporting.find_and_publish` remains the single publication
point, used by `cli.check_phrases` and `gate`. Publication is one debug record
per outcome, carrying the fixed decision and error class but never a tracked
path or its content, plus `phrase_scan_files_skipped_total` and
`phrase_scan_files_failed_total` counter lines labelled by fixed reason on
standard error. Every publishing function accepts an optional `stream` writer,
so a caller or a test can capture the counter lines without replacing the
process's standard error. A library caller can therefore run the scan without
inheriting an observability side effect. Repositories legitimately track
images, fonts, archives, and compiled artefacts, and failing on them would fail
the gate in any such repository.

Regular tracked files larger than 1 MiB are also skipped by the phrase scan.
`scan_eligibility` applies the limit when
`phrase_scan._scan_eligibility_for_path` supplies it; `is_scannable` is
uncapped by default for Typos selection. `read_tracked_text` validates the
opened descriptor before reading and caps the read at one byte beyond the
limit. POSIX opens each path component relative to the worktree descriptor
without following links, then re-walks the path and compares device and inode
numbers, so a directory renamed out of the worktree during the open fails
closed with `ESTALE` rather than being read. Concurrent in-place modification
of an already-contained file is outside that guarantee, because the descriptor
keeps naming the bytes it was opened on. Windows opens each component relative
to a held directory handle with `FILE_OPEN_REPARSE_POINT`, rejects reparse
points before traversal, and checks the final descriptor remains inside the
worktree before reading. This limit intentionally defines which tracked text
the phrase check examines.

The phrase scan still fails closed on a read error: the adapter maps an
unreadable tracked file to `PhraseScanError` with the underlying `OSError`
chained, rather than skipping it, because that signals the worktree changed
under the scan and a silent skip hides exactly the file most likely to have
drifted. Masking marks every ignored span against the original text and blanks
the marked characters in one pass, which keeps offsets exact and keeps
overlapping spans ignored; a sequential substitution per pattern does not.

Tracked files are enumerated with their index modes, and submodule gitlinks
(mode 160000) are dropped at that point so neither the phrase scan nor the
Typos run ever sees them. A remaining tracked path is skipped, not read, when
it is a symlink, a non-regular entry such as a FIFO or device, or when
resolving it lands outside the worktree through a symlinked parent. The phrase
reader validates the opened descriptor against regular-file and containment
requirements before reading from it. For the phrase scan, a tracked file
replaced by a directory raises `PhraseScanError`; it is a worktree anomaly
rather than policy. Typos selection skips such a path.

The domain owns the port. `phrases.TrackedTextSource` defines the two methods a
source supplies, `tracked_paths` and `read`, and
`phrase_source.RepositoryTextSource` is the only worktree adapter. A new
adapter must enumerate paths without reading them, report a read as a domain
record (`TrackedText` or `SkippedInput`), must not expose a filesystem enum
through `PhraseScanResult`, and must raise `phrases.PhraseScanError` rather
than a filesystem error. Keeping enumeration and reading apart is what lets the
query apply its policy before any file is opened. Label mapping belongs only in
`phrase_scan_reporting`, so a domain reason reaches a log or metric through its
explicit mapping there.

Typos execution is in scope per the amendment to
[ADR 0001](adrs/adr-0001-keep-the-builder-focused.md): running the pinned Typos
binary and enforcing `[phrases.corrections]` are part of applying the shared
policy consistently, not general-purpose tool orchestration.

The Python implementation accepted in
[Weaver pull request 190](https://github.com/leynos/weaver/pull/190) is the
minimum quality baseline. Subsequent implementation should preserve its typed
boundaries, deterministic output, validated cache behaviour, bounded error
handling, and focused tests. This reference is a floor for implementation
quality, not permission to copy consumer-specific behaviour into the package.

## Coverage publication

The coverage run is the suite's only run on each event: `ci.yml` on a pull
request and `coverage-main.yml` on a push to `main`. An `act-validation.yml`
workflow used to run `make test WITH_ACT=1` beside both, but no test reads the
`RUN_ACT_VALIDATION` variable that flag sets, so it ran the same 251 tests a
second time and was removed. `tests/test_suite_runs_once.py` keeps any other
workflow step, or local composite action step, from running the suite again. It
reads commands through `tests/suite_commands.py`, which splits a command at
shell separators, reads each segment's program before its arguments, and looks
through `uv run`, `uvx` and `python -m` wrappers; use it for any other contract
that asks whether a command runs the suite. One exemption is deliberate: the
focused Windows opener probe, `WINDOWS_INTEGRATION_COMMAND` in that module,
names `pytest -q tests/test_phrase_file_open_windows_integration.py` and is
recognized only when a segment's unwrapped words equal it exactly. It runs
platform-specific integration cases and does not re-run the coverage-owned
suite, so another path or an extra argument does not inherit the exemption.
Extending the probe means updating that constant in the same change.

Pull-request continuous integration (CI) generates coverage with the ratchet
(`with-ratchet: 'true'`) against the baseline that `coverage-main.yml` writes
on pushes to `main`, and publishes no coverage artefact
(`publish-artefact: 'false'`). Nothing a pull request runs invokes CodeScene,
runs `cs-coverage`, receives `CS_ACCESS_TOKEN`, or names the CodeScene host.

`coverage-main.yml` is the single publisher. It runs on pushes to `main` and on
manual dispatch, reports whether `CS_ACCESS_TOKEN` is set from a
`codescene-token` check step that binds nothing, passes the secret to the
upload action as `access-token` (never in any `env`, which the composite action
hands to its nested steps), guards the upload on exactly
`steps.codescene-token.outputs.available == 'true' && github.ref == 'refs/heads/main'`
so a dispatch from another branch cannot upload, uploads with `mode: upload`,
and declares a concurrency group keyed on the ref alone that never cancels:
GitHub keeps one pending run per group, so triggered runs (push and dispatch)
never overlap and the newest one's coverage lands last. A manual re-run of an
older run is an operator action that republishes that commit's coverage and
baseline until the next push supersedes it. The uploader pins the CodeScene CLI
through its own manifest, so no checksum input or `CODESCENE_CLI_SHA256`
variable is used.

Dependabot automerge merges are made with `GITHUB_TOKEN`, which fires no push
workflow, so they are a known exception: their coverage is published by the
next push to `main` or a manual dispatch. A dispatch that replaces a pending
push leaves the ratchet baseline one commit behind until the next push, because
only a push saves it. Both are tracked as issue 518 in leynos/shared-actions.

The reason is the call, not the artefact: the CLI talks to CodeScene's API,
whose answers have changed shape and failed every pull request at once, and a
fork cannot read the token anyway. The ratchet applies the same gate from this
repository's own baseline.

Both coverage lanes set up Python 3.14 with `actions/setup-python`, inside the
project's `requires-python` (`>=3.14`). generate-coverage chooses its
interpreter from its `python-version` input, then `UV_PYTHON`, then
`.python-version`, then the `python3` on `PATH`, which is the most recent
`setup-python` step before the call in its job; `uv sync` refuses an
interpreter outside `requires-python`. `tests/test_coverage_python_version.py`,
with its reader in `tests/coverage_python_sources.py`, requires every
generate-coverage call in the pull-request lane and the publisher to declare at
least one of those sources, every declared source to name the same version,
that version to be inside `requires-python`, and both lanes to measure on that
one version. A `setup-python` step guarded by `if:` or allowed to fail with
`continue-on-error` declares nothing. The ratchet baseline key already carries
the interpreter (`ratchet-baseline-<os>-py<major.minor>-`), so a lane on
another Python would miss its baseline rather than compare against the wrong
one; the contract turns that silent restart into a failure. It uses
`packaging`, a development dependency.

### Windows phrase-input probe

`ci.yml`'s `windows-phrase-inputs` job is the only hosted proof of the native
Windows opener, because the Linux suite exercises that adapter through native
API doubles. It runs on `windows-latest` with a ten-minute timeout and read-only
`contents` permission, checks out without persisting credentials, and sets up
Python 3.14 and uv. It then runs `uv sync --locked --group dev` and
`uv run --locked pytest -q tests/test_phrase_file_open_windows_integration.py`
against regular files, a nested file, a symbolic link, and a directory
junction. A failure of that job blocks the change.

The probe is deliberately narrow: it covers a platform case rather than running
the coverage-owned suite again, so it is outside
`tests/test_suite_runs_once.py` only through the exact-command exemption
described under coverage publication. Widening the command changes what that
contract exempts.

### Workflow contracts

`make test-workflow-contracts`, which `ci.yml` runs as its own step, holds the
CodeScene coverage shape over this repository's workflows and local actions by
running `cv005-contracts check`, the shared contract library in
`leynos/shared-actions`, from the full commit named by `CV005_CONTRACTS_REF` in
the Makefile; a fix to the rules is a pin bump. The library reads workflows
with a loader that refuses duplicate keys, follows the pull-request surface
through local `./` and `$/` calls and composite actions, and drives every
clause against breaching fixtures in its own suite, so this repository keeps no
copy of the CodeScene readers. The repository's parameters are in
`.github/cv005.toml`: `repository`, and the publisher's exact `[selection]`, so
a change made to the generators and the uploader together is still a reviewed
change. The selection scopes Python coverage to `./typos_config_builder` with
`python-source`, so the ratchet measures the package and not its tests;
deleting near-fully covered contract tests then cannot move the percentage.
`tests/workflow_reading.py` remains for the suite-runs-once contract.

### Release wheel contract

`tests/test_release_wheel_contract.py` holds `.github/workflows/release.yml` to
the handout that cannot publish a release without its wheel. The release job
downloads the artefact by name (`wheels-pure`), so a missing artefact fails the
download rather than leaving an empty directory; the upload searches all of
`dist` for `*.whl` rather than an assumed download layout; and the upload exits
1 when it finds no wheel, so an empty search fails the step. The contract
reports a download that names no artefact, a name the wheel job never builds, a
download that does not say where the wheel lands, an upload that searches
somewhere else, an upload that never runs, and a guard that cannot fail. It
also executes the step's own `run` script under `bash` with a recording `gh`
stub on `PATH`: an empty `dist` must exit non-zero without calling the
uploader, while a populated `dist` must upload each wheel once with
`--clobber`. A change to the handout must update the contract in the same
commit.

## Runner placement

`ci.yml`'s `lint-test` and `coverage-main.yml`'s `coverage-upload` run on
`ubicloud-standard-2`. `runs-on` selects it with the runner-selection
expression:

```yaml
runs-on: >-
  ${{ (github.event.pull_request.head.repo.fork
  || github.event.pull_request.user.login == 'dependabot[bot]'
  || vars.UBICLOUD_RUNNERS == 'off')
  && 'ubuntu-latest' || 'ubicloud-standard-2' }}
```

Setting the repository variable `UBICLOUD_RUNNERS` to `off` sends both lanes to
the hosted runner as well. Nothing changes while the variable is unset.

A pull request from a fork cannot obtain an Ubicloud runner, so it falls back to
`ubuntu-latest`. So does a pull request Dependabot opened: hosted minutes cost
nothing on a public repository, and Dependabot opens many pull requests. The
expression tests the pull request's author, not `github.actor`. For a new run,
a person pushing to a Dependabot branch changes `github.actor` and would flip
an actor-based check. On a re-run `github.actor` remains the original actor, and
`github.triggering_actor` names whoever clicked re-run, so the author is the
only stable test. A push and a dispatch have no pull request, so both values
are empty strings (falsy) and the expression selects Ubicloud; a Dependabot
pull request therefore builds cold on the hosted pool. A push to `main` runs
both lanes, so main writes the Ubicloud cache scope a pull request reads, on
the same class as the reader. Ubicloud's cache proxy is scoped by ref, so a
pull request's lane reads a warm main scope only when a main job on Ubicloud
writes it. A fork's pull request restores a hosted cache that main no longer
refreshes; fork pull requests are rare here, and a second hosted writer would
pay double on every main push.

An Ubicloud runner is a self-hosted just-in-time runner, so GitHub's six-hour
cap for hosted jobs does not bound it and a hung job would hold a billable
runner. Every job whose `runs-on` can select Ubicloud therefore states its own
`timeout-minutes`: twice a measured Ubicloud run. `lint-test` is at 15 minutes
(its first main run took 5.1 min, run 36708777716) and `coverage-upload` at 5
(48 s, run 36708777455).

`tests/test_runner_placement_contract.py` asserts an exact inventory of the
jobs that can land on Ubicloud with their ceilings, including a runner named
through the matrix. A change that adds, removes or re-times such a job fails it
until the inventory is updated in the same commit.

## Change discipline

New behaviour belongs here only when it is necessary to refresh the shared
dictionary cache, combine it with a local overlay, generate `typos.toml`, check
drift, run the pinned Typos binary, or enforce the shared phrase corrections.
Estate inventory, spelling discovery, and other documentation tooling remain
out of scope and belong in their respective repositories or consumer workflows.

Prefer small tests at stable input and output boundaries. Add regression
coverage for changed behaviour, but do not expand the test matrix speculatively
or reproduce broad consumer integration suites.

## Local quality gates

Use the Makefile targets documented in `AGENTS.md`. Gate changes with the
relevant formatting, lint, type, test, spelling, and audit targets before
commit. The package's own spelling configuration is generated in the same way
as a consumer's configuration; do not edit `typos.toml` by hand.

### Docstring coverage

`make lint-python` first runs `make interrogate`, which requires 100% docstring
coverage across `$(INTERROGATE_TARGETS)`: `$(PYTHON_TARGETS)` and `scripts`.
`scripts/uv_gate.py` is the vendored shared-actions helper; it is not edited
here, and it ships with complete docstrings. The target prints every definition
it scans and also fails on any `MISSED` row, because interrogate rounds its
percentage to one decimal and so can pass a lone gap in a sufficiently large
codebase. Interrogate 1.7.0 skips a path whose first component below a target
begins with `.tox`, `.venv`, `venv`, `.git` or `.hg`;
`tests/test_interrogate_gate.py` fails if a tracked Python file sits at such a
name, or in a directory of that name, directly under a target, and asserts the
rest of the wiring.

The tests that run the real gate over a generated package call the
`interrogate` installed in the interpreter that runs the tests (a development
dependency), through `python -m interrogate`. They do not rebuild the project
environment with `uv run`, which works offline only when the uv cache holds
every development tool, so they need no download on a runner that has none. The
interpreter running them must therefore have `interrogate` installed.

### Pylint tier

`make lint-python` runs a pinned Pylint release (`PYLINT_VERSION`) through
`uv tool run --managed-python --python $(PYLINT_PYTHON)`, isolated from the
project environment. `PYLINT_PYTHON` is CPython 3.14, the project baseline, not
PyPy: `builder.py`, `cache.py` and `remote.py` use PEP 758 unparenthesized
`except` lists, which no managed PyPy parses. `syntax-error` stays enabled, so
a module the interpreter cannot parse fails the lint instead of being skipped;
`disable = ["all"]` alone does not suppress it.
`tests/test_pylint_tier_contract.py` holds the pins and runs the configured
command against an unparsable and a clean module.

## Running uv through the helper

Every `uv` call in the Makefile goes through `scripts/uv_gate.py`, a copy of
the helper in
[shared-actions](https://github.com/leynos/shared-actions/tree/main/uv_gate).
It cleans the environment, uses the global uv cache, runs offline first, and
goes online at most once, only when uv proves a cache entry, a managed Python
or a Git source is missing. The copy is vendored byte for byte and is never
edited in place: the concordat `uv-gate-baseline` rule audits its digest, so
the repository's file-length and scripting-stack conventions do not apply to
it, and Ruff excludes it. `make prepare` installs the locked environment, and
every gate that runs the project depends on it. A caller's `UV=/path/to/uv` is
honoured by putting that uv's directory on `PATH`, so the executable must be
named `uv`. A Git-sourced tool that is not cached yet needs uv 0.11.28 or
newer; with an older uv, running the tool once with `uvx` warms the cache.
`uv.lock` changes only through a manual `uv lock`; the gates never change it.

## YAML lint

`make lint` runs `make yamllint` and `make actionlint` as prerequisites.
`make yamllint` runs `yamllint --strict` over every tracked `.yml` and `.yaml`
file, reading `.yamllint.yml`, which extends the estate base
`.yamllint-estate.yml` (a verbatim copy of the concordat canon; do not edit
it). The base ignores Helm chart templates (`**/charts/**/templates/`), so a
tracked file there is passed to yamllint but not checked, and a local `ignore`
in `.yamllint.yml` replaces that entry rather than adding to it. Run it from
the repository root, because yamllint resolves `extends` against the current
directory. `make actionlint` checks the GitHub Actions workflows, accepting the
runner labels in `.github/actionlint.yaml`, and runs ShellCheck over their Bash
and `sh` `run:` scripts when it is on `PATH` (it skips PowerShell steps).

Install the tools locally at the versions CI uses:
`uv tool install yamllint==1.38.0`, and the `actionlint` 1.7.12 and
`shellcheck` 0.11.0 release binaries (a package manager's builds can differ and
change what the lint reports). CI installs the same pinned versions with the
`install-yaml-lint` action of `leynos/shared-actions` before it runs
`make lint`. The `YAMLLINT` and `ACTIONLINT` variables name the commands when
they are not on `PATH`.

## Mutation testing

`.github/workflows/mutation-testing.yml` runs mutmut daily over what changed,
and over everything when started by hand, through the shared `shared-actions`
workflow. It is informational: a surviving mutant points at a test gap and
blocks nothing.
