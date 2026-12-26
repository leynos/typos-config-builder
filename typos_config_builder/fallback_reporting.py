"""Publish why a run had to do without the shared dictionary.

The builder returns that as typed data and prints nothing. Only the command
modules import this one, so a library caller of :func:`builder.build` inherits
no output.
"""

from __future__ import annotations

import sys
import typing as typ

from typos_config_builder import builder


def _reason(missing: builder.MissingDictionary) -> str:
    """Describe the absent dictionary, naming the failed download."""
    if missing.offline:
        reason = f"offline mode forbids downloading {missing.source}"
    else:
        # The cause names the transport failure; its wrapper repeats the URL.
        error = missing.error
        detail = "" if error is None else f" ({error.__cause__ or error})"
        reason = f"the shared dictionary download failed: {missing.source}{detail}"
    return f"{reason}, and there is no cached copy"


def _warn(message: str, stream: typ.TextIO | None) -> None:
    """Write one warning, flushed so that it precedes any Typos finding."""
    print(f"warning: {message}", file=stream or sys.stderr, flush=True)


def publish_failure(
    error: builder.ConfigBuilderError, *, stream: typ.TextIO | None = None
) -> None:
    """Warn that a build failed while the shared dictionary was unavailable.

    Parameters
    ----------
    error
        Failure raised by the builder. One unrelated to a fallback publishes
        nothing.
    stream
        Destination for the warning. Standard error by default.

    Examples
    --------
    >>> publish_failure(builder.ConfigBuilderError())
    """
    if error.missing is not None:
        _warn(_reason(error.missing), stream)


def publish(result: builder.BuildResult, *, stream: typ.TextIO | None = None) -> None:
    """Warn which policy a build used in place of the shared dictionary.

    Parameters
    ----------
    result
        Completed build. An ordinary one publishes nothing.
    stream
        Destination for the warnings. Standard error by default.

    Examples
    --------
    >>> import pathlib
    >>> publish(builder.BuildResult("current", pathlib.Path("typos.toml"), True))
    """
    if result.missing is None:
        return
    reason = _reason(result.missing)
    if result.fallback is None:
        _warn(
            f"{reason} or {builder.OUTPUT_NAME}; using the dictionary bundled "
            "with this release, which may be out of date",
            stream,
        )
        return
    _warn(
        f"{reason}; using the committed {builder.OUTPUT_NAME} unchanged. "
        "Shared phrase corrections are not checked in this run.",
        stream,
    )
    if not result.fallback.includes_overlay:
        _warn(
            f"{builder.OUTPUT_NAME} does not reflect {builder.OVERLAY_NAME}; "
            "regenerate it once the shared dictionary can be downloaded",
            stream,
        )
