"""Hold the release workflow to publishing the wheel it builds.

Every release from v0.1.0 to v0.1.4 was published without its wheel. The
upload step searched ``dist/wheels-*``, matched nothing, and still exited
zero, because ``find`` failing on a non-existent start path piped into
``xargs -r`` succeeds. A handout step that cannot fail is worse than none: it
reports success for a release that carries no wheel.

The readers and the sandbox live in ``tests/release_handout.py``. The
judgement is driven over constructed workflows in both directions before the
real file is asserted, because a check over this repository's own correct
workflow passes whether or not it discriminates anything. The upload step is
also executed under ``bash`` with a recording ``gh`` stub, so the contract is
proven by what the script does, not only by how it reads.
"""

import pathlib

import pytest

from tests.release_handout import (
    POSIX_ONLY,
    SEARCH,
    handout_defects,
    release_upload_script,
    run_upload,
    unguarded_script,
    workflow,
)
from tests.workflow_reading import Document, load_document

REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[1]
RELEASE_WORKFLOW = REPOSITORY_ROOT / ".github" / "workflows" / "release.yml"


def test_the_release_workflow_hands_over_the_wheel_it_builds() -> None:
    """The real workflow names, finds, and guards the artifact it publishes."""
    document = load_document(RELEASE_WORKFLOW.read_text(encoding="utf-8"))

    defects = handout_defects(document)

    assert not defects, defects


@pytest.mark.parametrize(
    ("document", "defect"),
    [
        (workflow(download_name=None), "does not name the artifact"),
        (
            workflow(download_name="wheels-manylinux"),
            "which the wheel job never builds",
        ),
        (workflow(download_path=None), "does not say where the wheel lands"),
        (workflow(search_root="dist/wheels-pure"), "not the download path"),
        (workflow(script=unguarded_script(SEARCH)), "still succeeds"),
        (
            workflow(script="set -eu\n# gh release upload v0.0.0 dist/*.whl\n"),
            "never uploads a wheel",
        ),
        (workflow(script=f"{unguarded_script(SEARCH)}\n# exit 1"), "still succeeds"),
        (
            workflow(script=f"{unguarded_script(SEARCH)}  # exit 1"),
            "still succeeds",
        ),
        (
            workflow(
                script=(
                    "set -eu\n"
                    "mapfile -d '' wheels < "
                    "<(find dist -type f -name '*.whl' -print0)\n"
                    "if (( ${#wheels[@]} == 0 )); then exit 0; fi\n"
                    'gh release upload v0.0.0 "${wheels[@]}" --clobber  # exit 1'
                )
            ),
            "still succeeds",
        ),
        (
            workflow(
                script=(
                    "set -eu\n"
                    "mapfile -d '' wheels < "
                    "<(find dist -type f -name '*.whl' -print0)\n"
                    "if (( ${#wheels[@]} == 0 )); then exit 0; else exit 1; fi\n"
                    'gh release upload v0.0.0 "${wheels[@]}" --clobber'
                )
            ),
            "still succeeds",
        ),
        (
            workflow(
                script=(
                    "set -eu\n"
                    "mapfile -d '' wheels < "
                    "<(find dist -type f -name '*.whl' -print0)\n"
                    "if (( ${#wheels[@]} == 0 )); then exit 0; fi\n"
                    "exit 1\n"
                    'gh release upload v0.0.0 "${wheels[@]}" --clobber'
                )
            ),
            "still succeeds",
        ),
        (
            workflow(
                script=(
                    f"{unguarded_script(SEARCH)}\n"
                    'if [ -z "not empty" ]; then exit 1; fi'
                )
            ),
            "still succeeds",
        ),
    ],
    ids=[
        "unnamed-download",
        "name-mismatch",
        "unstated-download-path",
        "wrong-root",
        "no-guard",
        "commented-upload",
        "commented-guard",
        "trailing-comment-guard",
        "empty-branch-exit-zero",
        "else-branch-exit",
        "exit-after-fi",
        "unrelated-emptiness",
    ],
)
def test_each_way_of_losing_the_wheel_is_reported(
    document: Document, defect: str
) -> None:
    """A workflow that can publish without its wheel is refused, and why."""
    reported = handout_defects(document)

    assert any(defect in message for message in reported), reported


@POSIX_ONLY
def test_the_real_handout_script_publishes_populated_wheels(
    tmp_path: pathlib.Path,
) -> None:
    """Execute the step as the runner does, and see the wheel uploaded."""
    document = load_document(RELEASE_WORKFLOW.read_text(encoding="utf-8"))
    script = release_upload_script(document)
    wheels = ("dist/x.whl", "dist/wheels-pure/y.whl")

    completed, uploads = run_upload(script, tmp_path, wheels, has_dist=True)

    assert completed.returncode == 0, completed.stderr
    assert len(uploads) == 1, uploads
    assert all(wheel in uploads[0] for wheel in wheels), uploads[0]
    assert "--clobber" in uploads[0], uploads[0]


@POSIX_ONLY
@pytest.mark.parametrize("state", ["empty-dist", "absent-dist"])
def test_the_real_handout_script_fails_without_a_wheel(
    tmp_path: pathlib.Path, state: str
) -> None:
    """An empty or absent search root fails the step before it uploads."""
    document = load_document(RELEASE_WORKFLOW.read_text(encoding="utf-8"))
    script = release_upload_script(document)

    completed, uploads = run_upload(
        script, tmp_path, (), has_dist=state == "empty-dist"
    )

    assert completed.returncode != 0, completed.stdout
    assert "no wheel found under dist" in completed.stderr, completed.stderr
    assert not uploads, uploads


@POSIX_ONLY
def test_the_run_would_notice_a_handout_that_silently_succeeds(
    tmp_path: pathlib.Path,
) -> None:
    """The pre-fix shape exits zero without uploading, so the run discriminates."""
    script = unguarded_script(SEARCH)

    completed, uploads = run_upload(script, tmp_path, (), has_dist=True)

    assert completed.returncode == 0, completed.stderr
    assert not uploads, uploads
