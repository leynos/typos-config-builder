"""Coordinate the focused cache, overlay, rendering, and drift workflow."""

from __future__ import annotations

import dataclasses as dc
import pathlib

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
class MissingDictionary:
    """Explain why a build had no copy of the shared dictionary.

    Attributes
    ----------
    source
        Authority that was not downloaded.
    offline
        Whether the caller forbade the download, so none was attempted.
    error
        Failure that ended the download, when one was reported.
    """

    source: str
    offline: bool
    error: Exception | None = None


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
    missing
        Why the shared dictionary was unavailable, when a fallback was used.
    """

    refresh_status: str
    output: pathlib.Path
    is_current: bool
    fallback: committed.CommittedPolicy | None = None
    missing: MissingDictionary | None = None


class ConfigBuilderError(Exception):
    """Base class for expected config-builder failures.

    Attributes
    ----------
    missing
        Why the shared dictionary was unavailable, when the failure happened
        in a fallback.
    """

    missing: MissingDictionary | None = None


class CommittedConfigError(ConfigBuilderError):
    """Report that the committed configuration cannot be used as a fallback."""

    def __init__(self, error: Exception, missing: MissingDictionary) -> None:
        """Record the failure and the outage that made the fallback necessary.

        Parameters
        ----------
        error
            Failure reported while reading the configuration or its overlay.
        missing
            Why the shared dictionary was unavailable.
        """
        self.missing = missing
        super().__init__(str(error))


class ConfigDriftError(ConfigBuilderError):
    """Report that generated configuration is missing or stale.

    Attributes
    ----------
    output
        Path to the missing or stale generated configuration.
    """

    def __init__(
        self, output: pathlib.Path, missing: MissingDictionary | None = None
    ) -> None:
        """Record the generated configuration that requires regeneration.

        Parameters
        ----------
        output
            Path to the missing or stale generated configuration.
        missing
            Why the shared dictionary was unavailable, in a fallback.
        """
        self.output = output
        self.missing = missing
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


def _use_committed(
    output: pathlib.Path, *, check: bool, missing: MissingDictionary
) -> BuildResult:
    """Fall back to the committed configuration without changing it."""
    try:
        selected = committed.load(output, output.with_name(OVERLAY_NAME))
    except (OSError, TypeError, ValueError) as error:
        raise CommittedConfigError(error, missing) from error
    if check and not selected.includes_overlay:
        raise ConfigDriftError(output, missing)
    return BuildResult(
        "committed", output, selected.includes_overlay, selected, missing
    )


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
    a repository without one is generated from the bundled snapshot. The
    result of either fallback says why in ``missing``; the command modules
    publish it through :mod:`typos_config_builder.fallback_reporting`.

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
    CommittedConfigError
        If the committed configuration or its overlay is unusable when the
        build has to fall back on it.
    ConfigDriftError
        If check mode finds a missing or stale generated configuration.
    cache.CacheMissingError
        If offline mode is given an explicit source with no valid cache.
    FileNotFoundError
        If a local source is absent.
    ValueError
        If the authority or overlay is invalid or conflicts with policy.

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
        return _use_committed(
            output,
            check=check,
            missing=MissingDictionary(DEFAULT_SOURCE, offline, error),
        )
    was_bootstrapped = refresh_result.status == "bootstrap"
    missing = MissingDictionary(DEFAULT_SOURCE, offline) if was_bootstrapped else None
    rendered = render.render(_dictionary(repository))
    is_current = _output_is_current(output, rendered)
    if check and not is_current:
        raise ConfigDriftError(output, missing)
    if not is_current:
        cache.atomic_write(output, rendered.encode())
        is_current = True
    return BuildResult(refresh_result.status, output, is_current, missing=missing)
