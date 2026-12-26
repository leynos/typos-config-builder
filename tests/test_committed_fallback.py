"""Contracts for checking against a committed ``typos.toml`` without a dictionary.

Every download failure is injected at the HTTPS opener, so no case depends on
the network. The spelling outcomes run the pinned Typos binary, because the
defect these contracts guard against was a false finding from Typos itself.
"""

from __future__ import annotations

import contextlib
import http.client
import typing as typ
import urllib.error
from unittest import mock

import pytest
from conftest import CORRECTION, PROHIBITED, authority_text, build_repository
from hypothesis import given
from hypothesis import strategies as st

from typos_config_builder import builder, cache, cli, committed, policy, remote, render

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    import pathlib

    from conftest import AuthorityFactory

# Split so this file passes the repository's own spelling gate. The bundled
# snapshot corrects this word, so a run that used it would report a finding.
PLAIN_BRITISH = "organ" + "ise"
QUOTED_TITLE = f"The {PLAIN_BRITISH} Centre"
ORDINARY_PROSE = "Ordinary prose only.\n"
OUTAGE = "injected outage"

URL_FAILURE = urllib.error.URLError(OUTAGE)
STATUS_FAILURE = urllib.error.HTTPError(
    builder.DEFAULT_SOURCE, 503, OUTAGE, http.client.HTTPMessage(), None
)


class Outage(typ.NamedTuple):
    """One way to be without a dictionary, and how the warning explains it."""

    failure: Exception | None
    flags: tuple[str, ...]
    explanation: str


class OverlayEdit(typ.NamedTuple):
    """One overlay edit, the text it governs, and the gate's exit code."""

    overlay: str
    text: str
    exit_code: int


