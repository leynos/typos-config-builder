"""Read and execute the release workflow's wheel handout.

The handout is a shell script inside a workflow, so holding it to publishing
the wheel means reading the YAML and running the script. This module supplies
both halves for ``tests/test_release_wheel_contract.py``: readers that name
the download, the search, and the guard, and a sandbox that executes the
step's ``run`` block with a recording ``gh`` on ``PATH``.
"""

import os
import re
import shutil
import subprocess  # ruff: ignore[suspicious-subprocess-import] - runs fixed, local scripts
import typing as typ

import pytest

from tests.workflow_reading import Document, WorkflowReadingError, jobs, steps

if typ.TYPE_CHECKING:
    import pathlib

#: The job that builds the wheel and the job that publishes the release.
BUILDER: typ.Final = "pure-wheel"
PUBLISHER: typ.Final = "release"

#: The search shape this repository's handout must use.
SEARCH: typ.Final = "find dist -type f -name '*.whl' -print0"

#: Substituted for a workflow expression so bash can execute the step unchanged.
REFERENCE: typ.Final = "v0.0.0"

_DOWNLOAD = re.compile(r"^actions/download-artifact@")
_FIND = re.compile(r"\bfind\s+(?P<root>\S+)\s[^|]*-name\s+['\"]?\*\.whl['\"]?")
_COLLECTION = re.compile(
    r"\b(?:mapfile|readarray)\b[^\n<]*?\s(?P<variable>[A-Za-z_]\w*)\s*<"
)
#: The guard must test the array the search filled and fail in the branch taken
#: when it is empty. An `exit 1` in an `else` branch, or after the `fi`, does
#: not make an empty search fail.
_GUARD = re.compile(
    r"if\s+\(\(\s*\$\{#(?P<variable>[A-Za-z_]\w*)\[@\]\}\s*==\s*0\s*\)\)"
    r"\s*;\s*then\b"
    r"(?:(?!\b(?:else|fi)\b).)*?"
    r"\bexit\s+1\b"
    r"(?:(?!\bfi\b).)*\bfi\b",
    re.DOTALL,
)
_EXPRESSION = re.compile(r"\$\{\{[^}]*\}\}")

#: A ``gh`` stand-in that records its arguments instead of publishing.
GH_STUB: typ.Final = """#!/bin/sh
printf '%s\\n' "$*" >> "$GH_RECORD"
"""

BASH: typ.Final[str | None] = shutil.which("bash")
POSIX_ONLY = pytest.mark.skipif(
    BASH is None, reason="the release step runs its run: block under bash"
)


def _strip_comment(line: str) -> str:
    """Return one shell line without its trailing comment.

    ``#`` starts a comment only at the start of a word, so ``${#wheels[@]}``
    keeps its ``#``. This reader is deliberately not a shell parser: a ``#``
    inside quotes is treated as a comment, which every script here avoids.
    """
    comment = re.search(r"(?:^|\s)#", line)
    return line[: comment.start()].rstrip() if comment else line


def executable(script: str) -> str:
    """Return the script's command lines, dropping comments and blank lines.

    A commented-out command is not a command. Reading the raw text would let
    `# gh release upload ...` or a trailing `# exit 1` satisfy the contract
    while the workflow publishes nothing.
    """
    return "\n".join(
        stripped
        for line in script.splitlines()
        if (stripped := _strip_comment(line)).strip()
    )


def publisher_steps(document: Document) -> list[dict[object, object]]:
    """Return the release job's steps, or none when the job is absent."""
    return steps(jobs(document).get(PUBLISHER, {}))


def download_step(document: Document) -> dict[object, object] | None:
    """Return the step that fetches the built wheel, if there is one."""
    return next(
        (
            step
            for step in publisher_steps(document)
            if _DOWNLOAD.match(str(step.get("uses", "")))
        ),
        None,
    )


def upload_script(document: Document) -> str | None:
    """Return the executable shell that publishes wheels, if there is any."""
    for step in publisher_steps(document):
        raw = step.get("run")
        if isinstance(raw, str) and "gh release upload" in (script := executable(raw)):
            return script
    return None


def builder_artifact_name(document: Document) -> str | None:
    """Return the artifact name the wheel job hands to the build action."""
    for step in steps(jobs(document).get(BUILDER, {})):
        declared = step.get("with")
        if isinstance(declared, dict) and "artifact-name" in declared:
            return str(declared["artifact-name"])
    return None


def guarded_empty_search(script: str) -> bool:
    """Return whether an empty search drives the script to exit non-zero.

    The guard must test the collection the search filled and fail in the
    branch taken when it is empty: an `exit 1` in an `else` branch, or after
    the `fi`, does not make an empty search fail.
    """
    collected = _COLLECTION.search(script)
    if collected is None:
        return False
    variable = collected.group("variable")
    return any(guard.group("variable") == variable for guard in _GUARD.finditer(script))


def _download_defects(settings: dict[object, object], document: Document) -> list[str]:
    """Return how the download can fail to fetch the built wheel."""
    named = settings.get("name")
    if named is None:
        return ["the release download does not name the artifact"]
    if named != builder_artifact_name(document):
        return [f"the release downloads {named!r}, which the wheel job never builds"]
    return []


