"""`fcon build`: the check, then the package's wheel and its catalog file in `dist/` (design decision 8).

A check with an error builds nothing. Otherwise `uv build --wheel` builds the wheel from the
project's `pyproject.toml`, and the flow library writes `dist/<package>-<version>.catalog.json`,
the file `fcon catalog record` takes. Pinned dependencies, checksums and signing are the
packaging design's (D-06), not built here.
"""

import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from fcon_cli.problems import Level
from fcon_cli.project.check import check_into
from fcon_cli.project.findings import Finding, Report
from fcon_sdk import write_catalog

type Runner = Callable[..., subprocess.CompletedProcess[str]]

LAST_LINES = 5  # of uv's output, when the build fails


def _wheel(root: Path, dist: Path, runner: Runner) -> Finding | None:
    """Builds the wheel into `dist` with uv; the finding when uv is missing or the build fails."""
    uv = shutil.which("uv")
    if uv is None:
        return Finding(
            Level.ERROR,
            "uv-missing",
            "fcon build",
            "uv is not installed, and it builds the package",
            "Install uv (docs.astral.sh/uv), then build again.",
        )
    done = runner(
        [uv, "build", "--wheel", "--out-dir", str(dist)], cwd=root, capture_output=True, text=True, check=False
    )  # uv, found on the path, with our own arguments
    if done.returncode == 0:
        return None
    last = " / ".join((done.stdout + done.stderr).strip().splitlines()[-LAST_LINES:])
    return Finding(
        Level.ERROR,
        "build-failed",
        "pyproject.toml",
        f"uv could not build the package: {last}",
        "Correct pyproject.toml, or what uv names, then build again.",
    )


def build(start: Path, runner: Runner = subprocess.run) -> Report:
    """`fcon build`: checks the project found from `start`, then builds its wheel and catalog file.

    Raises `UsedWronglyError` when there is no project here.
    """
    report = Report("build")
    project, declared = check_into(report, start)
    if not report.ok or declared is None:
        report.closing = "nothing was built: the check fails."
        report.data = {"files": []}
        return report
    dist = project.root / "dist"
    if (failed := _wheel(project.root, dist, runner)) is not None:
        report.add(failed)
        report.closing = "nothing was built."
        report.data = {"files": []}
        return report
    wheels = sorted(dist.glob(f"{project.module}-{project.version}-*.whl"))
    if not wheels:  # uv names the wheel by the normalised version (PEP 440), which may differ from the text
        report.add(
            Finding(
                Level.ERROR,
                "build-failed",
                "pyproject.toml",
                f"uv built no wheel named {project.module}-{project.version}-*.whl",
                'Write the version as Python normalises it, such as "1.0b1" for "1.0-beta".',
            )
        )
        report.closing = "nothing was built."
        report.data = {"files": []}
        return report
    catalog = dist / f"{project.package}-{project.version}.catalog.json"
    write_catalog(catalog, declared, package=project.package, version=project.version)
    files = [each.relative_to(project.root).as_posix() for each in [*wheels, catalog]]
    report.data = {"files": files}
    report.closing = f"built {project.package} {project.version}: {', '.join(files)}."
    return report
