"""`fcon check`: every finding about the project, offline, in one report (R1.5; design decision 5).

Reads the project's files, imports its package's declarations (running no flow, connecting
nowhere, reading no secret) and lists every finding: the files' own (`file_checks`) and the
declarations' (`declared_checks`). An import that fails is one finding; the file checks still
run. `fcon build` runs the same check first. `--env`, the checks that need the server, is issue 57.
"""

from pathlib import Path

from fcon_cli.problems import Level
from fcon_cli.project import declared_checks, file_checks
from fcon_cli.project.findings import Report, plural
from fcon_cli.project.layout import Project, declarations, load, require_root, settings_tables
from fcon_sdk import Declarations, FlowCodeError, catalog_definitions


def _named(kind: str, names: list[str]) -> str:
    """The names in words: "the flow orders-sync", "the flows a and b", "no flow"."""
    if not names:
        return f"no {kind}"
    if len(names) == 1:
        return f"the {kind} {names[0]}"
    return f"the {kind}s {', '.join(names[:-1])} and {names[-1]}"


def _package_name_findings(project: Project, report: Report) -> None:
    """Adds a finding when the package's name is one the catalog cannot take."""
    try:
        catalog_definitions(Declarations((), (), ()), package=project.package, version=project.version)
    except FlowCodeError as err:
        report.add_error(err)


def _declared(project: Project, report: Report) -> Declarations | None:
    """The package's declarations, or None with the import's or a declaration's error as a finding."""
    try:
        return declarations(project)
    except FlowCodeError as err:
        report.add_error(err)
        return None


def check_into(report: Report, start: Path) -> tuple[Project, Declarations | None]:
    """Checks the project found from `start`, adding every finding to `report`; gives the project and its declarations.

    Raises `UsedWronglyError` when there is no project here.
    """
    project = load(require_root(start), report)
    for findings in (
        file_checks.contract_findings(project),
        file_checks.literal_secret_findings(project),
        file_checks.ignore_findings(project),
    ):
        for finding in findings:
            report.add(finding)
    if not project.package:
        return project, None
    _package_name_findings(project, report)
    declared = _declared(project, report)
    if declared is not None:
        for finding in declared_checks.declared_findings(declared, settings_tables(project.project_file)):
            report.add(finding)
    return project, declared


def _closing(report: Report) -> str:
    """The check's last line: whether it passes, and with how many errors or warnings."""
    errors, warnings = report.count(Level.ERROR), report.count(Level.WARNING)
    if errors:
        return f"the check fails with {plural(errors, 'error')}."
    return f"the check passes with {plural(warnings, 'warning')}." if warnings else "the check passes."


def check(start: Path) -> Report:
    """`fcon check`: the report of the project found from `start`, with what it declares."""
    report = Report("check")
    project, declared = check_into(report, start)
    flows = [flow.name for flow in declared.flows] if declared else []
    report.data = {
        "package": project.package,
        "version": project.version,
        "flows": flows,
        "datasets": [dataset.name for dataset in declared.datasets] if declared else [],
        "routes": [route.local_name for route in declared.routes] if declared else [],
    }
    if declared is not None:
        report.lines.append(f"checked {project.package} {project.version}: {_named('flow', flows)}.")
    report.closing = _closing(report)
    return report
