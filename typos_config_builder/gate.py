"""Run the complete spelling gate in one command.

The gate performs three ordered stages against a consumer repository:
generate ``typos.toml`` from the live shared dictionary, run the pinned Typos
binary over the selected tracked files, and enforce the shared phrase
corrections that Typos cannot express.

The stages never short-circuit one another. Typos findings do not suppress the
phrase check, because a contributor fixing one class of finding should see the
other in the same run. The gate reports the worst exit code of every stage.
"""

from __future__ import annotations

import os
import pathlib

# The gate runs the pinned Typos console script by design. The executable is
# resolved from the installed environment and its arguments are tracked paths.
import subprocess  # ruff: ignore[suspicious-subprocess-import]
import sys
import typing as typ

from typos_config_builder import (
    builder,
    committed,
    fallback_reporting,
    phrase_scan_reporting,
    phrases,
    phrases_files,
)
from typos_config_builder.gate_types import (
    FINDINGS_EXIT,
    GateOptions,
    GateResult,
    Scope,
    TyposInvocation,
)

if typ.TYPE_CHECKING:
    import collections.abc as cabc

# The option and result types are re-exported so callers keep one import site.
__all__ = [
    "COMMAND_BUDGET_BYTES",
    "FINDINGS_EXIT",
    "GateOptions",
    "GateResult",
    "Scope",
    "TyposFailedError",
    "TyposInvocation",
    "TyposRunner",
    "TyposUnavailableError",
    "gate",
    "run_typos",
    "select_files",
    "typos_executable",
]

#: Upper bound on the bytes one Typos command line may occupy. Paths vary
#: enormously in length, so a byte budget bounds the command where a path count
#: cannot. The figure sits well inside the smallest limit the supported
#: platforms impose, leaving room for the environment the process inherits.
COMMAND_BUDGET_BYTES = 30000

_MARKDOWN_SUFFIX = ".md"


class TyposRunner(typ.Protocol):
    """Start a command and report its completion.

    The protocol names the subset of :func:`subprocess.run` the gate uses, so
    a test can record invocations without starting a process.
    """

    def __call__(
        self,
        args: cabc.Sequence[str],
        /,
        *,
        cwd: pathlib.Path,
        check: bool,
        stdin: int,
    ) -> subprocess.CompletedProcess[bytes]:
        """Run one command and return its completion."""


class TyposUnavailableError(RuntimeError):
    """Report that the pinned Typos console script could not be located."""


# Derived from OSError so the command line's expected-failure handling already
# reports it as one concise line rather than a traceback.
class TyposFailedError(OSError):
    """Report that a Typos invocation did not run to completion."""


def select_files(
    tracked: cabc.Sequence[pathlib.Path], scope: Scope
) -> tuple[pathlib.Path, ...]:
    """Select the tracked paths a scope submits to Typos.

    Parameters
    ----------
    tracked
        Repository-relative tracked paths in the order Git reported them.
    scope
        ``markdown`` for tracked Markdown only, ``all`` for every path.

    Returns
    -------
    tuple[pathlib.Path, ...]
        Selected paths in the order they were given.

    Examples
    --------
    >>> select_files((pathlib.Path("a.md"), pathlib.Path("b.txt")), "markdown")
    (PosixPath('a.md'),)
    """
    if scope == "all":
        return tuple(tracked)
    return tuple(path for path in tracked if path.suffix.lower() == _MARKDOWN_SUFFIX)


def typos_executable() -> pathlib.Path:
    """Locate the pinned Typos console script for the running environment.

    Only the script installed beside the running interpreter is accepted, so
    the version pinned by this package is used and an unrelated Typos on the
    executable search path can never stand in for it.

    Returns
    -------
    pathlib.Path
        Path to the Typos console script.

    Raises
    ------
    TyposUnavailableError
        If no Typos console script can be found.

    Examples
    --------
    >>> typos_executable().name.startswith("typos")
    True
    """
    name = "typos.exe" if os.name == "nt" else "typos"
    beside_interpreter = pathlib.Path(sys.executable).parent / name
    if beside_interpreter.is_file():
        return beside_interpreter
    # A Typos found on PATH is some other installation at some other version,
    # and this gate's whole purpose is a reproducible pinned check, so an
    # unpinned binary is worse than no binary at all.
    message = (
        "the pinned typos binary was not found beside "
        f"{sys.executable}; reinstall typos-config-builder"
    )
    raise TyposUnavailableError(message)


def _command_bytes(arguments: cabc.Sequence[str]) -> int:
    """Return the bytes an argument list occupies, including its separators."""
    return sum(len(argument.encode()) + 1 for argument in arguments)


def _chunks(
    files: cabc.Sequence[pathlib.Path], fixed_bytes: int
) -> cabc.Iterator[tuple[pathlib.Path, ...]]:
    """Group paths into command lines that stay within the byte budget.

    A path too long to share any command line is submitted on its own rather
    than dropped, because an unchecked tracked file is a silent gap in the
    gate.
    """
    chunk: list[pathlib.Path] = []
    used = fixed_bytes
    for path in files:
        cost = len(str(path).encode()) + 1
        if chunk and used + cost > COMMAND_BUDGET_BYTES:
            yield tuple(chunk)
            chunk = []
            used = fixed_bytes
        chunk.append(path)
        used += cost
    if chunk:
        yield tuple(chunk)


