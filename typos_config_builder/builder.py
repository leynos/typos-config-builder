"""Coordinate the focused cache, overlay, rendering, and drift workflow."""

from __future__ import annotations

import dataclasses as dc
import pathlib
import sys

from typos_config_builder import cache, committed, policy, render

DEFAULT_SOURCE = (
    "https://raw.githubusercontent.com/leynos/agent-helper-scripts/"
    "refs/heads/main/data/typos-oxendict-base.toml"
)
CACHE_NAME = ".typos-oxendict-base.toml"
METADATA_NAME = ".typos-oxendict-base.json"
OVERLAY_NAME = "typos.local.toml"
OUTPUT_NAME = "typos.toml"


@dc.dataclass(frozen=True, slots=True)
class BuildResult:
    """Describe cache freshness and generated-config drift.

    Attributes
    ----------
    refresh_status
        Cache-refresh outcome reported by the selected authority.
    output
        Path to the generated configuration.
    is_current
        Whether the generated configuration matches the merged policy.
    fallback
        Policy taken from the committed configuration because the shared
        dictionary was out of reach, or ``None`` after an ordinary build.
    """

    refresh_status: str
    output: pathlib.Path
    is_current: bool
    fallback: committed.CommittedPolicy | None = None


class ConfigBuilderError(Exception):
    """Base class for expected config-builder failures."""


class ConfigDriftError(ConfigBuilderError):
    """Report that generated configuration is missing or stale.

    Attributes
    ----------
    output
        Path to the missing or stale generated configuration.
    """

    def __init__(self, output: pathlib.Path) -> None:
        """Record the generated configuration that requires regeneration.

        Parameters
        ----------
        output
            Path to the missing or stale generated configuration.
        """
        self.output = output
        super().__init__(f"generated configuration is stale: {output}")


def bundled_authority() -> pathlib.Path:
    """Return the packaged snapshot used to bootstrap an empty cache.

    The snapshot is a fallback for a first run only. It seeds the cache when
    the live authority cannot be reached and the repository has neither a
    valid cache nor a ``typos.toml``, so there is still policy to render.

    Returns
    -------
    pathlib.Path
        Path to the shared dictionary shipped inside the installed package.

    Examples
    --------
    >>> bundled_authority().name
    'typos-oxendict-base.toml'
    """
    return pathlib.Path(__file__).with_name("data") / "typos-oxendict-base.toml"


def _dictionary(repository: pathlib.Path) -> policy.Dictionary:
    """Load the refreshed cache and merge an optional sparse overlay."""
    dictionary = policy.load(repository / CACHE_NAME)
    overlay = repository / OVERLAY_NAME
    if overlay.exists():
        dictionary = policy.merge(dictionary, policy.load(overlay, sparse=True))
    return dictionary


def _output_is_current(output: pathlib.Path, rendered: str) -> bool:
    """Return whether existing generated output is valid UTF-8 and current."""
    try:
        return output.read_text(encoding="utf-8") == rendered
    except FileNotFoundError, UnicodeDecodeError:
        return False


def _warn(message: str) -> None:
    """Print one warning on standard error, ahead of any later output."""
    print(f"warning: {message}", file=sys.stderr, flush=True)


def _missing_dictionary(error: Exception | None = None, *, offline: bool) -> str:
    """Explain why this run has no copy of the shared dictionary."""
    if offline:
        reason = f"offline mode forbids downloading {DEFAULT_SOURCE}"
    else:
        # The cause names the transport failure; the wrapper repeats the URL.
        detail = "" if error is None else f" ({error.__cause__ or error})"
        reason = f"the shared dictionary download failed: {DEFAULT_SOURCE}{detail}"
    return f"{reason}, and there is no cached copy"


def _use_committed(output: pathlib.Path, *, check: bool, missing: str) -> BuildResult:
    """Fall back to the committed configuration without changing it."""
    _warn(
        f"{missing}; using the committed {OUTPUT_NAME} unchanged. "
        "Shared phrase corrections are not checked in this run."
    )
    selected = committed.load(output, output.with_name(OVERLAY_NAME))
    if not selected.includes_overlay:
        if check:
            raise ConfigDriftError(output)
        _warn(
            f"{OUTPUT_NAME} does not reflect {OVERLAY_NAME}; regenerate it once "
            "the shared dictionary can be downloaded"
        )
    return BuildResult("committed", output, selected.includes_overlay, selected)


def build(
    repository: pathlib.Path,
    source: str | pathlib.Path | None = None,
    *,
    offline: bool = False,
    check: bool = False,
) -> BuildResult:
    """Refresh policy and atomically generate or drift-check ``typos.toml``.

    When the default source cannot be refreshed and no cached copy exists, an
    existing ``typos.toml`` is used as it stands and is never rewritten. Only
    a repository without one is generated from the bundled snapshot. Both
    fallbacks print a warning on standard error.

    Parameters
    ----------
    repository
        Consumer repository containing the overlay and generated configuration.
    source
        Local path or HTTPS authority. The live shared dictionary at
        ``DEFAULT_SOURCE`` is used by default.
    offline
        Forbid refresh from the authority. With the default source and no
        valid cache, the fallbacks above apply; with an explicit source, a
        valid cache is required.
    check
        Report drift without replacing the generated configuration when true.

    Returns
    -------
    BuildResult
        Cache status, output path, and generated-config state.

    Raises
    ------
    cache.InsecureSourceError
        If an explicit source, or a redirect it serves, is not HTTPS.
    cache.NetworkUnavailableError
        If an explicit HTTPS source cannot be reached and no valid cache can
        serve in its place.
    ConfigDriftError
        If check mode finds a missing or stale generated configuration.
    cache.CacheMissingError
        If offline mode is given an explicit source with no valid cache.
    FileNotFoundError
        If a local source is absent.
    ValueError
        If the authority, the overlay, or a committed configuration used as
        the fallback is invalid or conflicts with policy.

    Examples
    --------
    >>> result = build(pathlib.Path("."), offline=True)
    >>> result.output.name
    'typos.toml'
    """
    selected_source = DEFAULT_SOURCE if source is None else source
    output = repository / OUTPUT_NAME
    has_committed = source is None and output.is_file()
    # The snapshot may be older than the configuration a repository already
    # has, so it is offered only when there is nothing better to fall back on.
    needs_bootstrap = source is None and not has_committed
    try:
        refresh_result = cache.refresh(
            selected_source,
            repository / CACHE_NAME,
            policy.validate_bytes,
            cache.RefreshOptions(
                metadata=repository / METADATA_NAME,
                offline=offline,
                bootstrap=bundled_authority() if needs_bootstrap else None,
            ),
        )
    except (cache.CacheMissingError, cache.NetworkUnavailableError) as error:
        if not has_committed:
            raise
        missing = _missing_dictionary(error, offline=offline)
        return _use_committed(output, check=check, missing=missing)
    if refresh_result.status == "bootstrap":
        _warn(
            f"{_missing_dictionary(offline=offline)} or {OUTPUT_NAME}; using the "
            "dictionary bundled with this release, which may be out of date"
        )
    rendered = render.render(_dictionary(repository))
    is_current = _output_is_current(output, rendered)
    if check and not is_current:
        raise ConfigDriftError(output)
    if not is_current:
        cache.atomic_write(output, rendered.encode())
        is_current = True
    return BuildResult(refresh_result.status, output, is_current)
