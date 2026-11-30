"""`fcon test`: the project's tests, run with pytest in a child process (R1.6; design decision 7).

pytest runs with this command's own Python in the project's folder, so the project's
`pyproject.toml` configures it, with any arguments given after `fcon test`. In text its output
goes to the terminal; with `--json` to stderr, and the report counts the tests from pytest's
JUnit XML, one `test-failed` error per failing test. The XML is pytest's own, written to a
folder of this command's.
"""

import importlib.util
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from xml.etree import ElementTree

from fcon_cli.problems import Level
from fcon_cli.project.findings import Finding, Report, UsedWronglyError, plural
from fcon_cli.project.layout import require_root

type Runner = Callable[..., subprocess.CompletedProcess[bytes]]

STDERR = 2  # the process's stderr, where pytest's output goes when the answer is JSON
_FAILED, _USAGE, _NO_TESTS = 1, 4, 5  # pytest's exit codes; any other but 0: it stopped early


def _counts(junit: Path) -> tuple[dict[str, int], list[Finding]]:
    """The tests' counts from pytest's JUnit XML, and a finding for each test that failed or erred."""
    counts = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    if not junit.is_file():
        return counts, []
    try:
        root = ElementTree.parse(junit).getroot()  # noqa: S314  # pytest's own file, written for this command
    except ElementTree.ParseError:  # pytest died while writing it; its exit code says it stopped early
        return counts, []
    findings: list[Finding] = []
    for case in root.iter("testcase"):
        outcome = next((child for child in case if child.tag in ("failure", "error", "skipped")), None)
        kind = {"failure": "failed", "error": "errors", "skipped": "skipped"}.get(
            outcome.tag if outcome is not None else "", "passed"
        )
        counts[kind] += 1
        if outcome is not None and kind != "skipped":
            message = (outcome.get("message") or "it failed").splitlines()[0]
            findings.append(
                Finding(
                    Level.ERROR,
                    "test-failed",
                    f"{case.get('classname', '')}::{case.get('name', '')}",
                    f"the test {'failed' if kind == 'failed' else 'could not run'}: {message}",
                    "Run fcon test to see the failure in full, then correct the code or the test.",
                )
            )
    return counts, findings


def _stopped(code: int) -> Finding | None:
    """The finding for a pytest run that ran no test or stopped early, by its exit code."""
    if code == _NO_TESTS:
        return Finding(
            Level.ERROR, "no-tests", "tests", "pytest found no test to run", "Write tests under tests/, test_*.py."
        )
    if code not in (0, _FAILED):  # interrupted, an internal error, a signal or a crash
        return Finding(
            Level.ERROR,
            "tests-did-not-run",
            "tests",
            f"pytest stopped before the tests ended (exit code {code})",
            "Run fcon test to see why; a test module may not import.",
        )
    return None


def run_tests(start: Path, arguments: Sequence[str], *, as_json: bool, runner: Runner = subprocess.run) -> Report:
    """`fcon test`: runs pytest in the project found from `start`, with `arguments`, and reports its tests.

    Raises `UsedWronglyError` when there is no project here, or pytest refuses the arguments.
    """
    report = Report("test")
    root = require_root(start)
    if importlib.util.find_spec("pytest") is None:
        report.add(
            Finding(
                Level.ERROR,
                "pytest-missing",
                "tests",
                "pytest is not installed, so the tests cannot run",
                "Install the flow library's test kit: fcon-sdk[testing].",
            )
        )
        return report
    with tempfile.TemporaryDirectory(prefix="fcon-test-") as folder:
        junit = Path(folder) / "junit.xml"
        command = [sys.executable, "-m", "pytest", f"--junitxml={junit}", *arguments]
        done = runner(command, cwd=root, stdout=STDERR if as_json else None, check=False)  # our own Python
        counts, findings = _counts(junit)
    if done.returncode == _USAGE:
        raise UsedWronglyError(
            "usage", "fcon test", "pytest refuses the arguments given", "See: python -m pytest --help"
        )
    for finding in findings:
        report.add(finding)
    if (stopped := _stopped(done.returncode)) is not None:
        report.add(stopped)
    elif done.returncode == _FAILED and not findings:
        report.add(Finding(Level.ERROR, "test-failed", "tests", "the tests failed", "Run fcon test to see why."))
    report.data = {"tests": counts}
    report.closing = (
        f"the tests pass: {plural(counts['passed'], 'test')}."
        if report.ok
        else f"the tests fail: {counts['failed']} failed, {counts['errors']} could not run."
    )
    return report
