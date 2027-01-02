"""Adapt Git enumeration and bounded reads to the phrase domain port.

This module is the only place that knows both the domain vocabulary in
:mod:`typos_config_builder.phrases` and the filesystem vocabulary in
:mod:`typos_config_builder.phrase_scan` and
:mod:`typos_config_builder.phrase_scan_results`. It enumerates the worktree's
tracked paths and reads the ones the domain selects, translates every
filesystem skip category into a domain
:class:`~typos_config_builder.phrases.SkipReason`, and re-raises a read failure
as :class:`~typos_config_builder.phrases.PhraseScanError` so the query never
imports the filesystem layer.
"""

from __future__ import annotations

import os
import typing as typ

from typos_config_builder import phrase_scan, phrases, phrases_files
from typos_config_builder.phrase_scan_results import (
    ReadOutcome,
    ScanEligibility,
    ScanFailure,
)

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    import pathlib

#: Filesystem skip categories that mean "no text for the phrase query".
_SKIP_REASONS: dict[ScanEligibility | ReadOutcome, phrases.SkipReason] = {
    ScanEligibility.SYMLINK: phrases.SkipReason.SYMLINK,
    ScanEligibility.OUTSIDE_WORKTREE: phrases.SkipReason.OUTSIDE_WORKTREE,
    ScanEligibility.NON_REGULAR: phrases.SkipReason.NON_REGULAR,
    ScanEligibility.OVERSIZED: phrases.SkipReason.OVERSIZED,
    ReadOutcome.NON_REGULAR: phrases.SkipReason.NON_REGULAR,
    ReadOutcome.OVERSIZED: phrases.SkipReason.OVERSIZED,
    ReadOutcome.BINARY: phrases.SkipReason.BINARY,
}

#: Filesystem failures that must fail the phrase scan closed.
_FAILURE_REASONS: dict[ScanFailure, phrases.ScanFailureReason] = {
    ScanFailure.METADATA: phrases.ScanFailureReason.METADATA,
    ScanFailure.READ: phrases.ScanFailureReason.READ,
    ScanFailure.DIRECTORY_REPLACEMENT: phrases.ScanFailureReason.DIRECTORY_REPLACEMENT,
}


def _skip_reason(
    outcome: ScanEligibility | ReadOutcome | None,
) -> phrases.SkipReason:
    """Translate a filesystem skip category into its domain reason.

    Parameters
    ----------
    outcome
        Read-boundary category that produced no text.

    Returns
    -------
    phrases.SkipReason
        Domain reason the input contributed no text.

    Raises
    ------
    ValueError
        If the category has no domain reason, including ``None``.
    """
    if outcome is None:
        message = "phrase scan produced neither text nor a skip outcome"
        raise ValueError(message)
    try:
        return _SKIP_REASONS[outcome]
    except KeyError:
        message = f"unmapped phrase-scan skip outcome: {outcome!r}"
        raise ValueError(message) from None


def _failure_reason(outcome: ScanFailure) -> phrases.ScanFailureReason:
    """Translate a filesystem failure into its domain reason.

    Parameters
    ----------
    outcome
        Read-boundary failure that aborted the scan.

    Returns
    -------
    phrases.ScanFailureReason
        Domain reason the scan failed closed.

    Raises
    ------
    ValueError
        If the failure category has no domain reason.
    """
    try:
        return _FAILURE_REASONS[outcome]
    except KeyError:
        message = f"unmapped phrase-scan failure outcome: {outcome!r}"
        raise ValueError(message) from None


def _should_select_tracked_path(candidate: pathlib.Path, root: pathlib.Path) -> bool:
    """Return whether a tracked candidate belongs in worktree selection."""
    try:
        if not phrases_files.is_inside_worktree(candidate, root):
            # Keep symlinks and outside-worktree targets so read() reports
            # their domain skip reason instead of treating them as deletions.
            return True
        os.lstat(candidate)
    except FileNotFoundError, NotADirectoryError:
        return False
    except OSError, RuntimeError:
        # Retain symlink-loop and non-absence failures so policy exclusions
        # still run before read(), and selected unreadable paths fail closed.
        return True
    return True


