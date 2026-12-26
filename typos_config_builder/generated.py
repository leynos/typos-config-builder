"""Check that a configuration holds only what generation writes.

Rendering a recovered policy again would drop or replace anything else, so
accepting it would hide a broken or hand-edited file.
"""

from __future__ import annotations

import typing as typ

if typ.TYPE_CHECKING:
    import collections.abc as cabc

#: Fixed values every generated configuration carries.
LOCALE = "en-gb"
MARKDOWN_GLOBS = ("*.md",)


def require_value(table: cabc.Mapping[str, object], key: str, expected: object) -> None:
    """Reject a fixed setting that generation could not have written.

    Parameters
    ----------
    table
        Table that may hold the setting.
    key
        Name of the setting.
    expected
        The only value generation writes.

    Raises
    ------
    ValueError
        If the setting is present with another value.

    Examples
    --------
    >>> require_value({"locale": "en-gb"}, "locale", "en-gb")
    """
    if table.get(key, expected) != expected:
        message = f"{key!r} must be {expected!r}, found {table[key]!r}"
        raise ValueError(message)


def require_keys(
    table: cabc.Mapping[str, object],
    shape: cabc.Mapping[str, object],
    *,
    parent: str = "",
) -> None:
    """Reject any key, at any level, that generation never writes.

    Parameters
    ----------
    table
        Parsed configuration, or one of its tables.
    shape
        The same table as the renderer writes it. An empty table has no fixed
        keys, so it admits any.
    parent
        Dotted prefix of ``table``, used in the error.

    Raises
    ------
    ValueError
        If the configuration holds a key the shape does not.

    Examples
    --------
    >>> require_keys({"files": {}}, {"files": {"extend-exclude": []}})
    """
    if not shape:
        return
    for key, value in table.items():
        if key not in shape:
            message = f"{parent + key!r} is not a setting generation writes"
            raise ValueError(message)
        expected = shape[key]
        # A value of the wrong type is reported when the field is read.
        if isinstance(value, dict) and isinstance(expected, dict):
            require_keys(
                typ.cast("cabc.Mapping[str, object]", value),
                typ.cast("cabc.Mapping[str, object]", expected),
                parent=f"{parent}{key}.",
            )