@pytest.fixture
def opener(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """Fail every shared dictionary download with an injected outage."""
    fake = mock.Mock()
    fake.open.side_effect = URL_FAILURE
    monkeypatch.setattr(remote, "_HTTPS_OPENER", fake)
    return fake


@pytest.fixture
def consumer(
    tmp_path: pathlib.Path, authority_factory: AuthorityFactory
) -> cabc.Callable[[str], pathlib.Path]:
    """Create repositories whose ``typos.toml`` permits one quoted title.

    The configuration comes from an authority that differs from the bundled
    snapshot, and no cache survives, as in a fresh continuous-integration run.
    """

    def create(readme: str) -> pathlib.Path:
        """Return a repository tracking the given README."""
        repository = build_repository(tmp_path, {"README.md": readme})
        builder.build(repository, authority_factory(ignore=(QUOTED_TITLE,)))
        (repository / builder.CACHE_NAME).unlink()
        (repository / builder.METADATA_NAME).unlink()
        return repository

    return create


def run_cli(*arguments: str | pathlib.Path) -> int:
    """Run the command line and return its exit code."""
    with pytest.raises(SystemExit) as exit_status:
        cli.app([str(argument) for argument in arguments])
    return typ.cast("int", exit_status.value.code)


def write_overlay(repository: pathlib.Path, body: str) -> None:
    """Write a sparse overlay that ``typos.toml`` does not yet reflect."""
    overlay = repository / builder.OVERLAY_NAME
    overlay.write_text(f"schema = 1\n\n{body}", encoding="utf-8")


@pytest.mark.slow
@pytest.mark.parametrize(
    "outage",
    [
        Outage(URL_FAILURE, (), OUTAGE),
        Outage(STATUS_FAILURE, (), "503"),
        Outage(None, ("--offline",), "offline mode"),
    ],
    ids=["unreachable", "unavailable", "offline"],
)
def test_gate_checks_against_the_committed_configuration(
    consumer: cabc.Callable[[str], pathlib.Path],
    opener: mock.Mock,
    capsys: pytest.CaptureFixture[str],
    outage: Outage,
) -> None:
    """A committed exception survives an outage the snapshot knows nothing of."""
    opener.open.side_effect = outage.failure
    repository = consumer(f"Read {QUOTED_TITLE}.\n")
    output = repository / builder.OUTPUT_NAME
    before = output.read_bytes()

    exit_code = run_cli("gate", "--repository", repository, *outage.flags)

    captured = capsys.readouterr()
    assert exit_code == 0, captured.out
    assert output.read_bytes() == before
    assert not (repository / builder.CACHE_NAME).exists()
    assert captured.out.startswith("committed: ")
    warning = next(
        line for line in captured.err.splitlines() if line.startswith("warning: ")
    )
    assert builder.DEFAULT_SOURCE in warning
    assert outage.explanation in warning
    assert opener.open.called == (not outage.flags)


@pytest.mark.slow
def test_real_spelling_errors_still_fail_the_gate(
    consumer: cabc.Callable[[str], pathlib.Path], opener: mock.Mock
) -> None:
    """The fallback reports a genuine error with the ordinary findings code."""
    repository = consumer(f"We {PLAIN_BRITISH} the estate.\n")

    assert run_cli("gate", "--repository", repository) == 2
    assert opener.open.called


@pytest.mark.slow
@pytest.mark.usefixtures("opener")
@pytest.mark.parametrize(
    "edit",
    [
        OverlayEdit(f'[words]\naccepted = ["{PLAIN_BRITISH}"]\n', PLAIN_BRITISH, 0),
        OverlayEdit('[files]\nexclude = ["README.md"]\n', PLAIN_BRITISH, 0),
        OverlayEdit('[words.corrections]\nwidgit = "widget"\n', "widgit", 2),
        OverlayEdit(f"[patterns]\nremove = ['{QUOTED_TITLE}']\n", QUOTED_TITLE, 2),
    ],
    ids=["accept", "exclude", "correct", "withdraw"],
)
def test_overlay_changes_apply_without_rewriting_the_configuration(
    consumer: cabc.Callable[[str], pathlib.Path],
    capsys: pytest.CaptureFixture[str],
    edit: OverlayEdit,
) -> None:
    """An overlay edited since generation takes effect for the run alone."""
    repository = consumer(f"Text: {edit.text}.\n")
    write_overlay(repository, edit.overlay)
    output = repository / builder.OUTPUT_NAME
    before = output.read_bytes()

    assert run_cli("gate", "--repository", repository) == edit.exit_code

    assert output.read_bytes() == before
    assert f"does not reflect {builder.OVERLAY_NAME}" in capsys.readouterr().err


def test_overlay_phrases_are_checked_in_the_fallback(
    consumer: cabc.Callable[[str], pathlib.Path],
    opener: mock.Mock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Local phrase corrections need no shared dictionary, so they still apply."""
    repository = consumer(f"Prefer {PROHIBITED}.\n")
    write_overlay(
        repository, f'[phrases.corrections]\n"{PROHIBITED}" = "{CORRECTION}"\n'
    )

    assert run_cli("gate", "--repository", repository) == 2

    assert opener.open.called
    assert f"{PROHIBITED} -> {CORRECTION}" in capsys.readouterr().out


@pytest.mark.usefixtures("opener")
def test_first_run_still_bootstraps_from_the_snapshot(
    repository: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A repository without ``typos.toml`` is generated from the snapshot."""
    assert run_cli("--repository", repository) == 0

    captured = capsys.readouterr()
    assert captured.out.startswith("bootstrap: ")
    assert f"download failed: {builder.DEFAULT_SOURCE}" in captured.err
    assert "bundled" in captured.err
    assert (repository / builder.OUTPUT_NAME).is_file()


@pytest.mark.usefixtures("opener")
@pytest.mark.parametrize("offline", [True, False])
def test_a_snapshot_in_the_cache_does_not_replace_the_configuration(
    consumer: cabc.Callable[[str], pathlib.Path], *, offline: bool
) -> None:
    """A cache seeded by an earlier outage is not a downloaded copy."""
    repository = consumer(ORDINARY_PROSE)
    output = repository / builder.OUTPUT_NAME
    before = output.read_bytes()
    output.unlink()
    assert builder.build(repository).refresh_status == "bootstrap"
    output.write_bytes(before)

    result = builder.build(repository, offline=offline)

    assert result.refresh_status == "committed"
    assert output.read_bytes() == before


@pytest.mark.usefixtures("opener")
def test_a_downloaded_cache_is_preferred_to_the_committed_configuration(
    consumer: cabc.Callable[[str], pathlib.Path],
) -> None:
    """A stale but genuine copy of the dictionary still drives generation."""
    repository = consumer(ORDINARY_PROSE)
    content = authority_text(stem="cached").encode()
    (repository / builder.CACHE_NAME).write_bytes(content)
    cache.write_metadata(
        repository / builder.METADATA_NAME,
        {"source": builder.DEFAULT_SOURCE, "sha256": cache.digest(content)},
    )

    result = builder.build(repository)

    assert result.refresh_status == "stale-cache"
    assert "cachedize" in result.output.read_text(encoding="utf-8")


@pytest.mark.usefixtures("opener")
def test_check_reports_only_overlay_drift_in_the_fallback(
    consumer: cabc.Callable[[str], pathlib.Path],
) -> None:
    """Drift is judged by the overlay, the one input that is still available."""
    repository = consumer(ORDINARY_PROSE)

    assert builder.build(repository, check=True).is_current

    write_overlay(repository, '[words]\naccepted = ["LocalWidget"]\n')
    with pytest.raises(builder.ConfigDriftError) as drift:
        builder.build(repository, check=True)
    assert drift.value.missing == builder.MissingDictionary(
        builder.DEFAULT_SOURCE, offline=False, error=mock.ANY
    )


@pytest.mark.usefixtures("opener")
@pytest.mark.parametrize(
    "content",
    [
        b"\xff",
        b"[default",
        b"default = 3\n",
        b"[default]\nlocale = 3\n",
        b'[type.markdown]\nextend-glob = "*.md"\n',
    ],
)
def test_an_unusable_committed_configuration_fails_without_a_rewrite(
    repository: pathlib.Path, capsys: pytest.CaptureFixture[str], content: bytes
) -> None:
    """A broken file is reported beside the outage rather than replaced."""
    output = repository / builder.OUTPUT_NAME
    output.write_bytes(content)

    assert run_cli("--repository", repository) == 1

    captured = capsys.readouterr()
    assert "download failed" in captured.err
    assert "error: committed configuration" in captured.err
    assert output.read_bytes() == content


@pytest.mark.parametrize(
    ("files_table", "unknown"),
    [
        ("[policy]\n[files]\n", "'policy'"),
        ("[files]\nignore-hidden = 3\n", "'files.ignore-hidden'"),
        ("[files]\n", None),
    ],
    ids=["top-level", "nested", "as-generated"],
)
def test_only_settings_generation_writes_are_accepted(
    repository: pathlib.Path, files_table: str, unknown: str | None
) -> None:
    """A setting the rebuilt configuration would drop is refused, not ignored."""
    output = repository / builder.OUTPUT_NAME
    written = render.render(policy.Dictionary(markdown_patterns=("x+",)))
    output.write_text(written.replace("[files]\n", files_table), encoding="utf-8")
    refused = pytest.raises(ValueError, match=unknown) if unknown else None

    with refused or contextlib.nullcontext():
        committed.load(output, repository / "absent.toml")


@pytest.mark.usefixtures("opener")
def test_build_reports_a_fallback_as_data(
    consumer: cabc.Callable[[str], pathlib.Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """A library caller learns of the outage from the result, not from output."""
    result = builder.build(consumer(ORDINARY_PROSE))

    assert result.missing is not None
    assert isinstance(result.missing.error, cache.NetworkUnavailableError)
    assert result.missing.error.__cause__ is URL_FAILURE
    assert "warning" not in capsys.readouterr().err


@pytest.mark.parametrize(
    ("generated", "overlay"),
    [
        ('widgit = "widget"', '[words]\naccepted = ["Widgit"]\n'),
        ('Widgit = "Widgit"', '[words.corrections]\nwidgit = "widget"\n'),
    ],
    ids=["accept", "correct"],
)
def test_an_overlay_decision_replaces_a_word_in_any_case(
    repository: pathlib.Path, generated: str, overlay: str
) -> None:
    """Typos ignores case, so two spellings must not leave two decisions."""
    output = repository / builder.OUTPUT_NAME
    output.write_text(f"[default.extend-words]\n{generated}\n", encoding="utf-8")
    write_overlay(repository, overlay)

    selected = committed.load(output, repository / builder.OVERLAY_NAME)

    assert len(render.word_mappings(selected.dictionary)) == 1


@pytest.mark.usefixtures("opener")
def test_an_explicit_source_has_no_fallback(
    consumer: cabc.Callable[[str], pathlib.Path],
) -> None:
    """An authority the caller chose must answer or fail, whatever is committed."""
    repository = consumer(ORDINARY_PROSE)

    with pytest.raises(cache.NetworkUnavailableError):
        builder.build(repository, "https://example.invalid/authority.toml")


WORDS = st.text("abcdefgh", min_size=1, max_size=4)
WORD_TUPLES = st.lists(WORDS, unique=True, max_size=4).map(tuple)
#: The digits keep every pattern clear of ordinary prose, which overlays reject.
PATTERNS = WORD_TUPLES.map(lambda words: tuple(f"404{word}" for word in words))
#: Replacements are upper case, so no generated entry contradicts another.
DICTIONARIES = st.builds(
    lambda stems, corrected, patterns, markdown: policy.Dictionary(
        stems=stems,
        accepted=tuple(f"{word}y" for word in corrected),
        corrections=tuple((word, word.upper()) for word in corrected),
        ignore_patterns=patterns,
        markdown_patterns=tuple(item for item in markdown if item not in patterns),
        excluded_files=patterns,
    ),
    WORD_TUPLES,
    # Longer than any stem and suffix pair, so the two never collide.
    WORD_TUPLES.map(lambda words: tuple(f"{word}zzzzzzzz" for word in words)),
    PATTERNS,
    PATTERNS,
)


@given(shared=DICTIONARIES, local=DICTIONARIES)
def test_a_configuration_generated_with_its_overlay_reflects_it(
    tmp_path_factory: pytest.TempPathFactory,
    shared: policy.Dictionary,
    local: policy.Dictionary,
) -> None:
    """Applying the overlay twice changes nothing, whatever the policy holds."""
    root = tmp_path_factory.mktemp("generated")
    output = root / builder.OUTPUT_NAME
    overlay = root / builder.OVERLAY_NAME
    overlay.touch()
    rendered = render.render(policy.merge(shared, local))
    output.write_text(rendered, encoding="utf-8")

    with mock.patch.object(policy, "load", return_value=local):
        result = committed.load(output, overlay)

    assert result.includes_overlay
    assert render.render(result.dictionary) == rendered