def _select_present(
    repository: pathlib.Path, relatives: cabc.Sequence[pathlib.Path]
) -> tuple[pathlib.Path, ...]:
    """Keep tracked paths that still exist in the worktree during selection.

    An unstaged deletion leaves a path in Git's index after the file has been
    removed from disk. Dropping absent entries inside the worktree prevents
    the phrase scan from failing closed on work the author is mid-way through
    removing. Symlinks, paths resolving outside the worktree, symlink-loop
    resolution errors, and non-absence ``OSError`` failures stay in selection
    so policy exclusions run first and :meth:`RepositoryTextSource.read` still
    emits domain skip outcomes or fails closed.

    Parameters
    ----------
    repository
        Git worktree the paths are relative to.
    relatives
        Repository-relative tracked paths, in the order to preserve.

    Returns
    -------
    tuple[pathlib.Path, ...]
        Tracked paths selected for policy filtering and reading, order
        preserved.

    Examples
    --------
    >>> _select_present(
    ...     pathlib.Path("."),
    ...     (pathlib.Path("README.md"), pathlib.Path("deleted.md")),
    ... )  # doctest: +SKIP
    (PosixPath('README.md'),)
    """
    root = repository.resolve()
    return tuple(
        relative
        for relative in relatives
        if _should_select_tracked_path(root / relative, root)
    )


class RepositoryTextSource:
    """Adapt a Git worktree to the phrase query's tracked-text port.

    Attributes
    ----------
    repository
        Worktree whose tracked paths are enumerated.
    root
        Resolved worktree every read must stay inside.
    """

    def __init__(self, repository: pathlib.Path) -> None:
        """Store the worktree whose tracked inputs are yielded."""
        self.repository = repository
        self.root = repository.resolve()

    def tracked_paths(self) -> cabc.Iterator[pathlib.Path]:
        """Yield every tracked path that is still present in the worktree.

        Enumeration reads the index, which keeps naming a file after an
        unstaged deletion has removed it from disk. Such a path is dropped
        eagerly here so selection finishes before any file is read; a file that
        disappears after selection still fails closed in :meth:`read`.

        Returns
        -------
        collections.abc.Iterator[pathlib.Path]
            Repository-relative paths that exist in Git's deterministic order.

        Raises
        ------
        FileNotFoundError
            If ``git`` is not available on the executable search path.
        subprocess.CalledProcessError
            If ``git`` cannot enumerate the repository's tracked files.
        """
        return iter(
            _select_present(
                self.repository, phrases_files.tracked_files(self.repository)
            )
        )

    def read(self, relative: pathlib.Path) -> phrases.TrackedInput:
        """Read one tracked path and report it as a domain record.

        Parameters
        ----------
        relative
            Repository-relative path selected by the query's policy.

        Returns
        -------
        phrases.TrackedInput
            Decoded text, or the domain reason the path contributed none.

        Raises
        ------
        phrases.PhraseScanError
            If the path cannot be read. The original filesystem error remains
            the cause.
        """
        return _tracked_input(self.root, relative)


def _tracked_input(root: pathlib.Path, relative: pathlib.Path) -> phrases.TrackedInput:
    """Read one tracked path and report it as a domain record."""
    try:
        scan = phrase_scan.read_scannable_text(root / relative, relative, root)
    except phrases_files.TrackedFileError as error:
        # Keep the underlying OSError as the direct cause when the filesystem
        # layer wrapped one, so a caller still sees why the read failed rather
        # than only the translated category.
        cause = error if error.__cause__ is None else error.__cause__
        raise phrases.PhraseScanError(
            relative, _failure_reason(error.outcome)
        ) from cause
    if scan.text is not None:
        return phrases.TrackedText(relative, scan.text)
    return phrases.SkippedInput(relative, _skip_reason(scan.outcome))
