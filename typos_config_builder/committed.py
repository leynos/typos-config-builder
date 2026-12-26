"""Check against the committed ``typos.toml`` when shared policy is out of reach.

The committed configuration is the last policy the repository reviewed, so it
stands in for the shared dictionary when a download fails and no cached copy
exists. This module only reads it: the tracked file is never rewritten from
anything but a real copy of the shared dictionary.
"""

from __future__ import annotations

import contextlib
import dataclasses as dc
import pathlib
import tempfile
import typing as typ

from typos_config_builder import policy, render

if typ.TYPE_CHECKING:
    import collections.abc as cabc


@dc.dataclass(frozen=True, slots=True)
class CommittedPolicy:
    """Describe the policy a committed configuration and overlay give.

    Attributes
    ----------
    dictionary
        Committed policy with the current overlay applied. Its phrase
        corrections come from the overlay alone, because a generated
        configuration does not carry the shared ones.
    includes_overlay
        Whether the committed configuration already reflects the overlay.
    """

    dictionary: policy.Dictionary
    includes_overlay: bool


def _without_overridden_words(
    base: policy.Dictionary, local: policy.Dictionary
) -> policy.Dictionary:
    """Drop committed words the overlay decides for itself.

    The committed file also holds the overlay it was generated with. An entry
    edited since then would otherwise read as a conflict with shared policy.
    """
    # Typos ignores case when it looks a word up, so two spellings of one word
    # are one entry to it and which decision won would vary between runs.
    overridden = {word.casefold() for word in render.word_mappings(local)}
    return dc.replace(
        base,
        accepted=tuple(
            word for word in base.accepted if word.casefold() not in overridden
        ),
        corrections=tuple(
            item for item in base.corrections if item[0].casefold() not in overridden
        ),
    )


def load(output: pathlib.Path, overlay: pathlib.Path) -> CommittedPolicy:
    """Combine a committed configuration with the current overlay.

    Parameters
    ----------
    output
        Committed ``typos.toml``. It is read and never written.
    overlay
        Sparse repository overlay, which may be absent.

    Returns
    -------
    CommittedPolicy
        Effective policy, and whether the committed file already holds it.

    Raises
    ------
    OSError
        If either document cannot be read.
    ValueError
        If either document is malformed or the overlay is unsafe.

    Examples
    --------
    >>> load(  # doctest: +SKIP
    ...     pathlib.Path("typos.toml"), pathlib.Path("typos.local.toml")
    ... ).includes_overlay
    True
    """
    try:
        base = policy.load_generated(output, render.generated_shape())
    except (TypeError, ValueError) as error:
        message = f"committed configuration {output} cannot be used: {error}"
        raise ValueError(message) from error
    if not overlay.exists():
        return CommittedPolicy(base, includes_overlay=True)
    local = policy.load(overlay, sparse=True)
    merged = policy.merge(_without_overridden_words(base, local), local)
    return CommittedPolicy(
        merged, includes_overlay=render.render(merged) == render.render(base)
    )


@contextlib.contextmanager
def configuration(
    fallback: CommittedPolicy | None,
) -> cabc.Generator[pathlib.Path | None]:
    """Provide a temporary configuration when the tracked one is incomplete.

    Parameters
    ----------
    fallback
        Fallback policy, or ``None`` when the configuration was generated.

    Yields
    ------
    pathlib.Path | None
        Temporary file holding the committed policy and overlay together, or
        ``None`` when the tracked ``typos.toml`` can be used as it stands.

    Examples
    --------
    >>> with configuration(None) as path:
    ...     path is None
    True
    """
    if fallback is None or fallback.includes_overlay:
        yield None
        return
    with tempfile.TemporaryDirectory(prefix="typos-config-builder-") as directory:
        path = pathlib.Path(directory) / "typos.toml"
        path.write_text(render.render(fallback.dictionary), encoding="utf-8")
        yield path
