"""Hold every Ubicloud lane to a stated ceiling.

An Ubicloud runner is a self-hosted just-in-time runner, so GitHub's six-hour
cap for hosted jobs does not bound it. Which runner a lane selects is not
asserted here.
"""

import pathlib
import typing as typ

import pytest

from tests.workflow_reading import Document, jobs, load_document, read_workflow_tree

REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[1]
#: Every job that can land on Ubicloud: workflow, job and the ceiling it states
#: in minutes (as text, since the reader loads scalars as strings). The
#: inventory is exact, so a new Ubicloud lane without a ceiling, or a ceiling
#: changed, fails until reviewed.
PLACEMENTS: typ.Final = (
    (".github/workflows/ci.yml", "lint-test", "15"),
    (".github/workflows/coverage-main.yml", "coverage-baseline", "15"),
)


def names_ubicloud(job: dict[object, object]) -> bool:
    """Return whether a job can run on an Ubicloud runner, however it says so.

    Parameters
    ----------
    job
        A parsed job mapping.

    Returns
    -------
    bool
        True when its `runs-on` names Ubicloud, or reads a matrix value
        (`${{ matrix.runner }}` or `${{ matrix['runner'] }}`) while its
        `strategy` names Ubicloud, so an
        indirect placement is inventoried rather than skipped.
    """
    runs_on = str(job.get("runs-on", ""))
    return "ubicloud" in runs_on or (
        "matrix" in runs_on and "ubicloud" in str(job.get("strategy", ""))
    )


def placed_jobs(
    documents: dict[str, Document],
) -> list[tuple[str, str, object, object]]:
    """Return every job whose runner can be an Ubicloud one.

    Parameters
    ----------
    documents
        Parsed workflows keyed by path.

    Returns
    -------
    list[tuple[str, str, object, object]]
        Workflow, job, `runs-on` value and the `timeout-minutes` it states
        (None when it states none), in path and job order.
    """
    return [
        (path, name, job.get("runs-on"), job.get("timeout-minutes"))
        for path, document in sorted(documents.items())
        for name, job in jobs(document).items()
        if names_ubicloud(job)
    ]


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("    timeout-minutes: 30\n", "30"),
        ("", None),
        ("    timeout-minutes: thirty\n", "thirty"),
    ],
    ids=["stated", "missing", "a-string"],
)
def test_a_ceiling_is_read_as_the_file_states_it(key: str, expected: object) -> None:
    """Read the ceiling verbatim, so a wrong one cannot pass the inventory.

    Parameters
    ----------
    key
        The `timeout-minutes` line a constructed job carries, or nothing.
    expected
        What the inventory must report for it.
    """
    expression = "ubicloud-standard-2"
    text = f"jobs:\n  lane:\n    runs-on: {expression}\n{key}"
    placed = placed_jobs({"x.yml": load_document(text)})
    assert placed == [("x.yml", "lane", expression, expected)], f"read {placed}"


def test_a_hosted_job_is_not_inventoried() -> None:
    """Leave a hosted lane outside the inventory, since it needs no ceiling."""
    document = load_document("jobs:\n  lane:\n    runs-on: ubuntu-latest\n")
    placed = placed_jobs({"x.yml": document})
    assert not placed, f"a hosted job was inventoried: {placed}"


@pytest.mark.parametrize(
    "reference",
    ["${{ matrix.runner }}", "${{ matrix['runner'] }}"],
    ids=["dotted", "indexed"],
)
def test_an_indirect_ubicloud_runner_is_inventoried(
    reference: str,
) -> None:
    """Inventory a runner named through the matrix.

    An indirect `runs-on` whose matrix names Ubicloud would otherwise escape
    the inventory, and with it the ceiling, whichever context-access form it
    uses.

    Parameters
    ----------
    reference
        The matrix reference, in dotted or indexed form.
    """
    text = (
        f"jobs:\n  lane:\n    runs-on: {reference}\n"
        "    strategy:\n      matrix:\n        runner: [ubicloud-standard-2]\n"
    )
    placed = placed_jobs({"x.yml": load_document(text)})
    assert len(placed) == 1, f"the matrix runner was not inventoried: {placed}"


def test_every_ubicloud_lane_states_a_ceiling() -> None:
    """Find exactly the inventoried jobs, each with its ceiling."""
    placed = placed_jobs(read_workflow_tree(REPOSITORY_ROOT))
    found = [(path, name, ceiling) for path, name, _, ceiling in placed]
    assert found == list(PLACEMENTS), f"found {found}, expected {PLACEMENTS}"