def run_typos(
    repository: pathlib.Path,
    files: cabc.Sequence[pathlib.Path],
    invocation: TyposInvocation,
    *,
    runner: TyposRunner = subprocess.run,
) -> int:
    """Run the pinned Typos binary over the selected tracked files.

    Parameters
    ----------
    repository
        Repository used as the working directory, so the relative
        ``--config`` path and the relative file paths both resolve.
    files
        Repository-relative paths to check. An empty selection is a success
        without starting a process.
    invocation
        Configuration to use and whether to check hidden paths.
    runner
        Seam standing in for :func:`subprocess.run`.

    Returns
    -------
    int
        Worst exit code across the invocations. Typos reports two when it
        finds something to correct.

    Raises
    ------
    TyposFailedError
        If a Typos invocation is killed by a signal.
    TyposUnavailableError
        If the pinned Typos console script cannot be found.

    Examples
    --------
    >>> run_typos(pathlib.Path("."), (), TyposInvocation())
    0
    """
    if not files:
        return 0
    config = invocation.config or builder.OUTPUT_NAME
    command = [str(typos_executable()), "--config", str(config), "--force-exclude"]
    if invocation.config is not None:
        # Typos would otherwise layer the repository's own typos.toml beneath
        # the replacement and restore the patterns its overlay withdraws.
        command.append("--isolated")
    if invocation.hidden:
        command.append("--hidden")
    # Everything after the separator is a path, so a tracked file whose name
    # begins with a dash is checked rather than read as an option.
    command.append("--")
    worst = 0
    for chunk in _chunks(files, _command_bytes(command)):
        completed = runner(
            [*command, *(str(path) for path in chunk)],
            cwd=repository,
            # Findings are an expected outcome, not an error to raise on.
            check=False,
            # Typos reads no standard input, but a command double standing in
            # for it might; an inherited terminal would wedge the gate.
            stdin=subprocess.DEVNULL,
        )
        # A negative code means a signal killed Typos before it could report.
        # Aggregating it with max() would let a killed run look clean, so the
        # whole stage fails instead.
        if completed.returncode < 0:
            message = (
                f"typos was killed by signal {-completed.returncode} while "
                f"checking {len(chunk)} tracked files"
            )
            raise TyposFailedError(message)
        worst = max(worst, completed.returncode)
    return worst


def _phrase_policy(
    repository: pathlib.Path, build_result: builder.BuildResult
) -> phrases.PhrasePolicy:
    """Take phrase policy from the cache, or from the fallback without one."""
    if build_result.fallback is None:
        return phrases.load_policy(repository)
    return phrases.policy_from(build_result.fallback.dictionary)


def gate(
    repository: pathlib.Path,
    options: GateOptions | None = None,
    *,
    runner: TyposRunner = subprocess.run,
) -> GateResult:
    """Generate configuration, run Typos, and enforce phrase corrections.

    The builder always runs in write mode. With a live shared dictionary a
    tracked ``typos.toml`` drifts whenever estate policy changes, so failing
    on that drift would fail every consumer on every dictionary edit. When the
    dictionary cannot be downloaded and is not cached, the gate checks against
    the committed ``typos.toml`` instead and leaves it unchanged.

    Only tracked paths naming files inside the worktree are submitted to
    Typos, so no symlink can take the check outside the repository.

    Parameters
    ----------
    repository
        Git worktree to gate.
    options
        Authority, cache policy, and scope. Defaults select the live shared
        dictionary and tracked Markdown.
    runner
        Seam standing in for :func:`subprocess.run`.

    Returns
    -------
    GateResult
        Outcome of every stage, including the worst exit code.

    Raises
    ------
    FileNotFoundError
        If ``git`` is absent, or offline mode has no valid cache.
    phrases.PhraseScanError
        If a tracked file cannot be read.
    TyposFailedError
        If a Typos invocation is killed by a signal.
    TyposUnavailableError
        If the pinned Typos console script cannot be found.
    subprocess.CalledProcessError
        If ``git`` cannot enumerate the repository's tracked files.
    ValueError
        If the authority or overlay is invalid or conflicts with policy.

    Examples
    --------
    >>> gate(pathlib.Path("."), GateOptions(offline=True)).is_clean  # doctest: +SKIP
    True
    """
    selected = GateOptions() if options is None else options
    build_result = builder.build(
        repository, selected.source, offline=selected.offline, check=False
    )
    fallback_reporting.publish(build_result)
    tracked = phrases_files.tracked_files(repository)
    # Typos follows a path given on its command line even when that path is a
    # symlink, so the worktree filter is applied before the paths are handed
    # over rather than only inside the phrase stage.
    submitted = phrases_files.select_scannable(
        repository, select_files(tracked, selected.scope)
    )
    with committed.configuration(build_result.fallback) as config:
        typos_exit = run_typos(
            repository,
            submitted,
            TyposInvocation(hidden=selected.scope == "all", config=config),
            runner=runner,
        )
    # The phrase stage runs regardless of the Typos outcome, so one run
    # reports every class of finding.
    scan = phrase_scan_reporting.find_and_publish(
        repository, _phrase_policy(repository, build_result)
    )
    return GateResult(build_result, typos_exit, scan.findings)
