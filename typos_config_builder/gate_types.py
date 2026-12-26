"""Define the values the spelling gate accepts and returns.

The types sit apart from :mod:`typos_config_builder.gate` so that module holds
only the stages it runs. ``gate`` re-exports them, so callers import them from
there.
"""

from __future__ import annotations

import dataclasses as dc
import typing as typ

if typ.TYPE_CHECKING:
    import pathlib

    from typos_config_builder import builder, phrases

#: Scopes a consumer may submit to Typos.
Scope = typ.Literal["markdown", "all"]

#: Exit code Typos and this gate use to report findings.
FINDINGS_EXIT = 2


@dc.dataclass(frozen=True, slots=True)
class GateOptions:
    """Select the authority, cache policy, and scope for one gate run.

    Grouping the three settings keeps :func:`gate` within the repository's
    argument-count limit and gives callers one value to pass on.

    Attributes
    ----------
    source
        Local path or HTTPS authority. The live shared dictionary is used by
        default.
    offline
        Require an already-valid local cache when true.
    scope
        ``markdown`` submits tracked Markdown only; ``all`` submits every
        tracked path and searches hidden files.
    """

    source: str | None = None
    offline: bool = False
    scope: Scope = "markdown"


@dc.dataclass(frozen=True, slots=True)
class GateResult:
    """Describe the outcome of every gate stage.

    Attributes
    ----------
    build
        Cache status and generated-configuration state.
    typos_exit
        Worst exit code reported by the Typos stage.
    phrase_findings
        Prohibited phrases found in tracked text.
    """

    build: builder.BuildResult
    typos_exit: int
    phrase_findings: tuple[phrases.PhraseFinding, ...]

    @property
    def status(self) -> int:
        """Worst exit code observed across the gate's stages.

        Returns
        -------
        int
            Zero when every stage passed, otherwise the worst stage's code.

        Examples
        --------
        >>> result = GateResult(
        ...     builder.BuildResult("current", pathlib.Path("typos.toml"), True),
        ...     0,
        ...     (),
        ... )
        >>> result.status
        0
        """
        return max(self.typos_exit, FINDINGS_EXIT if self.phrase_findings else 0)

    @property
    def is_clean(self) -> bool:
        """Whether every gate stage passed.

        Returns
        -------
        bool
            True when no stage reported a finding or a failure.

        Examples
        --------
        >>> result = GateResult(
        ...     builder.BuildResult("current", pathlib.Path("typos.toml"), True),
        ...     2,
        ...     (),
        ... )
        >>> result.is_clean
        False
        """
        return self.status == 0


@dc.dataclass(frozen=True, slots=True)
class TyposInvocation:
    """Select how Typos is configured for one run.

    Attributes
    ----------
    hidden
        Check files and directories Typos would otherwise skip as hidden.
    config
        Configuration used in place of the repository's ``typos.toml``, or
        ``None`` to use that file.
    """

    hidden: bool = False
    config: pathlib.Path | None = None