def _search_defects(script: str, path: object) -> list[str]:
    """Return how the upload can look where the download never wrote."""
    found = _FIND.search(script)
    if path is None:
        return ["the release download does not say where the wheel lands"]
    if found is None:
        return ["the upload never searches for a wheel"]
    if found.group("root") != str(path):
        return [
            (
                f"the upload searches {found.group('root')!r}, "
                f"not the download path {path!r}"
            )
        ]
    return []


def handout_defects(document: Document) -> list[str]:
    """Return every way this workflow can publish a release without its wheel.

    Each defect names a distinct silent failure: nothing is downloaded, the
    download and the build disagree about the artifact, the download does not
    say where the wheel lands, the upload looks somewhere else, or an empty
    search still succeeds.
    """
    download = download_step(document)
    if download is None:
        return ["the release job downloads no built artifact"]
    declared = download.get("with")
    settings = declared if isinstance(declared, dict) else {}
    defects = _download_defects(settings, document)
    script = upload_script(document)
    if script is None:
        return [*defects, "the release job never uploads a wheel"]
    defects += _search_defects(script, settings.get("path"))
    if not guarded_empty_search(script):
        defects.append("an upload that finds no wheel still succeeds")
    return defects


def guarded_script(search: str) -> str:
    """Return the handout shape this repository must use."""
    return (
        "set -eu\n"
        f"mapfile -d '' wheels < <({search})\n"
        "if (( ${#wheels[@]} == 0 )); then exit 1; fi\n"
        'gh release upload v0.0.0 "${wheels[@]}" --clobber'
    )


def unguarded_script(search: str) -> str:
    """Return the shape that reports success without publishing a wheel."""
    return f"set -eu\n{search} | xargs -0 -r gh release upload v0.0.0"


def release_upload_script(document: Document) -> str:
    """Return the real release step's script, with its expressions filled in.

    The step is written for Actions, so ``${{ github.ref_name }}`` is a
    template rather than shell; substituting a fixed tag lets bash run it
    unchanged.

    Raises
    ------
    WorkflowReadingError
        If the release job has no executable upload step.
    """
    script = upload_script(document)
    if script is None:
        msg = "the release job must upload the wheel"
        raise WorkflowReadingError(msg)
    return _EXPRESSION.sub(REFERENCE, script)


def sandbox(
    root: pathlib.Path, wheel_paths: tuple[str, ...], *, has_dist: bool
) -> tuple[dict[str, str], pathlib.Path]:
    """Create a workspace holding a recording ``gh`` stub.

    Returns the environment to run in and the file the stub appends to.
    Wheels are empty files: the stub is the only ``gh``, so nothing reads
    their contents.
    """
    record = root / "gh-calls.txt"
    record.write_text("", encoding="utf-8")
    bin_directory = root / "bin"
    bin_directory.mkdir()
    gh = bin_directory / "gh"
    gh.write_text(GH_STUB, encoding="utf-8")
    gh.chmod(0o755)
    if has_dist:
        (root / "dist").mkdir()
    for relative in wheel_paths:
        wheel = root / relative
        wheel.parent.mkdir(parents=True, exist_ok=True)
        wheel.write_text("", encoding="utf-8")
    environment = {
        "PATH": f"{bin_directory}{os.pathsep}{os.environ.get('PATH', '')}",
        "GH_RECORD": str(record),
    }
    return environment, record


def uploads(record: pathlib.Path) -> list[str]:
    """Return one line per ``gh`` invocation the stub recorded."""
    return [line for line in record.read_text(encoding="utf-8").splitlines() if line]


def run_upload(
    script: str,
    root: pathlib.Path,
    wheel_paths: tuple[str, ...],
    *,
    has_dist: bool,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run a handout script in ``root`` with a recording ``gh`` on ``PATH``.

    Raises
    ------
    RuntimeError
        If bash is unavailable; callers guard with ``POSIX_ONLY``.
    """
    bash = shutil.which("bash")
    if bash is None:
        msg = "bash is required to execute the release step"
        raise RuntimeError(msg)
    environment, record = sandbox(root, wheel_paths, has_dist=has_dist)
    completed = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv
        [bash, "-c", script],
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    return completed, uploads(record)


def workflow(
    *,
    download_name: str | None = "wheels-pure",
    download_path: str | None = "dist",
    search_root: str = "dist",
    script: str | None = None,
) -> Document:
    """Build a release workflow with one part of the handout varied."""
    declared: dict[object, object] = {}
    if download_path is not None:
        declared["path"] = download_path
    if download_name is not None:
        declared["name"] = download_name
    search = f"find {search_root} -type f -name '*.whl' -print0"
    handout = guarded_script(search) if script is None else script
    builder = {
        "steps": [
            {
                "uses": "./.github/actions/pure-python-wheel",
                "with": {"python-version": "3.14", "artifact-name": "wheels-pure"},
            }
        ]
    }
    publisher = {
        "steps": [
            {"uses": "actions/download-artifact@v8", "with": declared},
            {"name": "Upload", "run": handout},
        ]
    }
    return {"jobs": {BUILDER: builder, PUBLISHER: publisher}}
