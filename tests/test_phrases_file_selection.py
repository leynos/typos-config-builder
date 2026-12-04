"""Contracts for tracked paths passed to the external Typos checker."""

from __future__ import annotations

import pathlib
import typing as typ

from conftest import PROHIBITED, build_repository, cache_text

from typos_config_builder import phrase_source, phrases, phrases_files

if typ.TYPE_CHECKING:
    import pytest


def test_external_checker_selection_skips_a_directory(
    tmp_path: pathlib.Path,
) -> None:
    """Directories are omitted from the paths sent to the external checker."""
    (tmp_path / "docs").mkdir()
    selected = phrases_files.select_scannable(tmp_path, (pathlib.Path("docs"),))
    assert not selected, "skip directories"


def test_external_checker_selection_skips_a_vanished_path(
    tmp_path: pathlib.Path,
) -> None:
    """Typos selection tolerates a tracked path removed after Git listing."""
    selected = phrases_files.select_scannable(tmp_path, (pathlib.Path("vanished.md"),))
    assert not selected, "skip paths that vanished after Git enumeration"


def test_external_checker_selection_skips_a_regular_file_parent(
    tmp_path: pathlib.Path,
) -> None:
    """A replaced parent cannot leave a stale tracked path for Typos."""
    (tmp_path / "docs").write_text("replaced directory", encoding="utf-8")
    tracked_path = pathlib.Path("docs/README.md")

    selected = phrases_files.select_scannable(tmp_path, (tracked_path,))

    assert not selected, "skip tracked paths beneath a regular-file parent"


def test_large_regular_file_stays_in_typos_selection(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Typos selection is not limited by the phrase scanner's input cap."""
    monkeypatch.setattr(phrases_files, "MAX_FILE_SIZE_BYTES", 8)
    (tmp_path / "README.md").write_text("Large enough.", encoding="utf-8")

    expected = (pathlib.Path("README.md"),)
    selected = phrases_files.select_scannable(tmp_path, expected)
    assert selected == expected, "keep large regular files in Typos selection"


def test_select_present_keeps_only_existing_paths(tmp_path: pathlib.Path) -> None:
    """Selection drops absent paths and preserves the order of the rest."""
    repository = tmp_path / "worktree"
    repository.mkdir()
    (repository / "README.md").write_text("Ordinary prose.\n", encoding="utf-8")

    selected = phrase_source._select_present(
        repository,
        (
            pathlib.Path("README.md"),
            pathlib.Path("deleted.md"),
            pathlib.Path("also-deleted.md"),
        ),
    )

    assert selected == (pathlib.Path("README.md"),), (
        "only entries present in the worktree are selected"
    )


def test_select_present_skips_a_regular_file_parent(tmp_path: pathlib.Path) -> None:
    """Tracked paths under a regular-file parent are skipped like deletions."""
    repository = tmp_path / "worktree"
    repository.mkdir()
    (repository / "docs").write_text("replaced directory", encoding="utf-8")
    (repository / "README.md").write_text("Ordinary prose.\n", encoding="utf-8")

    selected = phrase_source._select_present(
        repository,
        (pathlib.Path("docs/README.md"), pathlib.Path("README.md")),
    )

    assert selected == (pathlib.Path("README.md"),), (
        "skip stale tracked descendants beneath a regular-file parent"
    )


def test_select_present_keeps_a_directory_replacement(
    tmp_path: pathlib.Path,
) -> None:
    """A tracked path replaced by a directory remains selected to fail closed."""
    repository = tmp_path / "worktree"
    repository.mkdir()
    (repository / "README.md").mkdir()

    selected = phrase_source._select_present(repository, (pathlib.Path("README.md"),))

    assert selected == (pathlib.Path("README.md"),), "a directory is present"


def test_select_present_retains_symlink_loop_for_policy_filtering(
    tmp_path: pathlib.Path,
) -> None:
    """A symlink-loop path stays selected so exclusions can drop it cleanly."""
    repository = build_repository(
        tmp_path,
        {
            ".typos-oxendict-base.toml": cache_text(exclude=(".git", "loop/**")),
            "loop/README.md": "Ignored file behind a later symlink loop.\n",
            "NOTES.md": f"Prefer {PROHIBITED}.\n",
        },
    )
    (repository / "loop" / "README.md").unlink()
    (repository / "loop").rmdir()
    (repository / "loop").symlink_to("loop")

    selected = phrase_source._select_present(
        repository,
        (pathlib.Path("loop/README.md"), pathlib.Path("NOTES.md")),
    )
    assert selected == (pathlib.Path("loop/README.md"), pathlib.Path("NOTES.md"))

    result = phrases.find_phrases(
        phrase_source.RepositoryTextSource(repository),
        phrases.load_policy(repository),
    )
    assert [finding.path for finding in result.findings] == [pathlib.Path("NOTES.md")]


def test_select_present_retains_non_absence_metadata_errors(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unreadable path stays selected so the read stage fails closed."""
    repository = tmp_path / "worktree"
    repository.mkdir()
    (repository / "README.md").write_text("Ordinary prose.\n", encoding="utf-8")

    def unreadable_metadata(*_args: object, **_kwargs: object) -> typ.Never:
        """Simulate a worktree entry whose metadata cannot be read."""
        raise PermissionError

    monkeypatch.setattr(phrase_source.os, "lstat", unreadable_metadata)

    selected = phrase_source._select_present(repository, (pathlib.Path("README.md"),))
    assert selected == (pathlib.Path("README.md"),), (
        "retain non-ENOENT paths for policy filtering and fail-closed reads"
    )


def test_unstaged_deletion_is_skipped_while_surviving_files_are_scanned(
    tmp_path: pathlib.Path,
) -> None:
    """An unstaged deletion is skipped and the remaining tracked files are scanned."""
    repository = build_repository(
        tmp_path,
        {
            ".typos-oxendict-base.toml": cache_text(),
            "README.md": "Readable once.\n",
            "NOTES.md": f"Prefer {PROHIBITED}.\n",
        },
    )
    (repository / "README.md").unlink()

    result = phrases.find_phrases(
        phrase_source.RepositoryTextSource(repository),
        phrases.load_policy(repository),
    )

    assert [finding.path for finding in result.findings] == [pathlib.Path("NOTES.md")]
    assert result.outcomes == (), "an unstaged deletion is not a scan skip"
